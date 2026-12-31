from datetime import timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import homework as service
from .models import (Enrollment, Homework, HomeworkFile, HomeworkNotice, HomeworkWork, Offering, Role)


def accessible_enrollments(user):
    if not user.is_active:
        return Enrollment.objects.none()
    if user.role == Role.STUDENT:
        return Enrollment.objects.filter(student=user)
    if user.role == Role.GUARDIAN:
        return Enrollment.objects.filter(student__role=Role.STUDENT, student__is_active=True,
            student__student_guardian_links__guardian=user,
            student__student_guardian_links__revoked_at__isnull=True).distinct()
    return Enrollment.objects.none()


class HomeworkForm(forms.Form):
    title = forms.CharField(max_length=160)
    instructions = forms.CharField(max_length=5000, widget=forms.Textarea)
    due = forms.DateTimeField(input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}))
    possible = forms.DecimalField(min_value=Decimal("0.5"), max_value=Decimal("99999.9"),
                                  step_size=Decimal("0.5"), decimal_places=1)
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput, required=False)


@never_cache
@login_required
def index(request):
    user = request.user
    if user.role == Role.TEACHER:
        offerings = Offering.objects.filter(teachers=user).select_related("section", "term", "subject")
        items = Homework.objects.filter(offering__in=offerings).select_related("offering__subject", "offering__section")
        return render(request, "homework/index.html", {"items": items.order_by("-due"),
            "offerings": offerings.order_by("-term__current", "section__level"), "teacher": True})
    if user.role not in (Role.STUDENT, Role.GUARDIAN):
        raise PermissionDenied
    rows = []
    for enrollment in accessible_enrollments(user).select_related("student", "section", "term"):
        for item in Homework.objects.filter(offering__section_id=enrollment.section_id,
                offering__term_id=enrollment.term_id).select_related("offering__subject"):
            work = HomeworkWork.objects.filter(homework=item, enrollment=enrollment).first()
            rows.append({"item": item, "enrollment": enrollment, "status": work_status(work)})
    rows.sort(key=lambda r: r["item"].due, reverse=True)
    return render(request, "homework/index.html", {"rows": rows})


def work_status(work):
    if not work:
        return "Pending"
    latest_attempt = work.attempts.order_by("-number").first()
    if work.grades.exists():
        grade = work.grades.order_by("-attempt__number", "-number").first()
        if latest_attempt and grade.attempt_id != latest_attempt.pk:
            return "Submitted · awaiting grading"
        if grade.attempt_id is None:
            return "Confirmed missing"
        return "Published grade"
    return "Submitted" if latest_attempt else "Pending"


@never_cache
@login_required
def create(request, offering_pk):
    offering = get_object_or_404(Offering.objects.select_related("section", "term", "subject"), pk=offering_pk)
    service.require_teacher(request.user, offering)
    form = HomeworkForm(request.POST if request.method == "POST" else None,
                        initial={"due": timezone.localtime(timezone.now()+timedelta(days=7))})
    if request.method == "POST" and form.is_valid():
        try:
            item = service.create_homework(request.user, offering, form.cleaned_data["title"],
                form.cleaned_data["instructions"], form.cleaned_data["due"], form.cleaned_data["possible"])
            messages.success(request, "Homework published.")
            return redirect("homework-manage", pk=item.pk)
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, "homework/form.html", {"form": form, "offering": offering, "title": "Create homework"})


@never_cache
@login_required
def edit(request, pk):
    item = get_object_or_404(Homework.objects.select_related("offering"), pk=pk)
    service.require_teacher(request.user, item.offering)
    form = HomeworkForm(request.POST if request.method == "POST" else None, initial={
        "title": item.title, "instructions": item.instructions, "due": timezone.localtime(item.due),
        "possible": item.possible, "revision": item.revision})
    form.fields["possible"].disabled = True
    form.fields["revision"].required = True
    if request.method == "POST" and form.is_valid():
        try:
            service.edit_homework(request.user, pk, form.cleaned_data["revision"], form.cleaned_data["title"],
                                  form.cleaned_data["instructions"], form.cleaned_data["due"])
            messages.success(request, "Homework updated.")
            return redirect("homework-manage", pk=pk)
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, "homework/form.html", {"form": form, "offering": item.offering, "title": "Edit homework"})


