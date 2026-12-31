import csv
import io
import json
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .models import AuditEvent, Enrollment, Homework, Offering, ReportHold, ReportRelease, ReportSnapshot, Role, Score, ScoreChange
from .reports import class_data, fingerprint


class MarkForm(forms.Form):
    test = forms.DecimalField(min_value=0, max_value=30, required=False, step_size=Decimal("0.5"))
    note = forms.DecimalField(min_value=0, max_value=10, required=False, step_size=Decimal("0.5"))
    exam = forms.DecimalField(min_value=0, max_value=60, required=False, step_size=Decimal("0.5"))
    reason = forms.CharField(max_length=300, required=False)
    revision = forms.CharField(widget=forms.HiddenInput, required=False)

    def clean(self):
        values = super().clean()
        for name in ("test", "note", "exam"):
            value = values.get(name)
            if value is not None and value % Decimal("0.5"):
                self.add_error(name, "Use a whole or half mark.")
        return values


def assigned(request, pk):
    if request.user.role != Role.TEACHER:
        raise PermissionDenied
    return get_object_or_404(Offering, pk=pk, teachers=request.user, term__current=True)


def save_mark(actor, enrollment, offering, values, from_homework=False):
    old = Score.objects.filter(enrollment=enrollment, offering=offering).first()
    if (not from_homework and Homework.objects.filter(offering=offering).exists()
            and values.get("note") != (old.note if old else None)):
        raise ValidationError("Confirm the homework Note score in Homework before changing this component.")
    before = {key: str(getattr(old, key)) if old and getattr(old, key) is not None else None
              for key in ("test", "note", "exam")}
    score, _ = Score.objects.update_or_create(enrollment=enrollment, offering=offering, defaults={
        **{key: values.get(key) for key in ("test", "note", "exam")},
        "reason": values.get("reason", ""), "editor": actor})
    after = {key: str(getattr(score, key)) if getattr(score, key) is not None else None
             for key in ("test", "note", "exam")}
    ScoreChange.objects.create(score=score, actor=actor, before=json.dumps(before), after=json.dumps(after), reason=score.reason)
    AuditEvent.objects.create(actor=actor, target=enrollment.student, action=f"Score saved offering {offering.pk}")
    return score


def score_revision(score):
    return score.updated.isoformat() if score else "new"


def mark_form(enrollment, score, data=None, *, correction=False, homework=False):
    initial = {key: getattr(score, key) for key in ("test", "note", "exam")} if score else {}
    initial["revision"] = score_revision(score)
    form = MarkForm(data, initial=initial, auto_id=f"mark-{enrollment.pk}-%s")
    form.fields["reason"].required = correction
    if homework:
        form.fields["note"].disabled = True
        form.fields["note"].help_text = "Confirm this mark in Homework."
    return form


def grade_row(enrollment, score, form, latest_publication):
    # Missing counts describe saved marks, including when an attempted edit fails.
    missing = sum(score is None or getattr(score, key) is None for key in ("test", "note", "exam"))
    for name in ("test", "note", "exam", "reason"):
        field = form[name]
        attrs = field.field.widget.attrs
        attrs["form"] = f"save-{enrollment.pk}"
        if name != "reason":
            attrs["data-score"] = ""
            attrs["inputmode"] = "decimal"
            attrs["aria-describedby"] = " ".join(filter(None, (
                field.aria_describedby, f"{field.id_for_label}-hint",
            )))
    return {"enrollment": enrollment, "form": form, "missing": missing,
            "published": bool(score and latest_publication and score.updated <= latest_publication)}


def section_releases(offering):
    return ReportRelease.objects.filter(section_id=offering.section_id, term_id=offering.term_id)


def student_publications(offering):
    return ReportSnapshot.objects.filter(release__in=section_releases(offering)).values_list(
        "student_id", "release__published").order_by("release__version")


