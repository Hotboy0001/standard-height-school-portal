import csv
import io
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .grading import HALF_MARKS, save_mark, score_revision
from .models import Enrollment, Offering, ReportRelease, Role, Score
from .reports import calculate, class_data, fingerprint


class MarkForm(forms.Form):
    test = forms.DecimalField(min_value=0, max_value=30, required=False, step_size=Decimal("0.5"))
    note = forms.DecimalField(min_value=0, max_value=10, required=False, step_size=Decimal("0.5"))
    exam = forms.DecimalField(min_value=0, max_value=60, required=False, step_size=Decimal("0.5"))
    reason = forms.CharField(max_length=300, required=False)
    revision = forms.CharField(widget=forms.HiddenInput, required=False)

    def clean(self):
        cleaned = super().clean()
        for key in ("test", "note", "exam"):
            value = cleaned.get(key)
            if value is not None and value not in HALF_MARKS:
                self.add_error(key, "Use whole or half marks.")
        return cleaned


def assigned(request, pk):
    if request.user.role != Role.TEACHER:
        raise PermissionDenied
    return get_object_or_404(Offering, pk=pk, teachers=request.user, term__current=True)


def gradebook_form(enrollment, offering, score=None, data=None, inline=False, policy=None):
    from .models import Homework
    initial = {key: getattr(score, key) for key in ("test", "note", "exam")} if score else {}
    initial["revision"] = score_revision(score, enrollment.pk, offering.pk)
    form = MarkForm(data, initial=initial, auto_id=f"mark-{enrollment.pk}-%s")
    released, homework = policy if policy is not None else (
        ReportRelease.objects.filter(section=offering.section, term=offering.term).exists(),
        Homework.objects.filter(offering=offering).exists())
    form.fields["reason"].required = released
    if homework:
        form.fields["note"].disabled = True
    for key, maximum in (("test", 30), ("note", 10), ("exam", 60)):
        form.fields[key].widget = forms.NumberInput(attrs={"min": 0, "max": maximum, "step": "0.5",
            **({"form": f"mark-form-{enrollment.pk}"} if inline else {}), "aria-label": f"{enrollment.student} {key}"})
    if inline:
        for key in ("reason", "revision"):
            form.fields[key].widget.attrs["form"] = f"mark-form-{enrollment.pk}"
    return form


def gradebook_row(enrollment, offering, score, published=None, form=None, policy=None):
    missing = sum(not score or getattr(score, key) is None for key in ("test", "note", "exam"))
    state = ("Missing" if missing else "Published" if published and score and score.updated <= published
             else "Draft")
    return {"enrollment": enrollment, "score": score, "form": form or gradebook_form(enrollment, offering, score, inline=True, policy=policy),
            "state": state, "missing": missing, "offering": offering}


def gradebook_counts(offering):
    students = Enrollment.objects.filter(section=offering.section, term=offering.term).count()
    from django.db.models import Count
    counts = Score.objects.filter(offering=offering, enrollment__section=offering.section,
        enrollment__term=offering.term).aggregate(test=Count("test"), note=Count("note"), exam=Count("exam"))
    return {"students": students, "missing": students * 3 - sum(counts.values())}


@never_cache
@login_required
def marks(request, pk):
    offering = assigned(request, pk)
    students, _, scores = class_data(offering.section, offering.term)
    from .models import ReportSnapshot
    published = {}
    for student_id, timestamp in ReportSnapshot.objects.filter(release__section=offering.section,
            release__term=offering.term).order_by("release__published").values_list("student_id", "release__published"):
        published[student_id] = timestamp
    from .models import Homework
    policy = (ReportRelease.objects.filter(section=offering.section, term=offering.term).exists(),
              Homework.objects.filter(offering=offering).exists())
    rows = [gradebook_row(e, offering, scores.get((e.pk, offering.pk)), published.get(e.student_id), policy=policy)
            for e in students]
    return render(request, "reports/marks.html", {"offering": offering, "rows": rows, **gradebook_counts(offering)})


@never_cache
@login_required
def edit_mark(request, pk, student_pk):
    offering = assigned(request, pk)
    enrollment = get_object_or_404(Enrollment, pk=student_pk, section=offering.section, term=offering.term)
    score = Score.objects.filter(enrollment=enrollment, offering=offering).first()
    form = gradebook_form(enrollment, offering, score, request.POST if request.method == "POST" else None,
                          inline=request.headers.get("X-Gradebook-Row") == "1")
    form.fields["revision"].required = False
    if request.method == "POST":
        if ReportRelease.objects.filter(section=offering.section, term=offering.term).exists():
            form.fields["reason"].required = True
        if form.is_valid():
            try:
                with transaction.atomic():
                    Enrollment.objects.select_for_update().get(pk=enrollment.pk)
                    current = Score.objects.filter(enrollment=enrollment, offering=offering).first()
                    if form.cleaned_data["revision"] != score_revision(current, enrollment.pk, offering.pk):
                        form.add_error(None, "This mark changed. Reload the form before saving.")
                        if request.headers.get("X-Gradebook-Row") == "1":
                            return row_response(request, enrollment, offering, current, form, error=True)
                        return render(request, "reports/form.html", {"title": "Edit mark", "form": form, "back": "marks", "pk": pk}, status=409)
                    if ReportRelease.objects.filter(section=offering.section, term=offering.term).exists() and not form.cleaned_data["reason"]:
                        raise ValidationError("A correction reason is required.")
                    save_mark(request.user, enrollment, offering, form.cleaned_data)
                if request.headers.get("X-Gradebook-Row") == "1":
                    return row_response(request, enrollment, offering, Score.objects.get(enrollment=enrollment, offering=offering), saved=True)
                messages.success(request, "Mark saved to the draft.")
                return redirect("marks", pk=pk)
            except ValidationError as exc:
                form.add_error(None, exc)
        if request.headers.get("X-Gradebook-Row") == "1":
            return row_response(request, enrollment, offering, score, form, error=True)
    return render(request, "reports/form.html", {"title": f"Edit {enrollment.student} · {offering.subject}",
                                                  "form": form, "back": "marks", "pk": pk})


def row_response(request, enrollment, offering, score, form=None, error=False, saved=False):
    from .models import ReportSnapshot
    published = ReportSnapshot.objects.filter(student=enrollment.student, release__section=offering.section,
        release__term=offering.term).order_by("-release__published").values_list("release__published", flat=True).first()
    row = gradebook_row(enrollment, offering, score, published, form)
    response = render(request, "reports/mark_row.html", {"row": row, "offering": offering, "row_error": error, "saved": saved})
    counts = gradebook_counts(offering)
    response["X-Missing-Count"] = str(counts["missing"])
    return response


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
    return render(request, "reports/review.html", review_context(request.user, section, term))


@never_cache
@login_required
def broadsheet(request, section_pk, term_pk):
    section, term = review_scope(request, section_pk, term_pk)
    data = class_data(section, term)
    results = calculate(data)
    groups = []
    for start in range(0, len(data[1]), 8):
        offerings = data[1][start:start+8]
        groups.append({"offerings": offerings, "rows": [
            {"student": e.student, "subjects": results[e.pk]["subjects"][start:start+8],
             "average": results[e.pk]["average"], "position": results[e.pk]["position"]}
            for e in data[0]]})
    return render(request, "reports/broadsheet.html", {"section": section, "term": term, "groups": groups})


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
                if any(value is None for value in row.values()):
                    raise ValidationError(f"Row {line}: missing columns. Use explicit blank cells.")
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
