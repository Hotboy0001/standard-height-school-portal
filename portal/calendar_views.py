import calendar
import hashlib
import json
from datetime import date

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.core import signing
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import school_calendar as service
from .models import Account, AnnouncementContact, AttendanceEntry, AuditEvent, CalendarEntry, CalendarNotice, CalendarPreference, Offering, Role, Section, Term
from .operations import school_today


class EntryForm(forms.ModelForm):
    expected = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    preview = forms.CharField(required=False, widget=forms.HiddenInput)
    acknowledge = forms.BooleanField(required=False, label="I acknowledge the displayed scheduling conflicts")
    confirm = forms.BooleanField(required=False, label="Confirm the holiday change affecting recorded attendance")

    class Meta:
        model = CalendarEntry
        fields = ["kind", "title", "section", "term", "offering", "supervisor", "public", "start_date",
                  "end_date", "start_time", "end_time", "venue", "description"]
        widgets = {k: forms.DateInput(attrs={"type": "date"}) for k in ("start_date", "end_date")}
        widgets.update({k: forms.TimeInput(attrs={"type": "time"}) for k in ("start_time", "end_time")})

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["section"].queryset = Section.objects.order_by("level", "stream")
        self.fields["term"].queryset = Term.objects.order_by("-current", "-start_date")
        self.fields["offering"].queryset = Offering.objects.select_related("section", "term", "subject")
        self.fields["supervisor"].queryset = Account.objects.filter(role=Role.TEACHER, is_active=True)
        self.fields["expected"].initial = self.instance.revision if self.instance.pk else 0
        if self.instance.pk:
            for name in ("kind", "section", "term"):
                self.fields[name].disabled = True

    def clean(self):
        data = super().clean()
        if data.get("kind") == CalendarEntry.Kind.HOLIDAY:
            data["public"] = True
        return data


def month_data(request, public=False):
    today = school_today()
    try:
        year = int(request.GET.get("year", today.year))
        month = int(request.GET.get("month", today.month))
        if not 1900 <= year <= 2100 or not 1 <= month <= 12:
            raise ValueError
    except ValueError:
        year, month = today.year, today.month
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    entries = CalendarEntry.objects.filter(public=True, cancelled=False) if public else service.visible_entries(request.user)
    entries = list(entries.filter(start_date__lte=last, end_date__gte=first).select_related(
        "section", "term", "offering__subject").order_by("start_date", "start_time"))
    weeks = []
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(year, month):
        weeks.append([{"date": day, "in_month": day.month == month,
            "entries": [e for e in entries if e.start_date <= day <= e.end_date] if day.month == month else []}
            for day in week])
    prev = (year-1, 12) if month == 1 else (year, month-1)
    nxt = (year+1, 1) if month == 12 else (year, month+1)
    return {"month_label": first.strftime("%B %Y"), "weeks": weeks, "entries": entries, "public_view": public,
            "base_template": "public/base.html" if public else "portal/base.html",
            "weekdays": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
            "prev_year": prev[0], "prev_month": prev[1], "next_year": nxt[0], "next_month": nxt[1],
            "can_manage": request.user.is_authenticated and service.manager(request.user)}


def public_calendar(request):
    return render(request, "calendar/index.html", month_data(request, True))


@never_cache
@login_required
def portal_calendar(request):
    context = month_data(request)
    context["unread"] = CalendarNotice.objects.filter(recipient=request.user, read_at__isnull=True,
        revision__entry__in=service.visible_entries(request.user, True)).count()
    return render(request, "calendar/index.html", context)


def affected_days(old, candidate, cancel=False):
    before = service.holiday_dates(old)
    after = set() if cancel else service.holiday_dates(candidate)
    return AttendanceEntry.objects.filter(date__in=before ^ after).select_related("enrollment__student").order_by("date")


def preview_payload(entry, overlaps, affected):
    return [service.serialize(entry), [(e.pk, e.revision) for e in overlaps],
            [(e.pk, e.revision) for e in affected]]


def preview_token(entry, overlaps, affected):
    payload = preview_payload(entry, overlaps, affected)
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return signing.dumps(digest, salt="school-calendar-preview")


def preview_matches(token, entry, overlaps, affected):
    try:
        value = signing.loads(token, salt="school-calendar-preview", max_age=1800)
    except (signing.BadSignature, TypeError):
        return False
    expected = hashlib.sha256(json.dumps(preview_payload(entry, overlaps, affected), sort_keys=True).encode()).hexdigest()
    return value == expected


