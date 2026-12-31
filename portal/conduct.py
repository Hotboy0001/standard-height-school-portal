import hashlib
import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (AuditEvent, ClassTeacher, ConductReissue, ConductRevision, ReportRelease, ReportSnapshot,
                     TermConduct)
from .presentation import teacher_for

TRAITS = (
    ("punctuality", "Punctuality"), ("discipline", "Discipline"), ("respect", "Respect"),
    ("participation", "Participation"), ("teamwork", "Teamwork"), ("responsibility", "Responsibility"),
)
SCALE = {1: "Needs Improvement", 2: "Fair", 3: "Good", 4: "Very Good", 5: "Excellent"}


def validate(ratings, comment, complete=False):
    if not isinstance(ratings, dict) or any(k not in dict(TRAITS) or type(v) is not int or v not in SCALE
                                           for k, v in ratings.items()):
        raise ValidationError("Use a rating from 1 to 5 for each conduct trait.")
    if len(comment) > 1500:
        raise ValidationError("The conduct comment is too long.")
    if complete and (len(ratings) != len(TRAITS) or not comment.strip()):
        raise ValidationError("Complete every conduct rating and the conduct comment.")


def is_complete(state):
    if not state:
        return False
    try:
        validate(state["ratings"], state["comment"], complete=True)
    except ValidationError:
        return False
    return True


def state_for(record):
    return {"ratings": record.ratings, "comment": record.comment,
            "teacher": record.teacher.get_full_name() or record.teacher.username,
            "teacher_id": record.teacher_id, "revision": record.revision,
            "updated": timezone.localtime(record.updated).isoformat(),
            "traits": [{"key": k, "label": label, "value": record.ratings.get(k),
                        "description": SCALE.get(record.ratings.get(k), "Pending")} for k, label in TRAITS]}


def states_for(enrollments):
    records = list(TermConduct.objects.filter(enrollment__in=enrollments).select_related("teacher", "enrollment"))
    assignments = set(ClassTeacher.objects.values_list("section_id", "term_id", "teacher_id"))
    return {r.enrollment_id: state_for(r) for r in records if r.teacher.is_active and
            (r.enrollment.section_id, r.enrollment.term_id, r.teacher_id) in assignments}


def latest_for(enrollment):
    return ReportSnapshot.objects.filter(student_id=enrollment.student_id,
        release__section_id=enrollment.section_id, release__term_id=enrollment.term_id
    ).select_related("release", "release__approver").order_by("-release__version").first()


def check_teacher(actor, enrollment):
    if not teacher_for(actor, enrollment.section, enrollment.term):
        raise PermissionDenied


def write_revision(actor, enrollment, ratings, comment, expected, reason):
    record = TermConduct.objects.select_for_update().filter(enrollment=enrollment).first()
    if (record.revision if record else 0) != expected:
        raise ValidationError("Conduct changed. Reload before saving.")
    if record is None:
        record = TermConduct(enrollment=enrollment, teacher=actor)
    record.teacher, record.ratings, record.comment = actor, ratings, comment.strip()
    record.revision = expected + 1
    record.updated = timezone.now()
    record.save()
    revision = ConductRevision.objects.create(conduct=record, number=record.revision, teacher=actor,
        ratings=ratings, comment=record.comment, reason=reason)
    return record, revision


@transaction.atomic
def save_draft(actor, enrollment, ratings, comment, expected):
    check_teacher(actor, enrollment)
    validate(ratings, comment)
    latest = latest_for(enrollment)
    if latest and latest.result.get("conduct"):
        raise ValidationError("Use the conduct correction workflow for published reports.")
    record, _ = write_revision(actor, enrollment, ratings, comment, expected, "")
    AuditEvent.objects.create(actor=actor, target=enrollment.student, action="Conduct draft saved")
    return record


@transaction.atomic
def reissue_conduct(actor, enrollment, ratings, comment, expected, snapshot_id, reason):
    check_teacher(actor, enrollment)
    validate(ratings, comment, complete=True)
    reason = reason.strip()
    if not reason or len(reason) > 300:
        raise ValidationError("Give a correction reason of at most 300 characters.")
    previous = latest_for(enrollment)
    if not previous or previous.pk != snapshot_id or not previous.result.get("conduct"):
        raise ValidationError("The published report changed. Reload before correcting.")
    content = previous.result
    if content["conduct"]["ratings"] == ratings and content["conduct"]["comment"] == comment.strip():
        raise ValidationError("Change the conduct section before republishing.")
    record, revision = write_revision(actor, enrollment, ratings, comment, expected, reason)
    content["conduct"] = state_for(record)
    encoded = json.dumps(content)
    version = (ReportRelease.objects.filter(section_id=enrollment.section_id, term_id=enrollment.term_id)
               .order_by("-version").values_list("version", flat=True).first() or 0) + 1
    release = ReportRelease.objects.create(section_id=enrollment.section_id, term_id=enrollment.term_id,
        version=version, approver_id=previous.release.approver_id,
        fingerprint=hashlib.sha256(encoded.encode()).hexdigest())
    snapshot = ReportSnapshot.objects.create(release=release, student=enrollment.student, content=encoded)
    ConductReissue.objects.create(snapshot=snapshot, previous=previous, revision=revision, actor=actor, reason=reason)
    AuditEvent.objects.create(actor=actor, target=enrollment.student, action=f"Conduct-only report reissue {release.pk}")
    return release
