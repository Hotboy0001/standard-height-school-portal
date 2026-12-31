from datetime import date, timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache

from . import remarks
from .guardian_views import child_for
from .models import (ClassTeacher, Enrollment, Offering, Role, SubjectRemark, WeeklyRemark, WeeklyRemarkVersion)
from .operations import school_today


def scope_for(user, kind, pk):
    if user.role != Role.TEACHER or not user.is_active:
        raise PermissionDenied
    if kind == "class":
        assignment = get_object_or_404(ClassTeacher.objects.select_related("section", "term"), pk=pk, teacher=user)
        return assignment.section, assignment.term, None
    if kind == "subject":
        offering = get_object_or_404(Offering.objects.select_related("section", "term", "subject"), pk=pk, teachers=user)
        return offering.section, offering.term, offering
    raise PermissionDenied


def weeks_for(term):
    if not term.start_date or not term.end_date or school_today() < term.start_date:
        return []
    first = term.start_date - timedelta(days=term.start_date.weekday())
    last = min(school_today(), term.end_date)
    weeks = []
    while first <= last:
        try:
            weeks.append((first, remarks.week_end(term, first)))
        except ValidationError:
            pass
        first += timedelta(days=7)
    return list(reversed(weeks))


@never_cache
@login_required
def index(request):
    if request.user.role != Role.TEACHER:
        raise PermissionDenied
    classes = ClassTeacher.objects.filter(teacher=request.user).select_related("section", "term").order_by("-term_id")
    subjects = Offering.objects.filter(teachers=request.user).select_related("section", "term", "subject").order_by("-term_id")
    return render(request, "remarks/index.html", {"classes": classes, "subjects": subjects})


@never_cache
@login_required
def roster(request, kind, pk):
    section, term, offering = scope_for(request.user, kind, pk)
    weeks = weeks_for(term)
    raw = request.GET.get("week")
    try:
        selected = date.fromisoformat(raw) if raw else (weeks[0][0] if weeks else None)
    except ValueError:
        raise PermissionDenied
    if selected and selected not in [w[0] for w in weeks]:
        raise PermissionDenied
    enrollments = list(Enrollment.objects.filter(section=section, term=term).select_related("student").order_by("student__last_name"))
    weekly = {r.enrollment_id: r for r in WeeklyRemark.objects.filter(enrollment__in=enrollments, teacher=request.user,
        offering=offering, week_start=selected).prefetch_related("versions")} if selected else {}
    finals = {r.enrollment_id: r for r in SubjectRemark.objects.filter(enrollment__in=enrollments, teacher=request.user,
        offering=offering).prefetch_related("versions")} if offering else {}
    rows = []
    for enrollment in enrollments:
        item = weekly.get(enrollment.pk)
        final = finals.get(enrollment.pk)
        rows.append({"enrollment": enrollment, "weekly": item, "published": bool(item and item.versions.all()),
                     "final": bool(final and final.versions.all())})
    return render(request, "remarks/roster.html", {"section": section, "term": term, "offering": offering,
        "kind": kind, "scope_pk": pk, "weeks": weeks, "selected": selected, "rows": rows})


class RemarkForm(forms.Form):
    text = forms.CharField(max_length=1500, widget=forms.Textarea)
    reason = forms.CharField(max_length=300, required=False, label="Reason for a correction or late publication")
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


@never_cache
@login_required
def edit(request, kind, pk, enrollment_pk, mode):
    section, term, offering = scope_for(request.user, kind, pk)
    enrollment = get_object_or_404(Enrollment.objects.select_related("student", "section", "term"),
                                   pk=enrollment_pk, section=section, term=term)
    if mode not in ("weekly", "final") or (mode == "final" and not offering):
        raise PermissionDenied
    week = None
    if mode == "weekly":
        try:
            week = date.fromisoformat(request.POST.get("week", "") if request.method == "POST" else request.GET.get("week", ""))
            if week not in [w[0] for w in weeks_for(term)]:
                raise ValueError
        except ValueError:
            raise PermissionDenied
        record = WeeklyRemark.objects.filter(enrollment=enrollment, teacher=request.user, offering=offering, week_start=week).first()
        initial = {"text": record.draft if record else "", "revision": record.revision if record else 0}
    else:
        record = SubjectRemark.objects.filter(enrollment=enrollment, teacher=request.user, offering=offering).first()
        latest = record.versions.order_by("-number").first() if record else None
        initial = {"text": latest.text if latest else "", "revision": latest.number if latest else 0}
    history = record.versions.order_by("-number") if record else []
    form = RemarkForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        action = request.POST.get("action")
        if action not in (("draft", "publish") if mode == "weekly" else ("save",)):
            raise PermissionDenied
        try:
            values = form.cleaned_data
            if mode == "weekly":
                remarks.save_weekly(request.user, enrollment, offering, week, values["text"], values["revision"],
                                    action == "publish", values["reason"])
            else:
                remarks.save_subject(request.user, enrollment, offering, values["text"], values["revision"], values["reason"])
            messages.success(request, "Remark published." if action == "publish" else "Remark saved.")
            return redirect(f"/portal/remarks/{kind}/{pk}/" + (f"?week={week.isoformat()}" if week else ""))
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, "remarks/edit.html", {"form": form, "enrollment": enrollment, "offering": offering,
        "week": week, "mode": mode, "kind": kind, "scope_pk": pk, "history": history})


def published_rows(student):
    records = WeeklyRemark.objects.filter(enrollment__student=student, versions__isnull=False).select_related(
        "teacher", "offering__subject", "enrollment__term").distinct().prefetch_related(
        Prefetch("versions", queryset=WeeklyRemarkVersion.objects.order_by("-number"), to_attr="published_versions"))
    return [{"remark": r, "version": r.published_versions[0]} for r in records.order_by("-week_start", "teacher_id")]


@never_cache
@login_required
def student_view(request):
    if request.user.role != Role.STUDENT:
        raise PermissionDenied
    return render(request, "remarks/published.html", {"student": request.user, "rows": published_rows(request.user)})


@never_cache
@login_required
def parent_view(request, pk):
    student = child_for(request.user, pk)
    return render(request, "remarks/published.html", {"student": student, "rows": published_rows(student)})
