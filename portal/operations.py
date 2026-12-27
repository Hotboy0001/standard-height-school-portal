from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from zoneinfo import ZoneInfo

from .models import AuditEvent, FeeEntry, FeeExtension, ReportHold


def school_today():
    return timezone.localdate(timezone=ZoneInfo("Africa/Lagos"))


def deadline_for(student, term):
    extension = FeeExtension.objects.filter(student=student, term=term).order_by("-created", "-pk").first()
    return extension.deadline if extension else term.fee_deadline


def balance_for(student, term):
    entries = FeeEntry.objects.filter(student=student, term=term)
    charges = entries.filter(kind=FeeEntry.Kind.CHARGE).aggregate(n=Sum("amount"))["n"] or 0
    payments = entries.filter(kind=FeeEntry.Kind.PAYMENT).aggregate(n=Sum("amount"))["n"] or 0
    adjustments = entries.filter(kind=FeeEntry.Kind.ADJUSTMENT).aggregate(n=Sum("amount"))["n"] or 0
    return charges - payments + adjustments


@transaction.atomic
def apply_hold(actor, student, term, reason):
    from .models import Role
    if not actor.is_active or not (actor.is_superuser or actor.role == Role.FINANCE):
        raise ValidationError("Finance permission required.")
    deadline = deadline_for(student, term)
    if not deadline or school_today() <= deadline or balance_for(student, term) <= 0:
        raise ValidationError("A positive balance past the applicable deadline is required.")
    if ReportHold.objects.filter(student=student, term=term, released__isnull=True).exists():
        raise ValidationError("This term already has an active hold.")
    hold = ReportHold.objects.create(student=student, term=term, actor=actor, reason=reason)
    AuditEvent.objects.create(actor=actor, target=student, action=f"Applied term {term.pk} hold")
    return hold


@transaction.atomic
def release_hold(actor, hold):
    from .models import Role
    if not actor.is_active or not (actor.is_superuser or actor.role == Role.FINANCE):
        raise ValidationError("Finance permission required.")
    now = timezone.now()
    updated = ReportHold.objects.filter(pk=hold.pk, released__isnull=True).update(released=now, released_by=actor)
    if not updated:
        raise ValidationError("This hold has already been released.")
    AuditEvent.objects.create(actor=actor, target=hold.student, action=f"Released term {hold.term_id} hold")
