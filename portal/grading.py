import hashlib
import json
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import AuditEvent, Enrollment, Score, ScoreChange

HALF_MARKS = frozenset(Decimal(i) / 2 for i in range(121))


def score_revision(score, enrollment_id, offering_id):
    values = [enrollment_id, offering_id]
    if score:
        values += [score.pk, str(score.test), str(score.note), str(score.exam), score.reason,
                   score.editor_id, str(score.updated)]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


@transaction.atomic
def save_mark(actor, enrollment, offering, values, from_homework=False):
    limits = {"test": 30, "note": 10, "exam": 60}
    for key, maximum in limits.items():
        value = values.get(key)
        if value is not None and (value not in HALF_MARKS or not 0 <= value <= maximum):
            raise ValidationError(f"Invalid {key} mark. Use whole or half marks up to {maximum}.")
    if enrollment.section_id != offering.section_id or enrollment.term_id != offering.term_id:
        raise ValidationError("The student is not enrolled in this offering.")
    # Serialize writes even when the score row does not exist yet.
    Enrollment.objects.select_for_update().get(pk=enrollment.pk)
    old = Score.objects.filter(enrollment=enrollment, offering=offering).first()
    from .models import Homework
    if (not from_homework and Homework.objects.filter(offering=offering).exists()
            and values.get("note") != (old.note if old else None)):
        raise ValidationError("Confirm the homework Note score in Homework before changing this component.")
    before = {key: str(getattr(old, key)) if old and getattr(old, key) is not None else None
              for key in ("test", "note", "exam")}
    score, _ = Score.objects.update_or_create(enrollment=enrollment, offering=offering, defaults={
        **{key: values.get(key) for key in ("test", "note", "exam")},
        "reason": values.get("reason", ""), "editor": actor})
    after = {key: str(getattr(score, key)) if getattr(score, key) is not None else None
             for key in ("test", "note", "exam")}
    ScoreChange.objects.create(score=score, actor=actor, before=json.dumps(before), after=json.dumps(after), reason=score.reason)
    AuditEvent.objects.create(actor=actor, target=enrollment.student, action=f"Score saved offering {offering.pk}")
    return score


