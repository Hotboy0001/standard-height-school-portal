from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone

from .models import (AuditEvent, ClassTeacher, Offering, ReportSnapshot, Role, SchoolHoliday, SubjectRemark,
                     SubjectRemarkVersion, WeeklyRemark, WeeklyRemarkVersion)
from .operations import school_today


def assigned(actor, enrollment, offering=None):
    if not actor.is_active or actor.role != Role.TEACHER:
        return False
    if offering:
        return (offering.section_id == enrollment.section_id and offering.term_id == enrollment.term_id
                and offering.teachers.filter(pk=actor.pk).exists())
    return ClassTeacher.objects.filter(teacher=actor, section_id=enrollment.section_id, term_id=enrollment.term_id).exists()


def week_end(term, monday):
    if not term.start_date or not term.end_date:
        raise ValidationError("Set the term start and end dates in School setup first.")
    if monday.weekday() != 0:
        raise ValidationError("Choose a Monday for the school week.")
    start, end = max(monday, term.start_date), min(monday + timedelta(days=4), term.end_date)
    if start > end:
        raise ValidationError("This week is outside the term.")
    holidays = set(SchoolHoliday.objects.filter(date__range=(start, end)).values_list("date", flat=True))
    days = [start + timedelta(days=i) for i in range((end-start).days+1)]
    days = [day for day in days if day.weekday() < 5 and day not in holidays]
    if not days:
        raise ValidationError("This week has no school days.")
    return max(days)


@transaction.atomic
def save_weekly(actor, enrollment, offering, monday, text, expected, publish=False, reason=""):
    if not assigned(actor, enrollment, offering):
        raise PermissionDenied
    end = week_end(enrollment.term, monday)
    today = school_today()
    if monday > today or (enrollment.term.start_date and today < enrollment.term.start_date):
        raise ValidationError("Future weeks cannot be recorded yet.")
    text, reason = text.strip(), reason.strip()
    if not text or len(text) > 1500 or len(reason) > 300:
        raise ValidationError("Enter a remark of up to 1500 characters and a reason of up to 300.")
    remark, _ = WeeklyRemark.objects.select_for_update().get_or_create(enrollment=enrollment, teacher=actor,
        offering=offering, week_start=monday)
    if remark.revision != expected:
        raise ValidationError("This remark changed. Reload before saving.")
    if publish:
        if today < end:
            raise ValidationError("Publish at the end of the school week. You can save a draft now.")
        previous = remark.versions.order_by("-number").first()
        if (previous or today > end) and not reason:
            raise ValidationError("Give a reason for a correction or late publication.")
        if previous and previous.text == text:
            raise ValidationError("The published text has not changed.")
        WeeklyRemarkVersion.objects.create(remark=remark, number=(previous.number if previous else 0)+1,
                                           text=text, reason=reason)
        AuditEvent.objects.create(actor=actor, target=enrollment.student, action="Weekly remark published")
    remark.draft = text
    remark.revision += 1
    remark.save(update_fields=["draft", "revision", "updated"])
    return remark


@transaction.atomic
def save_subject(actor, enrollment, offering, text, expected, reason=""):
    if not offering or not assigned(actor, enrollment, offering):
        raise PermissionDenied
    text, reason = text.strip(), reason.strip()
    if not text or len(text) > 1500 or len(reason) > 300:
        raise ValidationError("Enter a remark of up to 1500 characters and a reason of up to 300.")
    remark, _ = SubjectRemark.objects.select_for_update().get_or_create(enrollment=enrollment, offering=offering, teacher=actor)
    latest = remark.versions.order_by("-number").first()
    if (latest.number if latest else 0) != expected:
        raise ValidationError("This remark changed. Reload before saving.")
    if ReportSnapshot.objects.filter(student=enrollment.student, release__section=enrollment.section,
                                     release__term=enrollment.term).exists() and not reason:
        raise ValidationError("Give a reason for changing a published report remark.")
    if latest and latest.text == text:
        raise ValidationError("The remark has not changed.")
    SubjectRemarkVersion.objects.create(remark=remark, number=expected+1, text=text, reason=reason)
    AuditEvent.objects.create(actor=actor, target=enrollment.student, action="Final subject remark saved")


def subject_requirements(data):
    """Return every assigned subject teacher's latest remark, including missing entries."""
    enrollments, offerings, _ = data
    result = {e.pk: [] for e in enrollments}
    teachers = {o.pk: sorted(o.teachers.all(), key=lambda teacher: teacher.pk) for o in Offering.objects.filter(
        pk__in=[o.pk for o in offerings]).prefetch_related("teachers")}
    existing = SubjectRemark.objects.filter(enrollment__in=enrollments, offering__in=offerings).prefetch_related(
        Prefetch("versions", queryset=SubjectRemarkVersion.objects.order_by("-number"), to_attr="ordered_versions"))
    versions = {(r.enrollment_id, r.offering_id, r.teacher_id): r.ordered_versions[0]
                for r in existing if r.ordered_versions}
    for enrollment in enrollments:
        for offering in offerings:
            for teacher in teachers.get(offering.pk) or [None]:
                version = versions.get((enrollment.pk, offering.pk, teacher.pk)) if teacher else None
                result[enrollment.pk].append({"offering": offering.pk, "subject": offering.subject.name,
                    "teacher": teacher.pk if teacher else None,
                    "name": (teacher.get_full_name() or teacher.username) if teacher else "Teacher not assigned",
                    "text": version.text if version else "", "version": version.number if version else 0,
                    "created": timezone.localtime(version.created).isoformat() if version else ""})
    return result


def subject_digest(data):
    return subject_requirements(data)