@never_cache
@login_required
def manage(request, pk):
    item = get_object_or_404(Homework.objects.select_related("offering__section", "offering__subject"), pk=pk)
    service.require_teacher(request.user, item.offering)
    enrollments = Enrollment.objects.filter(section_id=item.offering.section_id,
        term_id=item.offering.term_id).select_related("student")
    works = {w.enrollment_id: w for w in HomeworkWork.objects.filter(homework=item)}
    rows = [{"enrollment": e, "status": work_status(works.get(e.pk))} for e in enrollments]
    return render(request, "homework/manage.html", {"item": item, "rows": rows})


class SubmissionForm(forms.Form):
    text = forms.CharField(required=False, max_length=10000, widget=forms.Textarea)
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


@never_cache
@login_required
def detail(request, pk, enrollment_pk):
    item = get_object_or_404(Homework.objects.select_related("offering__section", "offering__subject"), pk=pk)
    enrollment = get_object_or_404(accessible_enrollments(request.user).select_related("student"),
        pk=enrollment_pk, section_id=item.offering.section_id, term_id=item.offering.term_id)
    work = HomeworkWork.objects.filter(homework=item, enrollment=enrollment).first()
    can_submit = request.user.role == Role.STUDENT and (not work or not work.attempts.exists() or work.allow_attempt)
    form = SubmissionForm(request.POST if request.method == "POST" else None,
                          initial={"revision": work.revision if work else 0})
    if request.method == "POST":
        if not can_submit:
            raise PermissionDenied
        if form.is_valid():
            try:
                service.submit(request.user, item, enrollment, form.cleaned_data["text"],
                               request.FILES.getlist("files"), form.cleaned_data["revision"])
                messages.success(request, "Submission saved.")
                return redirect("homework-detail", pk=pk, enrollment_pk=enrollment_pk)
            except ValidationError as exc:
                form.add_error(None, exc)
    grades = work.grades.order_by("-attempt__number", "-number") if work else []
    grade = grades.first() if work else None
    return render(request, "homework/detail.html", {"item": item, "enrollment": enrollment, "work": work,
        "grade": grade, "can_submit": can_submit, "form": form, "status": work_status(work),
        "attempts": work.attempts.prefetch_related("files").order_by("-number") if work else []})


class GradeForm(forms.Form):
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    attempt = forms.IntegerField(min_value=1)
    score = forms.DecimalField(required=False, min_value=0, decimal_places=1, step_size=Decimal("0.5"))
    feedback = forms.CharField(required=False, max_length=2000, widget=forms.Textarea)
    reason = forms.CharField(required=False, max_length=300, label="Reason for correcting a published grade")


