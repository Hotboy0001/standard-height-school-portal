from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q

from .models import (Account, AnnouncementContact, AuditEvent, CalendarDelivery, CalendarEntry,
                     CalendarNotice, CalendarPreference, CalendarRevision, ClassTeacher, Enrollment, Offering, Role, SchoolHoliday)


def manager(user):
    return user.is_active and user.role in (Role.PRINCIPAL, Role.ACADEMIC)


def audiences(user):
    if not user.is_active:
        return Q(pk__in=[])
    if manager(user):
        return Q()
    # Match section and term together, including historical enrollments.
    if user.role == Role.STUDENT:
        pairs = Enrollment.objects.filter(student=user).values_list("section_id", "term_id")
    elif user.role == Role.GUARDIAN:
        pairs = Enrollment.objects.filter(student__is_active=True,
            student__student_guardian_links__guardian=user,
            student__student_guardian_links__revoked_at__isnull=True).values_list("section_id", "term_id")
    elif user.role == Role.TEACHER:
        pairs = list(ClassTeacher.objects.filter(teacher=user).values_list("section_id", "term_id"))
        pairs += list(Offering.objects.filter(teachers=user).values_list("section_id", "term_id"))
    else:
        pairs = []
    scope = Q(pk__in=[])
    for section, term in set(pairs):
        scope |= Q(section_id=section, term_id=term)
    return Q(section__isnull=True) | scope


def visible_entries(user, include_cancelled=False):
    qs = CalendarEntry.objects.filter(audiences(user))
    return qs if include_cancelled else qs.filter(cancelled=False)


def dates(start, end):
    return {start + timedelta(days=n) for n in range((end-start).days + 1)}


def holiday_dates(entry):
    return dates(entry.start_date, entry.end_date) if entry and entry.kind == "holiday" and not entry.cancelled else set()


def validate_entry(entry):
    if entry.end_date < entry.start_date or (entry.end_date-entry.start_date).days > 365:
        raise ValidationError("Choose a date range of at most 366 days.")
    if bool(entry.start_time) != bool(entry.end_time) or (entry.start_time and entry.end_time <= entry.start_time):
        raise ValidationError("Provide both times, with the end after the start.")
    if bool(entry.section_id) != bool(entry.term_id):
        raise ValidationError("Choose both a class and a term, or neither.")
    if entry.public and (entry.section_id or entry.kind == "exam"):
        raise ValidationError("Only schoolwide events and holidays can be public.")
    if entry.kind == "holiday":
        if entry.section_id or entry.offering_id or entry.supervisor_id or entry.start_time or not entry.public:
            raise ValidationError("Holidays are public, schoolwide, and cover full dates.")
    elif entry.kind == "exam":
        if not entry.offering_id or not entry.section_id or not entry.start_time or not entry.venue.strip():
            raise ValidationError("An exam needs a class, subject, times and venue.")
        if entry.start_date != entry.end_date or not Offering.objects.filter(
                pk=entry.offering_id, section_id=entry.section_id, term_id=entry.term_id).exists():
            raise ValidationError("Choose a subject for this class and term and a single exam date.")
    elif entry.offering_id or entry.supervisor_id:
        raise ValidationError("Subject and supervisor are for exams.")
    if entry.supervisor_id and not Account.objects.filter(pk=entry.supervisor_id, role=Role.TEACHER, is_active=True).exists():
        raise ValidationError("Choose an active teacher as supervisor.")


def conflicts(entry):
    if entry.kind != "exam" or not entry.start_time:
        return []
    others = CalendarEntry.objects.filter(kind="exam", cancelled=False, start_date=entry.start_date,
        start_time__lt=entry.end_time, end_time__gt=entry.start_time).exclude(pk=entry.pk)
    return [other for other in others if other.section_id == entry.section_id or
            (entry.venue.strip() and other.venue.strip().casefold() == entry.venue.strip().casefold()) or
            (entry.supervisor_id and other.supervisor_id == entry.supervisor_id)]


def serialize(entry):
    return {"kind": entry.kind, "title": entry.title, "section": entry.section_id, "term": entry.term_id,
            "offering": entry.offering_id, "supervisor": entry.supervisor_id, "public": entry.public,
            "start_date": str(entry.start_date), "end_date": str(entry.end_date),
            "start_time": str(entry.start_time) if entry.start_time else None,
            "end_time": str(entry.end_time) if entry.end_time else None, "venue": entry.venue,
            "description": entry.description, "cancelled": entry.cancelled}


