import secrets
import ipaddress
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import AccessCode, Account, AttemptBucket, AuditEvent, Role


def client_address(request):
    remote = request.META.get("REMOTE_ADDR", "")
    if remote in getattr(settings, "SHIS_TRUSTED_PROXY_IPS", ()):
        forwarded = request.META.get("HTTP_X_REAL_IP", "")
        try:
            return str(ipaddress.ip_address(forwarded))
        except ValueError:
            pass
    return remote


def digest(value):
    return salted_hmac("shis-foundation", value, algorithm="sha256").hexdigest()


@transaction.atomic
def allow_attempt(request, scope, identifier):
    now = timezone.now()
    AttemptBucket.objects.filter(until__lte=now).delete()
    for label, value, limit in [("ip", client_address(request), 100), ("id", identifier.casefold(), 12)]:
        key = digest(f"{scope}/{label}/{value}")
        bucket, _ = AttemptBucket.objects.get_or_create(key=key, defaults={"until": now + timedelta(minutes=10)})
        if bucket.count >= limit:
            return False
        bucket.count += 1
        bucket.save(update_fields=["count"])
    return True


def login_keys(request, identifier):
    client = client_address(request)
    return (digest(f"login/client/{client}"), digest(f"login/pair/{client}/{identifier[:150].casefold()}"))


def login_allowed(request, identifier):
    client, pair = login_keys(request, identifier)
    counts = dict(AttemptBucket.objects.filter(key__in=[client, pair], until__gt=timezone.now()).values_list("key", "count"))
    return counts.get(client, 0) < 100 and counts.get(pair, 0) < 12


@transaction.atomic
def login_failed(request, identifier):
    now = timezone.now()
    for key in login_keys(request, identifier):
        bucket, _ = AttemptBucket.objects.get_or_create(key=key, defaults={"until": now + timedelta(minutes=10)})
        if bucket.until <= now:
            bucket.count = 0
            bucket.until = now + timedelta(minutes=10)
        bucket.count += 1
        bucket.save(update_fields=["count", "until"])
    # Expired rows are removed on failures, keeping successful logins read-only.
    AttemptBucket.objects.filter(until__lte=now).delete()


def login_succeeded(request, identifier):
    pair = login_keys(request, identifier)[1]
    if AttemptBucket.objects.filter(key=pair).exists():
        AttemptBucket.objects.filter(key=pair).delete()


def recovery_targets(actor):
    accounts = Account.objects.filter(is_active=True, is_superuser=False).exclude(role=Role.GUARDIAN)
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
