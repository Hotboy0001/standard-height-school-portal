import base64
import hashlib
import io
import json
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from PIL import Image, UnidentifiedImageError

from .models import (AttendanceEntry, AuditEvent, ClassTeacher, ReportBranding, ReportRelease, ReportSignature,
                     ReportSignoff, ReportSnapshot, Role, SchoolHoliday)
from .operations import school_today
from .reports import calculate, class_data, fingerprint
from .remarks import subject_requirements


def image_bytes(upload, size):
    if upload.size > 2 * 1024 * 1024:
        raise ValidationError("Use an image under 2 MB.")
    try:
        with Image.open(upload) as image:
            if image.format not in ("PNG", "JPEG") or image.width * image.height > 12_000_000:
                raise ValidationError("Use a PNG or JPEG under 12 megapixels.")
            image.load()
            image.thumbnail(size)
            output = io.BytesIO()
            image.convert("RGBA").save(output, format="PNG", optimize=True)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValidationError("The image could not be read.")


def logo_bytes():
    branding = ReportBranding.objects.order_by("-pk").first()
    if branding:
        return bytes(branding.logo)
    return default_logo()


@lru_cache(maxsize=1)
def default_logo():
    with Image.open(Path(settings.BASE_DIR) / "assets" / "standard-height-logo.jpg") as image:
        image.thumbnail((480, 480))
        output = io.BytesIO()
        image.convert("RGB").save(output, format="PNG", optimize=True)
        return output.getvalue()


def signature_for(user):
    signature = ReportSignature.objects.filter(owner=user).first()
    if not signature:
        raise ValidationError("Upload a verified signature before signing.")
    return bytes(signature.image)


def encoded(data):
    return base64.b64encode(data).decode("ascii")


def teacher_for(user, section, term):
    return user.is_active and user.role == Role.TEACHER and ClassTeacher.objects.filter(
        teacher=user, section=section, term=term).exists()


def attendance_summary(enrollment, through):
    start = enrollment.term.start_date
    if not start or start > through:
        raise ValidationError("Set the term start date before publishing.")
    holidays = set(SchoolHoliday.objects.filter(date__range=(start, through)).values_list("date", flat=True))
    days = {start + timedelta(days=i) for i in range((through - start).days + 1)
            if (start + timedelta(days=i)).weekday() < 5} - holidays
    entries = AttendanceEntry.objects.filter(enrollment=enrollment, date__in=days).values_list("date", "status")
    counts = {key: 0 for key, _ in AttendanceEntry.Status.choices}
    recorded = set()
    for day, status in entries:
        recorded.add(day)
        counts[status] += 1
    return {"school_days": len(days), **counts, "not_recorded": len(days - recorded), "through": str(through)}


@transaction.atomic
def sign_teacher(actor, enrollment, comment, expected, reason=""):
    if not teacher_for(actor, enrollment.section, enrollment.term):
        raise PermissionDenied
    data = class_data(enrollment.section, enrollment.term)
    if fingerprint(data) != expected:
        raise ValidationError("Marks changed. Review them before signing.")
    if not comment.strip():
        raise ValidationError("A teacher comment is required.")
    if ReportSnapshot.objects.filter(student=enrollment.student, release__section=enrollment.section,
                                     release__term=enrollment.term).exists() and not reason.strip():
        raise ValidationError("Give a reason for signing a correction.")
    image = signature_for(actor)
    signoff, _ = ReportSignoff.objects.update_or_create(enrollment=enrollment, defaults={
        "teacher": actor, "comment": comment, "correction_reason": reason, "signed_at": timezone.now(),
        "fingerprint": expected, "teacher_name": actor.get_full_name() or actor.username,
        "teacher_image": image, "principal_remark": "", "published_at": None})
    AuditEvent.objects.create(actor=actor, target=enrollment.student, action="Class teacher signed report")
    return signoff


def review_digest(data, signoffs, actor):
    from .conduct import states_for
    from .homework import note_states
    # Include the material shown at review, so a changed draft cannot be approved with an old token.
    attendance = []
    for enrollment in data[0]:
        attendance.append((enrollment.pk, attendance_summary(enrollment, school_today())))
    homework = sorted(note_states(data[0], data[1]).items())
    payload = [fingerprint(data), attendance, subject_requirements(data), states_for(data[0]), homework, str(school_today()), encoded(logo_bytes()),
        encoded(signature_for(actor)), [(s.enrollment_id, s.teacher_id, s.comment, s.fingerprint,
        str(s.signed_at), s.principal_remark, str(s.published_at)) for s in sorted(signoffs, key=lambda s: s.enrollment_id)]]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def valid_signoff(signoff, enrollment, expected):
    return bool(signoff and not signoff.published_at and signoff.fingerprint == expected and
                teacher_for(signoff.teacher, enrollment.section, enrollment.term))


