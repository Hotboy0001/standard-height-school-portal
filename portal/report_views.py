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

from .models import AuditEvent, Enrollment, Offering, ReportHold, ReportRelease, ReportSnapshot, Role, Score, ScoreChange
from .reports import calculate, class_data, fingerprint, publish


class MarkForm(forms.Form):
    test = forms.DecimalField(min_value=0, max_value=30, required=False, step_size=Decimal("0.5"))
    note = forms.DecimalField(min_value=0, max_value=10, required=False, step_size=Decimal("0.5"))
    exam = forms.DecimalField(min_value=0, max_value=60, required=False, step_size=Decimal("0.5"))
    reason = forms.CharField(max_length=300, required=False)
    revision = forms.CharField(widget=forms.HiddenInput, required=False)


def assigned(request, pk):
    if request.user.role != Role.TEACHER:
        raise PermissionDenied
    return get_object_or_404(Offering, pk=pk, teachers=request.user, term__current=True)


def save_mark(actor, enrollment, offering, values):
    old = Score.objects.filter(enrollment=enrollment, offering=offering).first()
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


@never_cache
@login_required
def marks(request, pk):
    offering = assigned(request, pk)
    students, _, scores = class_data(offering.section, offering.term)
    return render(request, "reports/marks.html", {"offering": offering, "rows": [
        (s, scores.get((s.pk, offering.pk))) for s in students]})


@never_cache
@login_required
def edit_mark(request, pk, student_pk):
    offering = assigned(request, pk)
    enrollment = get_object_or_404(Enrollment, pk=student_pk, section=offering.section, term=offering.term)
    score = Score.objects.filter(enrollment=enrollment, offering=offering).first()
    initial = {key: getattr(score, key) for key in ("test", "note", "exam")} if score else {}
    initial["revision"] = fingerprint(class_data(offering.section, offering.term))
    form = MarkForm(request.POST if request.method == "POST" else None, initial=initial)
    form.fields["revision"].required = False
    if request.method == "POST":
        if ReportRelease.objects.filter(section=offering.section, term=offering.term).exists():
            form.fields["reason"].required = True
        if form.is_valid():
            with transaction.atomic():
                if form.cleaned_data["revision"] != fingerprint(class_data(offering.section, offering.term)):
                    form.add_error(None, "The class changed. Reload the form before saving.")
                    return render(request, "reports/form.html", {"title": "Edit mark", "form": form, "back": "marks", "pk": pk}, status=409)
                save_mark(request.user, enrollment, offering, form.cleaned_data)
            messages.success(request, "Mark saved to the draft.")
            return redirect("marks", pk=pk)
    return render(request, "reports/form.html", {"title": f"Edit {enrollment.student} · {offering.subject}",
                                                  "form": form, "back": "marks", "pk": pk})


def review_scope(request, section_pk, term_pk):
    from .models import Section, Term
    if request.user.role != Role.PRINCIPAL:
        raise PermissionDenied
    return get_object_or_404(Section, pk=section_pk), get_object_or_404(Term, pk=term_pk)


@never_cache
@login_required
def review(request, section_pk, term_pk):
    section, term = review_scope(request, section_pk, term_pk)
    data = class_data(section, term)
    results = calculate(data)
    return render(request, "reports/review.html", {"section": section, "term": term,
        "rows": [(s.student, results[s.pk]) for s in data[0]], "fingerprint": fingerprint(data),
        "changes": ScoreChange.objects.filter(score__offering__section=section, score__offering__term=term)
        .select_related("actor", "score__enrollment__student").order_by("-created")[:50]})


@never_cache
@login_required
@require_POST
def approve(request, section_pk, term_pk):
    section, term = review_scope(request, section_pk, term_pk)
    try:
        publish(request.user, section, term, request.POST.get("fingerprint", ""))
    except ValidationError as error:
        return HttpResponse(error.message, status=409)
    messages.success(request, "Reports approved and published.")
    return redirect("review", section_pk=section_pk, term_pk=term_pk)


@never_cache
@login_required
def report(request, pk):
    if request.user.role != Role.STUDENT:
        raise PermissionDenied
    release = get_object_or_404(ReportRelease, pk=pk)
    if ReportHold.objects.filter(student=request.user, term=release.term, released__isnull=True).exists():
        raise PermissionDenied("Report access is on hold. Please check your fee account.")
    latest = ReportRelease.objects.filter(section=release.section, term=release.term).order_by("-version").first()
    if latest.pk != release.pk:
        raise PermissionDenied
    snapshot = get_object_or_404(ReportSnapshot, release=release, student=request.user)
    return render(request, "reports/report.html", {"release": release, "result": snapshot.result})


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