@never_cache
@login_required
def grade(request, pk, enrollment_pk):
    item = get_object_or_404(Homework.objects.select_related("offering__section", "offering__subject"), pk=pk)
    service.require_teacher(request.user, item.offering)
    enrollment = get_object_or_404(Enrollment.objects.select_related("student"), pk=enrollment_pk,
        section_id=item.offering.section_id, term_id=item.offering.term_id)
    work = HomeworkWork.objects.filter(homework=item, enrollment=enrollment).first()
    initial = {"revision": work.revision if work else 0}
    if work and work.draft_attempt_id:
        initial.update(attempt=work.draft_attempt_id, score=work.draft_score, feedback=work.draft_feedback)
    elif work:
        latest = work.grades.filter(attempt__isnull=False).order_by("-attempt__number", "-number").first()
        attempt = work.attempts.order_by("-number").first()
        if latest:
            initial.update(attempt=latest.attempt_id, score=latest.score, feedback=latest.feedback)
        elif attempt:
            initial["attempt"] = attempt.pk
    form = GradeForm(request.POST if request.method == "POST" else None, initial=initial)
    if work:
        form.fields["attempt"].widget = forms.Select(choices=[(a.pk, f"Attempt {a.number}") for a in work.attempts.all()])
    error = ""
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "open":
                service.open_attempt(request.user, item, enrollment, int(request.POST.get("revision", "")))
                return redirect("homework-grade", pk=pk, enrollment_pk=enrollment_pk)
            if action == "missing":
                service.grade_work(request.user, item, enrollment, int(request.POST.get("revision", "")),
                    None, None, "", request.POST.get("reason", "")[:300], "missing")
                return redirect("homework-grade", pk=pk, enrollment_pk=enrollment_pk)
            if action not in ("draft", "publish"):
                raise ValidationError("Choose a grading action.")
            if form.is_valid():
                data = form.cleaned_data
                service.grade_work(request.user, item, enrollment, data["revision"], data["attempt"],
                                   data["score"], data["feedback"], data["reason"], action)
                messages.success(request, "Grade saved." if action == "draft" else "Grade published.")
                return redirect("homework-grade", pk=pk, enrollment_pk=enrollment_pk)
        except (ValueError, ValidationError) as exc:
            error = str(exc)
    return render(request, "homework/grade.html", {"item": item, "enrollment": enrollment, "work": work,
        "form": form, "error": error, "revision": work.revision if work else 0,
        "attempts": work.attempts.prefetch_related("files").order_by("-number") if work else [],
        "grades": work.grades.order_by("-number") if work else []})


@never_cache
@login_required
def notes(request, offering_pk):
    offering = get_object_or_404(Offering.objects.select_related("section", "term", "subject"), pk=offering_pk)
    service.require_teacher(request.user, offering)
    enrollments = list(Enrollment.objects.filter(section_id=offering.section_id,
        term_id=offering.term_id).select_related("student"))
    states = service.note_states(enrollments, [offering])
    error = ""
    if request.method == "POST":
        try:
            enrollment_id = int(request.POST.get("enrollment", ""))
        except ValueError:
            raise PermissionDenied
        enrollment = get_object_or_404(Enrollment, pk=enrollment_id,
            section_id=offering.section_id, term_id=offering.term_id)
        try:
            service.confirm_note(request.user, enrollment, offering, request.POST.get("fingerprint", ""),
                                 request.POST.get("reason", ""))
            return redirect("homework-notes", offering_pk=offering_pk)
        except ValidationError as exc:
            error = str(exc)
    return render(request, "homework/notes.html", {"offering": offering, "error": error, "rows": [
        {"enrollment": e, "state": states.get((e.pk, offering.pk))} for e in enrollments]})


@never_cache
@login_required
def download(request, pk):
    file = get_object_or_404(HomeworkFile.objects.select_related(
        "attempt__work__homework__offering", "attempt__work__enrollment"), pk=pk)
    work = file.attempt.work
    if not service.teacher_for(request.user, work.homework.offering):
        if not (request.user.is_active and request.user.role == Role.STUDENT and
                work.enrollment.student_id == request.user.pk):
            raise PermissionDenied
    response = FileResponse(file.file.open("rb"), as_attachment=True, filename=file.name,
                            content_type="application/octet-stream")
    response["X-Content-Type-Options"] = "nosniff"
    return response


def visible_notices(user):
    scope = Q(pk__in=[])
    for section, term in accessible_enrollments(user).values_list("section_id", "term_id").distinct():
        scope |= Q(homework__offering__section_id=section, homework__offering__term_id=term)
    return HomeworkNotice.objects.filter(scope, recipient=user, available__lte=timezone.now())


@never_cache
@login_required
def notices(request):
    if request.user.role not in (Role.STUDENT, Role.GUARDIAN):
        raise PermissionDenied
    items = visible_notices(request.user).select_related("homework").order_by("-available")
    return render(request, "homework/notices.html", {"notices": items})


@never_cache
@login_required
@require_POST
def read_notice(request, pk):
    item = get_object_or_404(visible_notices(request.user), pk=pk)
    if not item.read_at:
        item.read_at = timezone.now()
        item.save(update_fields=["read_at"])
    return redirect("homework-notices")