@never_cache
@login_required
def marks(request, pk):
    offering = assigned(request, pk)
    students = Enrollment.objects.filter(section=offering.section, term=offering.term).select_related(
        "student").order_by("student__last_name", "student__first_name", "pk")
    scores = {score.enrollment_id: score for score in Score.objects.filter(
        offering=offering, enrollment__in=students)}
    publications = dict(student_publications(offering))
    after_publication = bool(publications) or section_releases(offering).exists()
    homework = Homework.objects.filter(offering=offering).exists()
    rows = []
    for enrollment in students:
        score = scores.get(enrollment.pk)
        form = mark_form(enrollment, score, correction=after_publication, homework=homework)
        rows.append(grade_row(enrollment, score, form, publications.get(enrollment.student_id)))
    return render(request, "reports/marks.html", {"offering": offering, "rows": rows,
        "after_publication": after_publication, "missing": sum(row["missing"] for row in rows)})


@never_cache
@login_required
def edit_mark(request, pk, student_pk):
    offering = assigned(request, pk)
    enrollment = get_object_or_404(Enrollment.objects.select_related("student"), pk=student_pk,
                                   section=offering.section, term=offering.term)
    fragment = request.method == "POST" and request.headers.get("X-Gradebook-Row") == "1"
    status = 200
    reload = False
    with transaction.atomic():
        score = Score.objects.filter(enrollment=enrollment, offering=offering).first()
        correction = section_releases(offering).exists()
        homework = Homework.objects.filter(offering=offering).exists()
        form = mark_form(enrollment, score, request.POST if request.method == "POST" else None,
                         correction=correction, homework=homework)
        if request.method == "POST":
            if fragment and correction and "reason" not in request.POST:
                form.add_error(None, "Reports were published. Reload before entering a correction.")
                status = 409
                reload = True
            elif form.is_valid():
                revision = form.cleaned_data["revision"]
                current = score_revision(score)
                # Forms already open during a rolling deployment may have a class fingerprint.
                if len(revision) == 64:
                    current = fingerprint(class_data(offering.section, offering.term))
                if revision != current:
                    form.add_error(None, "These marks changed. Reload before saving.")
                    status = 409
                    reload = True
                else:
                    try:
                        score = save_mark(request.user, enrollment, offering, form.cleaned_data)
                    except ValidationError as error:
                        form.add_error(None, error)
                    else:
                        if not fragment:
                            messages.success(request, "Mark saved to the draft.")
                            return redirect("marks", pk=pk)
                        form = mark_form(enrollment, score, correction=correction, homework=homework)
            if fragment and form.errors and status == 200:
                status = 422
        if fragment:
            publication = student_publications(offering).filter(student_id=enrollment.student_id).last()
            row = grade_row(enrollment, score, form, publication[1] if publication else None)
    if fragment:
        response = render(request, "reports/mark_row.html", {"offering": offering, "row": row,
            "after_publication": "reason" in request.POST, "reload": reload}, status=status)
        response["X-Gradebook-Row"] = "1"
        return response
    return render(request, "reports/form.html", {"title": f"Edit {enrollment.student} · {offering.subject}",
        "form": form, "back": "marks", "pk": pk, "offering": offering, "enrollment": enrollment}, status=status)


def review_scope(request, section_pk, term_pk):
    from .models import Section, Term
    if request.user.role != Role.PRINCIPAL:
        raise PermissionDenied
    return get_object_or_404(Section, pk=section_pk), get_object_or_404(Term, pk=term_pk)


@never_cache
@login_required
def review(request, section_pk, term_pk):
    section, term = review_scope(request, section_pk, term_pk)
    from .presentation_views import review_context
    context = review_context(request.user, section, term)
    rows = context["rows"]
    if rows:
        subjects = rows[0]["result"]["subjects"]
        columns_per_sheet = 8
        context["broadsheets"] = [
            {"subjects": subjects[start:start + columns_per_sheet],
             "rows": [{"enrollment": row["enrollment"], "average": row["result"]["average"],
                       "position": row["result"]["position"],
                       "marks": row["result"]["subjects"][start:start + columns_per_sheet]}
                      for row in rows]}
            for start in range(0, len(subjects) or 1, columns_per_sheet)
        ]
    return render(request, "reports/review.html", context)


