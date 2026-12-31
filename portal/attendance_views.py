from datetime import date
import calendar

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .attendance import academic_admin, can_edit, in_term_entries, review_excuse, save_attendance
from .models import AttendanceEntry, ClassTeacher, Enrollment, Role, SchoolHoliday
from .operations import school_today


class EntryForm(forms.Form):
    status = forms.ChoiceField(choices=[("present", "Present"), ("absent", "Absent"),
                                         ("late", "Late"), ("pending", "Request excuse")])
    arrival = forms.TimeField(required=False, widget=forms.TimeInput(attrs={"type": "time"}))
    excuse_reason = forms.CharField(required=False, max_length=300)
    reason = forms.CharField(required=False, max_length=300, label="Correction reason")
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)


def assignment_for(user, pk):
    assignment = get_object_or_404(ClassTeacher.objects.select_related("section", "term"), pk=pk)
    if not academic_admin(user) and not (user.role == Role.TEACHER and assignment.teacher_id == user.pk):
        raise PermissionDenied
    return assignment


def parse_day(value):
    try:
        return date.fromisoformat(value) if value else school_today()
    except ValueError:
        raise PermissionDenied


def entry_row(enrollment, day, entry):
    initial = {"revision": entry.revision if entry else 0}
    if entry:
        initial.update(status=entry.status if entry.status != "excused" else "pending",
                       arrival=entry.arrival, excuse_reason=entry.excuse_reason)
    return {"enrollment": enrollment, "day": day, "entry": entry, "form": EntryForm(initial=initial, auto_id=f"attendance-{enrollment.pk}-%s")}


@never_cache
@login_required
def index(request):
    user = request.user
    if user.role == Role.STUDENT:
        entries = in_term_entries(AttendanceEntry.objects.filter(enrollment__student=user)).select_related("enrollment__section", "enrollment__term")
        return render(request, "attendance/history.html", {"entries": entries.order_by("-date")})
    assignments = ClassTeacher.objects.select_related("section", "term", "teacher")
    if not academic_admin(user):
        if user.role != Role.TEACHER:
            raise PermissionDenied
        assignments = assignments.filter(teacher=user)
    context = {"assignments": assignments.order_by("-term__current", "section__level")}
    if academic_admin(user):
        day = parse_day(request.GET.get("date"))
        counts = AttendanceEntry.objects.filter(date=day).values("status").annotate(total=Count("pk"))
        context.update(summary_date=day, summary=[{"status": AttendanceEntry.Status(row["status"]).label,
                                                  "total": row["total"]} for row in counts])
    return render(request, "attendance/index.html", context)


@never_cache
@login_required
def register(request, pk):
    assignment = assignment_for(request.user, pk)
    day = parse_day(request.GET.get("date"))
    students = Enrollment.objects.filter(section=assignment.section, term=assignment.term).select_related("student").order_by("student__last_name")
    entries = {e.enrollment_id: e for e in AttendanceEntry.objects.filter(enrollment__in=students, date=day)}
    rows = [entry_row(s, day, entries.get(s.pk)) for s in students]
    holidays = dict(SchoolHoliday.objects.filter(date__year=day.year, date__month=day.month).values_list("date", "name"))
    dates = [date(day.year, day.month, n) for n in range(1, calendar.monthrange(day.year, day.month)[1]+1)]
    term = assignment.term
    readonly_reason = ""
    if day in holidays:
        readonly_reason = "Holiday · " + holidays[day]
    elif not term.start_date or day < term.start_date or (term.end_date and day > term.end_date):
        readonly_reason = "Outside the configured term."
    elif day > school_today() or day.weekday() >= 5:
        readonly_reason = "Attendance can only be recorded on school weekdays up to today."
    return render(request, "attendance/register.html", {"assignment": assignment, "day": day, "rows": rows,
        "holiday": holidays.get(day), "readonly_reason": readonly_reason, "dates": [{"date": d, "holiday": holidays.get(d)} for d in dates]})


@never_cache
@login_required
@require_POST
def mark(request, pk, enrollment_pk):
    assignment = assignment_for(request.user, pk)
    enrollment = get_object_or_404(Enrollment.objects.select_related("student"), pk=enrollment_pk,
                                   section=assignment.section, term=assignment.term)
    day = parse_day(request.POST.get("date"))
    form = EntryForm(request.POST, auto_id=f"attendance-{enrollment.pk}-%s")
    if form.is_valid():
        try:
            entry = save_attendance(request.user, enrollment, day, form.cleaned_data["status"],
                form.cleaned_data["arrival"], form.cleaned_data["excuse_reason"], form.cleaned_data["reason"],
                form.cleaned_data["revision"])
            if request.headers.get("HX-Request") != "true":
                messages.success(request, "Attendance saved.")
                return redirect(f"/portal/attendance/register/{pk}/?date={day.isoformat()}")
            row = entry_row(enrollment, day, entry)
            row["assignment"] = assignment
            row["saved"] = True
            return render(request, "attendance/row.html", row)
        except ValidationError as error:
            form.add_error(None, error)
    if request.headers.get("HX-Request") != "true":
        return render(request, "attendance/error.html", {"form": form, "assignment": assignment, "day": day})
    entry = AttendanceEntry.objects.filter(enrollment=enrollment, date=day).first()
    return render(request, "attendance/row.html", {"enrollment": enrollment, "day": day, "entry": entry,
                                                  "form": form, "assignment": assignment})


@never_cache
@login_required
def history(request, pk):
    assignment = assignment_for(request.user, pk)
    entries = in_term_entries(AttendanceEntry.objects.filter(enrollment__section=assignment.section,
        enrollment__term=assignment.term)).select_related("enrollment__student").order_by("-date", "enrollment__student__last_name")
    return render(request, "attendance/history.html", {"entries": entries, "assignment": assignment})


@never_cache
@login_required
def review(request):
    if not academic_admin(request.user):
        raise PermissionDenied
    entries = AttendanceEntry.objects.filter(status=AttendanceEntry.Status.PENDING).select_related(
        "enrollment__student", "enrollment__section").order_by("date")
    return render(request, "attendance/review.html", {"entries": entries})


@never_cache
@login_required
@require_POST
def decide(request, pk):
    if not academic_admin(request.user):
        raise PermissionDenied
    if request.POST.get("decision") not in ["approve", "reject"]:
        raise PermissionDenied
    try:
        revision = int(request.POST.get("revision", ""))
        review_excuse(request.user, pk, revision, request.POST["decision"] == "approve",
                      request.POST.get("note", "")[:300])
        messages.success(request, "Excuse reviewed.")
    except AttendanceEntry.DoesNotExist:
        raise Http404("Attendance entry no longer exists.")
    except (ValueError, ValidationError) as error:
        messages.error(request, str(error))
    return redirect("attendance-review")


@never_cache
@login_required
def changes(request, pk):
    entry = get_object_or_404(AttendanceEntry.objects.select_related("enrollment"), pk=pk)
    if not can_edit(request.user, entry.enrollment):
        raise PermissionDenied
    return render(request, "attendance/changes.html", {"entry": entry, "changes": entry.changes.select_related("actor")})
