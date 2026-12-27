import hashlib
import json
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from .models import AuditEvent, Enrollment, Offering, ReportRelease, ReportSnapshot, Role, Score


def grade(total):
    if total is None:
        return "Pending"
    for cutoff, label in [(70, "A"), (60, "B"), (50, "C"), (40, "D")]:
        if total >= cutoff:
            return label
    return "F"


def class_data(section, term):
    students = list(Enrollment.objects.filter(section=section, term=term).select_related("student").order_by("pk"))
    offerings = list(Offering.objects.filter(section=section, term=term).select_related("subject").order_by("pk"))
    scores = {(s.enrollment_id, s.offering_id): s for s in Score.objects.filter(
        enrollment__in=students, offering__in=offerings)}
    return students, offerings, scores


def fingerprint(data):
    students, offerings, scores = data
    payload = ([s.pk for s in students], [(o.pk, o.subject.name) for o in offerings],
               [(key, str(s.test), str(s.note), str(s.exam), s.reason, s.editor_id)
                for key, s in sorted(scores.items())])
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()


def calculate(data):
    students, offerings, scores = data
    totals = {}
    for student in students:
        for offering in offerings:
            score = scores.get((student.pk, offering.pk))
            marks = [score.test, score.note, score.exam] if score else [None] * 3
            totals[student.pk, offering.pk] = sum(marks) if all(m is not None for m in marks) else None
    averages = {}
    for student in students:
        values = [totals[student.pk, o.pk] for o in offerings]
        averages[student.pk] = (sum(map(Fraction, values)) / len(values)
                                if values and all(v is not None for v in values) else None)

    def position(value, values):
        if value is None or any(v is None for v in values):
            return None
        return 1 + sum(v > value for v in values)

    result = {}
    for student in students:
        subjects = []
        for offering in offerings:
            score = scores.get((student.pk, offering.pk))
            total = totals[student.pk, offering.pk]
            peers = [totals[s.pk, offering.pk] for s in students]
            subjects.append({
                "subject": offering.subject.name,
                "test": str(score.test) if score and score.test is not None else None,
                "note": str(score.note) if score and score.note is not None else None,
                "exam": str(score.exam) if score and score.exam is not None else None,
                "total": str(total) if total is not None else None,
                "grade": grade(total), "position": position(total, peers),
            })
        average = averages[student.pk]
        display = None
        if average is not None:
            display = str((Decimal(average.numerator) / Decimal(average.denominator)).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP))
        result[student.pk] = {"subjects": subjects, "average": display,
                              "position": position(average, list(averages.values())),
                              "incomplete": average is None}
    return result


@transaction.atomic
def publish(actor, section, term, expected):
    if actor.role != Role.PRINCIPAL or not actor.is_active:
        raise PermissionDenied
    data = class_data(section, term)
    if not data[0] or not data[1] or fingerprint(data) != expected:
        raise ValidationError("The class changed. Review the latest draft before publishing.")
    latest = ReportRelease.objects.filter(section=section, term=term).order_by("-version").first()
    if latest and latest.fingerprint == expected:
        raise ValidationError("This class version has already been published.")
    version = latest.version if latest else 0
    release = ReportRelease.objects.create(section=section, term=term, version=version + 1,
                                          approver=actor, fingerprint=expected)
    ReportSnapshot.objects.bulk_create([
        ReportSnapshot(release=release, student=student.student, content=json.dumps(calculate_result))
        for student, calculate_result in snapshot_pairs(data)
    ])
    AuditEvent.objects.create(actor=actor, target=actor, action=f"Published class {section.pk} term {term.pk} v{release.version}")
    return release


def snapshot_pairs(data):
    results = calculate(data)
    return [(student, results[student.pk]) for student in data[0]]