@never_cache
@login_required
@require_POST
def approve(request, section_pk, term_pk):
    from .presentation_views import publish as publish_signed
    return publish_signed(request, section_pk, term_pk)


@never_cache
@login_required
def report(request, pk):
    if request.user.role != Role.STUDENT:
        raise PermissionDenied
    release = get_object_or_404(ReportRelease, pk=pk)
    if ReportHold.objects.filter(student=request.user, term=release.term, released__isnull=True).exists():
        raise PermissionDenied("Report access is on hold. Please check your fee account.")
    from .report_access import authorized_snapshot
    snapshot = authorized_snapshot(request.user, release, request.user.pk)
    return render(request, "reports/report.html", {"release": release, "result": snapshot.result,
                                                  "report_student": request.user})


@never_cache
@login_required
def imports(request, pk):
    offering = assigned(request, pk)
    preview = token = None
    error = None
    if request.method == "POST":
        try:
            if request.POST.get("token"):
                payload = signing.loads(request.POST["token"], salt="marks-import", max_age=900)
                if payload["actor"] != request.user.pk or payload["offering"] != pk:
                    raise PermissionDenied
                with transaction.atomic():
                    data = class_data(offering.section, offering.term)
                    if payload["fingerprint"] != fingerprint(data):
                        raise ValidationError("The class changed. Upload the file again.")
                    for row in payload["rows"]:
                        enrollment = get_object_or_404(Enrollment, pk=row["id"], section=offering.section, term=offering.term)
                        form = MarkForm(row)
                        if not form.is_valid():
                            raise ValidationError("Invalid preview.")
                        if ReportRelease.objects.filter(section=offering.section, term=offering.term).exists() and not form.cleaned_data["reason"]:
                            raise ValidationError("A correction reason is required.")
                        save_mark(request.user, enrollment, offering, form.cleaned_data)
                messages.success(request, "Upload saved to the draft.")
                return redirect("marks", pk=pk)
            upload = request.FILES.get("file")
            if not upload or upload.size > 65536:
                raise ValidationError("Choose a CSV file under 64 KB.")
            reader = csv.DictReader(io.StringIO(upload.read().decode("utf-8-sig")))
            if reader.fieldnames != ["registration", "test", "note", "exam", "reason"]:
                raise ValidationError("Use the header registration,test,note,exam,reason.")
            data = class_data(offering.section, offering.term)
            lookup = {s.student.username: s for s in data[0]}
            seen = set()
            rows = []
            for line, row in enumerate(reader, 2):
                if line > 502 or row.get("registration") not in lookup or row["registration"] in seen or None in row:
                    raise ValidationError(f"Row {line}: unknown or duplicate registration, extra columns or too many rows.")
                seen.add(row["registration"])
                form = MarkForm(row)
                if not form.is_valid():
                    raise ValidationError(f"Row {line}: {form.errors.as_text()}")
                if ReportRelease.objects.filter(section=offering.section, term=offering.term).exists() and not form.cleaned_data["reason"]:
                    raise ValidationError(f"Row {line}: correction reason required.")
                rows.append({"id": lookup[row["registration"]].pk, "registration": row["registration"],
                             **{k: str(v) if v is not None else "" for k, v in form.cleaned_data.items()}})
            if not rows:
                raise ValidationError("The file has no score rows.")
            preview = rows
            token = signing.dumps({"actor": request.user.pk, "offering": pk, "rows": rows,
                                   "fingerprint": fingerprint(data)}, salt="marks-import")
        except (ValidationError, UnicodeError, csv.Error, signing.BadSignature) as exc:
            error = str(exc)
    return render(request, "reports/import.html", {"offering": offering, "preview": preview, "token": token, "error": error})