@never_cache
@login_required
def edit(request, pk=None):
    if not service.manager(request.user):
        raise PermissionDenied
    old = get_object_or_404(CalendarEntry, pk=pk) if pk else None
    if old and old.cancelled:
        raise PermissionDenied
    # ModelForm mutates its instance during validation, so retain a separate copy for previews.
    instance = CalendarEntry.objects.get(pk=pk) if pk else None
    form = EntryForm(request.POST if request.method == "POST" else None, instance=instance)
    overlaps, affected, token = [], [], ""
    if request.method == "POST" and form.is_valid():
        candidate = form.save(commit=False)
        overlaps = service.conflicts(candidate)
        affected = list(affected_days(old, candidate))
        token = preview_token(candidate, overlaps, affected)
        try:
            if (overlaps or affected) and not preview_matches(form.cleaned_data["preview"], candidate, overlaps, affected):
                raise ValidationError("Review the affected records and conflicts below before confirming.")
            service.publish(request.user, candidate, form.cleaned_data["expected"],
                form.cleaned_data["acknowledge"], form.cleaned_data["confirm"])
            messages.success(request, "Calendar entry published.")
            return redirect("portal-calendar")
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, "calendar/edit.html", {"form": form, "entry": old,
        "overlaps": overlaps, "affected": affected, "preview_token": token})


@never_cache
@login_required
def cancel(request, pk):
    if not service.manager(request.user):
        raise PermissionDenied
    entry = get_object_or_404(CalendarEntry, pk=pk, cancelled=False)
    affected = list(affected_days(entry, entry, True))
    token = preview_token(entry, [], affected)
    error = ""
    if request.method == "POST":
        try:
            expected = int(request.POST.get("expected", ""))
            if affected and not preview_matches(request.POST.get("preview", ""), entry, [], affected):
                raise ValidationError("Review the affected attendance before confirming.")
            service.publish(request.user, entry, expected, confirm_attendance=request.POST.get("confirm") == "on", cancel=True)
            messages.success(request, "Calendar entry cancelled.")
            return redirect("portal-calendar")
        except (ValueError, ValidationError) as exc:
            error = str(exc)
    return render(request, "calendar/cancel.html", {"entry": entry, "affected": affected, "error": error, "preview_token": token})


@never_cache
@login_required
def notices(request):
    items = CalendarNotice.objects.filter(recipient=request.user,
        revision__entry__in=service.visible_entries(request.user, True)).select_related(
            "revision__entry").order_by("-created")
    return render(request, "calendar/notices.html", {"notices": items})


@never_cache
@login_required
@require_POST
def read_notice(request, pk):
    item = get_object_or_404(CalendarNotice, pk=pk, recipient=request.user,
        revision__entry__in=service.visible_entries(request.user, True))
    if not item.read_at:
        item.read_at = timezone.now()
        item.save(update_fields=["read_at"])
    return redirect("calendar-notices")


@never_cache
@login_required
def history(request, pk):
    if not service.manager(request.user):
        raise PermissionDenied
    entry = get_object_or_404(CalendarEntry, pk=pk)
    return render(request, "calendar/history.html", {"entry": entry,
        "revisions": entry.revisions.select_related("actor").order_by("-number")})


class PreferenceForm(forms.Form):
    email_opt_in = forms.BooleanField(required=False, label="Email calendar updates")
    whatsapp_opt_in = forms.BooleanField(required=False, label="WhatsApp calendar updates")


@never_cache
@login_required
def preferences(request):
    if request.user.role not in (Role.GUARDIAN, Role.TEACHER, Role.PRINCIPAL, Role.ACADEMIC, Role.ADMIN,
                                 Role.REGISTRAR, Role.FINANCE, Role.OPERATIONS):
        raise PermissionDenied
    contact = AnnouncementContact.objects.filter(user=request.user, verified_by__isnull=False).first()
    if not contact:
        return render(request, "calendar/preferences.html", {"unavailable": True})
    pref, _ = CalendarPreference.objects.get_or_create(user=request.user)
    form = PreferenceForm(request.POST if request.method == "POST" else None, initial={
        "email_opt_in": pref.email_opt_in, "whatsapp_opt_in": pref.whatsapp_opt_in})
    form.fields["email_opt_in"].disabled = not (contact.email_verified and contact.email)
    form.fields["whatsapp_opt_in"].disabled = not (contact.whatsapp_verified and contact.whatsapp)
    if request.method == "POST" and form.is_valid():
        pref.email_opt_in = bool(form.cleaned_data["email_opt_in"] and contact.email_verified and contact.email)
        pref.whatsapp_opt_in = bool(form.cleaned_data["whatsapp_opt_in"] and contact.whatsapp_verified and contact.whatsapp)
        pref.save(update_fields=["email_opt_in", "whatsapp_opt_in"])
        AuditEvent.objects.create(actor=request.user, target=request.user, action="Notification preferences updated")
        messages.success(request, "Notification preferences saved.")
        return redirect("calendar-notices")
    return render(request, "calendar/preferences.html", {"form": form})
