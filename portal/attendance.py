import json
from datetime import time

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from .models import AttendanceChange, AttendanceEntry, AuditEvent, ClassTeacher, Role, SchoolHoliday
from .operations import school_today


def academic_admin(user):
    return user.is_active and (user.is_superuser or user.role == Role.ACADEMIC)


def can_edit(user, enrollment):
    return academic_admin(user) or (
        user.is_active and user.role == Role.TEACHER and ClassTeacher.objects.filter(
            teacher=user, section=enrollment.section, term=enrollment.term).exists())


def validate_day(day):
    if day > school_today() or day.weekday() >= 5 or SchoolHoliday.objects.filter(date=day).exists():
        raise ValidationError("Choose a school day up to today.")


def snapshot(entry):
    return json.dumps({"status": entry.status, "arrival": str(entry.arrival) if entry.arrival else None,
                       "excuse_reason": entry.excuse_reason, "review_note": entry.review_note,
                       "reviewer": entry.reviewer_id}, sort_keys=True)


def record_change(entry, actor, before, reason):
    AttendanceChange.objects.create(entry=entry, actor=actor, before=before, after=snapshot(entry), reason=reason)
    AuditEvent.objects.create(actor=actor, target=entry.enrollment.student, action=f"Attendance {entry.date}")


@transaction.atomic
def save_attendance(actor, enrollment, day, status, arrival, excuse_reason, reason, revision):
    if not can_edit(actor, enrollment):
        raise PermissionDenied
    validate_day(day)
    if not enrollment.term.start_date or day < enrollment.term.start_date or (
            enrollment.term.end_date and day > enrollment.term.end_date):
        raise ValidationError("Choose a day within this enrollment's term.")
    if status not in [AttendanceEntry.Status.PRESENT, AttendanceEntry.Status.ABSENT,
                      AttendanceEntry.Status.LATE, AttendanceEntry.Status.PENDING]:
        raise ValidationError("Use the academic review workflow to approve an excuse.")
    if status == AttendanceEntry.Status.LATE and (arrival is None or arrival < time(8)):
        raise ValidationError("Late arrivals require a time from 8:00 a.m.")
    if status == AttendanceEntry.Status.PRESENT and arrival and arrival >= time(8):
        raise ValidationError("An arrival from 8:00 a.m. must be marked Late.")
    if status == AttendanceEntry.Status.PENDING and not excuse_reason.strip():
        raise ValidationError("An excuse request needs a reason.")
    entry = AttendanceEntry.objects.filter(enrollment=enrollment, date=day).first()
    if (entry.revision if entry else 0) != revision:
        raise ValidationError("This entry changed. Reload before saving.")
    if entry and not reason.strip():
        raise ValidationError("A correction needs a reason.")
    before = snapshot(entry) if entry else ""
    if entry is None:
        entry = AttendanceEntry(enrollment=enrollment, date=day)
    else:
        entry.revision += 1
    entry.status = status
    entry.arrival = arrival if status in [AttendanceEntry.Status.PRESENT, AttendanceEntry.Status.LATE] else None
    entry.excuse_reason = excuse_reason if status == AttendanceEntry.Status.PENDING else ""
    entry.reviewer = entry.reviewed = None
    entry.review_note = ""
    entry.save()
    record_change(entry, actor, before, reason or "Initial attendance")
    return entry


@transaction.atomic
def review_excuse(actor, entry_id, revision, approve, note):
    if not academic_admin(actor):
        raise PermissionDenied
    entry = AttendanceEntry.objects.get(pk=entry_id)
    if entry.status != AttendanceEntry.Status.PENDING or entry.revision != revision:
        raise ValidationError("This request changed. Reload before reviewing.")
    if not approve and not note.strip():
        raise ValidationError("A rejection reason is required.")
    before = snapshot(entry)
    entry.status = AttendanceEntry.Status.EXCUSED if approve else AttendanceEntry.Status.PENDING
    entry.reviewer = actor
    entry.reviewed = timezone.now()
    entry.review_note = note
    entry.revision += 1
    entry.save()
    record_change(entry, actor, before, note or "Excuse approved")
    return entry


def in_term_entries(queryset):
    """Exclude legacy records outside the enrollment's configured term."""
    return queryset.filter(enrollment__term__start_date__isnull=False,
        date__gte=F("enrollment__term__start_date")).filter(
        Q(enrollment__term__end_date__isnull=True) |
        Q(date__lte=F("enrollment__term__end_date")))
