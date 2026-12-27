import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import AccessCode, Account, AttemptBucket, AuditEvent, Role


def digest(value):
    return salted_hmac("shis-foundation", value, algorithm="sha256").hexdigest()


@transaction.atomic
def allow_attempt(request, scope, identifier):
    now = timezone.now()
    AttemptBucket.objects.filter(until__lte=now).delete()
    allowed = True
    for label, value, limit in [("ip", request.META.get("REMOTE_ADDR", ""), 100), ("id", identifier.casefold(), 12)]:
        key = digest(f"{scope}/{label}/{value}")
        bucket, _ = AttemptBucket.objects.get_or_create(key=key, defaults={"until": now + timedelta(minutes=10)})
        if bucket.count >= limit:
            allowed = False
        else:
            bucket.count += 1
            bucket.save(update_fields=["count"])
    return allowed


def recovery_targets(actor):
    accounts = Account.objects.filter(is_active=True, is_superuser=False)
    if actor.is_superuser:
        return accounts
    if actor.role == Role.REGISTRAR:
        return accounts.filter(role=Role.STUDENT, is_staff=False)
    return accounts.none()


def issue_code(actor, account):
    code = secrets.token_urlsafe(18)
    AccessCode.objects.update_or_create(account=account, defaults={
        "digest": digest(code), "expires": timezone.now() + timedelta(minutes=15)})
    AuditEvent.objects.create(actor=actor, target=account, action="Single-use code issued")
    return code