def notify(revision):
    from .announcements import recipients
    entry = revision.entry
    # Reuse the school's verified class audience rules.
    if entry.section_id:
        class Target:
            section_id = entry.section_id
            term_id = entry.term_id
        users = recipients(Target())
    else:
        verified_guardians = Account.objects.filter(role=Role.GUARDIAN,
            guardian_links__revoked_at__isnull=True, guardian_links__student__is_active=True).values("pk")
        users = Account.objects.filter(is_active=True).filter(~Q(role=Role.GUARDIAN) | Q(pk__in=verified_guardians))
    users = list(users.exclude(role="").distinct())
    CalendarNotice.objects.bulk_create([CalendarNotice(revision=revision, recipient=u) for u in users])
    contacts = AnnouncementContact.objects.filter(user__in=users, user__is_active=True,
        user__role__in=[Role.GUARDIAN, Role.TEACHER, Role.PRINCIPAL, Role.ACADEMIC, Role.ADMIN,
                        Role.REGISTRAR, Role.FINANCE, Role.OPERATIONS]).exclude(verified_by__isnull=True)
    deliveries = []
    preferences = {p.user_id: p for p in CalendarPreference.objects.filter(user__in=users)}
    for contact in contacts:
        pref = preferences.get(contact.user_id)
        if not pref:
            continue
        for channel, enabled in [("email", contact.email_verified and pref.email_opt_in and contact.email),
                                 ("whatsapp", contact.whatsapp_verified and pref.whatsapp_opt_in and contact.whatsapp)]:
            if enabled:
                deliveries.append(CalendarDelivery(revision=revision, recipient=contact.user, channel=channel))
    CalendarDelivery.objects.bulk_create(deliveries)


@transaction.atomic
def publish(actor, entry, expected, acknowledge_conflict=False, confirm_attendance=False, cancel=False):
    if not manager(actor):
        raise PermissionDenied
    old = CalendarEntry.objects.select_for_update().filter(pk=entry.pk).first() if entry.pk else None
    if (old.revision if old else 0) != expected:
        raise ValidationError("This entry changed. Reload before publishing.")
    if old and (old.kind, old.section_id, old.term_id) != (entry.kind, entry.section_id, entry.term_id):
        raise ValidationError("Create a new entry to change its type or audience.")
    if old and old.cancelled:
        raise ValidationError("Cancelled entries cannot be edited.")
    if cancel and not old:
        raise ValidationError("Save the entry before cancelling.")
    entry.cancelled = cancel
    if not cancel:
        validate_entry(entry)
    overlaps = [] if cancel else conflicts(entry)
    if overlaps and not acknowledge_conflict:
        raise ValidationError("Acknowledge the scheduling conflicts before publishing.")
    before = holiday_dates(old)
    after = holiday_dates(entry)
    from .models import AttendanceEntry
    affected = AttendanceEntry.objects.filter(date__in=before ^ after)
    if affected.exists() and not confirm_attendance:
        raise ValidationError("Confirm the holiday change affecting recorded attendance.")
    existing = SchoolHoliday.objects.filter(date__in=after)
    if entry.pk:
        existing = existing.exclude(calendar_entry_id=entry.pk)
    if after and existing.exists():
        raise ValidationError("A holiday already covers one or more of these dates.")
    entry.revision = expected + 1
    entry.save()
    if before - after:
        SchoolHoliday.objects.filter(calendar_entry=entry, date__in=before-after).delete()
    for day in sorted(after):
        SchoolHoliday.objects.update_or_create(date=day, defaults={"name": entry.title[:120], "calendar_entry": entry})
    affected_ids = list(affected.values_list("pk", "revision"))
    data = {**serialize(entry), "conflicts": [{"id": e.pk, "revision": e.revision} for e in overlaps],
            "affected_attendance": [{"id": pk, "revision": rev} for pk, rev in affected_ids]}
    revision = CalendarRevision.objects.create(entry=entry, number=entry.revision, actor=actor,
        action="cancelled" if cancel else "updated" if old else "published", data=data,
        acknowledgement=bool(overlaps and acknowledge_conflict or affected_ids and confirm_attendance))
    AuditEvent.objects.create(actor=actor, target=actor, action=f"Calendar {entry.pk} revision {entry.revision}")
    notify(revision)
    return entry
