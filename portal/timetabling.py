import random
from collections import Counter

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (AuditEvent, Offering, ScheduleSlot, TeacherAvailability, TimetableDraft,
                     TimetablePeriod, TimetablePublication)


def inputs(term):
    offerings = {o.pk: o for o in Offering.objects.filter(term=term).prefetch_related("teachers")}
    periods = {p.pk: p for p in TimetablePeriod.objects.filter(term=term)}
    available = {}
    for teacher, period in TeacherAvailability.objects.filter(period__term=term).values_list("teacher_id", "period_id"):
        available.setdefault(teacher, set()).add(period)
    teachers = {key: {t.pk for t in offering.teachers.all()} for key, offering in offerings.items()}
    return offerings, periods, available, teachers


def validate_slots(term, slots, complete=False):
    offerings, periods, available, teachers = inputs(term)
    occupied, counts = [], Counter()
    for slot in slots:
        try:
            offering = offerings[int(slot["offering"])]
            period = periods[int(slot["period"])]
        except (KeyError, TypeError, ValueError):
            raise ValidationError("A lesson or period no longer belongs to this term.")
        ids = teachers[offering.pk]
        if not ids:
            raise ValidationError(f"{offering} has no assigned teacher.")
        if any(t in available and period.pk not in available[t] for t in ids):
            raise ValidationError(f"A teacher is unavailable for {offering} at this period.")
        room = slot.get("room", "").strip().casefold()
        for other, p, other_room in occupied:
            if p.weekday != period.weekday or p.start >= period.end or period.start >= p.end:
                continue
            if offering.section_id == other.section_id or ids & teachers[other.pk] or (room and room == other_room):
                raise ValidationError(f"Class, teacher or room conflict for {offering}.")
        counts[offering.pk] += 1
        if counts[offering.pk] > offering.weekly_periods:
            raise ValidationError(f"Too many lessons for {offering}.")
        occupied.append((offering, period, room))
    if complete:
        missing = [str(o) for o in offerings.values() if counts[o.pk] != o.weekly_periods]
        if missing:
            raise ValidationError("Unscheduled lessons remain: " + ", ".join(missing[:8]))


def generate(term):
    offerings, periods, available, teachers = inputs(term)
    candidates = {o.pk: [p.pk for p in periods.values() if teachers[o.pk] and all(
        t not in available or p.pk in available[t] for t in teachers[o.pk])] for o in offerings.values()}
    lessons = [o.pk for o in offerings.values() for _ in range(o.weekly_periods)]
    best = []
    for attempt in range(24):
        rng = random.Random(attempt)
        order = list(lessons)
        rng.shuffle(order)
        order.sort(key=lambda key: len(candidates[key]))
        placed = []
        busy = {}
        for key in order:
            options = list(candidates[key])
            rng.shuffle(options)
            resources = {("class", offerings[key].section_id)} | {("teacher", t) for t in teachers[key]}
            for period in options:
                if any((period, resource) in busy for resource in resources):
                    continue
                placed.append({"offering": key, "period": period, "room": ""})
                for resource in resources:
                    busy[period, resource] = True
                break
        if len(placed) > len(best):
            best = placed
        if len(best) == len(lessons):
            break
    return best, len(lessons) - len(best)


@transaction.atomic
def publish_draft(actor, draft, revision):
    locked = TimetableDraft.objects.select_for_update().get(pk=draft.pk)
    if locked.revision != revision:
        raise ValidationError("The draft changed. Reload before publishing.")
    validate_slots(locked.term, locked.slots, complete=True)
    periods = {p.pk: p for p in TimetablePeriod.objects.filter(term=locked.term)}
    ScheduleSlot.objects.filter(offering__term=locked.term).delete()
    ScheduleSlot.objects.bulk_create([ScheduleSlot(offering_id=s["offering"], weekday=periods[s["period"]].weekday,
        start=periods[s["period"]].start, end=periods[s["period"]].end, room=s.get("room", "")) for s in locked.slots])
    TimetablePublication.objects.create(term=locked.term, slots=locked.slots, publisher=actor)
    locked.published = timezone.now()
    locked.revision += 1
    locked.save(update_fields=["published", "revision", "updated"])
    AuditEvent.objects.create(actor=actor, target=actor, action=f"Timetable published term {locked.term_id}")