@transaction.atomic
def publish_signed(actor, section, term, expected, selected=None):
    from .conduct import is_complete, states_for
    from .homework import note_ready, note_states
    if not actor.is_active or actor.role != Role.PRINCIPAL:
        raise PermissionDenied
    data = class_data(section, term)
    signoffs = list(ReportSignoff.objects.filter(enrollment__in=data[0]).select_related("teacher"))
    if not data[0] or not data[1] or review_digest(data, signoffs, actor) != expected:
        raise ValidationError("The review changed. Reload before publishing.")
    by_id = {s.enrollment_id: s for s in signoffs}
    subject_rows = subject_requirements(data)
    conduct = states_for(data[0])
    homework = note_states(data[0], data[1])
    score_hash = fingerprint(data)
    if selected is None:
        wanted = {e.pk for e in data[0] if not (by_id.get(e.pk) and
            by_id[e.pk].published_at and by_id[e.pk].fingerprint == score_hash)}
    else:
        wanted = set(selected)
    if not wanted or not wanted.issubset({e.pk for e in data[0]}):
        raise ValidationError("Select valid reports.")
    for enrollment in data[0]:
        if enrollment.pk in wanted:
            for offering in data[1]:
                state = homework.get((enrollment.pk, offering.pk))
                if state and not note_ready(state, data[2].get((enrollment.pk, offering.pk))):
                    raise ValidationError("Resolve and confirm every homework Note score before publishing.")
            if not is_complete(conduct.get(enrollment.pk)):
                raise ValidationError("Complete all conduct ratings and the conduct comment before publishing.")
            signoff = by_id.get(enrollment.pk)
            if not valid_signoff(signoff, enrollment, score_hash) or not signoff.principal_remark.strip():
                raise ValidationError("Each selected report needs a current teacher sign-off and Principal remark.")
            if any(not row["text"] for row in subject_rows[enrollment.pk]):
                raise ValidationError("Complete every assigned subject teacher’s final remark before publishing.")
    version = (ReportRelease.objects.filter(section=section, term=term).order_by("-version")
               .values_list("version", flat=True).first() or 0) + 1
    release = ReportRelease.objects.create(section=section, term=term, version=version, approver=actor, fingerprint=expected)
    results = calculate(data)
    logo, principal_image = encoded(logo_bytes()), encoded(signature_for(actor))
    now = timezone.now()
    snapshots = []
    for enrollment in data[0]:
        if enrollment.pk not in wanted:
            continue
        signoff = by_id[enrollment.pk]
        result = results[enrollment.pk]
        result["subject_remarks"] = subject_rows[enrollment.pk]
        result["conduct"] = conduct[enrollment.pk]
        result["presentation"] = {
            "format": 2, "student": enrollment.student.get_full_name() or enrollment.student.username,
            "registration": enrollment.student.username, "section": str(section), "term": str(term),
            "logo": logo, "teacher": signoff.teacher_name, "teacher_image": encoded(bytes(signoff.teacher_image)),
            "teacher_signed": timezone.localtime(signoff.signed_at).isoformat(), "teacher_comment": signoff.comment,
            "principal": actor.get_full_name() or actor.username, "principal_image": principal_image,
            "principal_signed": timezone.localtime(now).isoformat(), "principal_remark": signoff.principal_remark,
            "attendance": attendance_summary(enrollment, school_today()),
        }
        snapshots.append(ReportSnapshot(release=release, student=enrollment.student, content=json.dumps(result)))
    ReportSnapshot.objects.bulk_create(snapshots)
    ReportSignoff.objects.filter(enrollment_id__in=wanted).update(published_at=now)
    AuditEvent.objects.create(actor=actor, target=actor, action=f"Published signed reports {section.pk} term {term.pk} v{version}")
    return release


def latest_snapshot(release, student):
    snapshot = ReportSnapshot.objects.select_related("release").filter(release=release, student=student).first()
    if not snapshot:
        return None
    newer = ReportSnapshot.objects.filter(student=student, release__section=release.section,
        release__term=release.term, release__version__gt=release.version).exists()
    return None if newer else snapshot
