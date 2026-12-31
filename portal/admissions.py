import hashlib
import secrets
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .admission_models import (AdmissionApplication, AdmissionEvent, AdmissionPolicy, AdmissionPurgeLog,
                               AdmissionRevision, AdmissionsAccess)
from .models import Account, AuditEvent, Enrollment, Role

STAFF_ROLES = [Role.TEACHER, Role.REGISTRAR, Role.ADMIN, Role.PRINCIPAL, Role.FINANCE, Role.ACADEMIC, Role.OPERATIONS]


def code_hash(code):
    return salted_hmac("shis-admission-access", code, algorithm="sha256").hexdigest()


def duplicate_hash(details, intake):
    parts = [details["first_name"].casefold().strip(), details["last_name"].casefold().strip(),
             details["birth_date"], str(intake.pk)]
    return salted_hmac("shis-admission-duplicate", "|".join(parts), algorithm="sha256").hexdigest()


def staff_eligible(user):
    return user.is_active and user.is_authenticated and user.role in STAFF_ROLES


def can_review(user):
    return staff_eligible(user) and AdmissionsAccess.objects.filter(account=user, active=True).exists()


def registrar(user):
    return user.is_authenticated and user.is_active and (user.is_superuser or user.role == Role.REGISTRAR)


def can_view(user, application):
    if can_review(user):
        return True
    if not registrar(user):
        return False
    return application.status != AdmissionApplication.Status.SUBMITTED or application.events.filter(
        actor=user, action="submitted").exists()


def require_super(user):
    if not user.is_authenticated or not user.is_active or not user.is_superuser:
        raise PermissionDenied


@transaction.atomic
def set_access(actor, account, active):
    require_super(actor)
    if not staff_eligible(account):
        raise ValidationError("Choose an active staff account.")
    AdmissionsAccess.objects.update_or_create(account=account, defaults={"active": active, "granted_by": actor})
    AuditEvent.objects.create(actor=actor, target=account, action="Admissions access granted" if active else "Admissions access revoked")


def event(application, actor, action, message="", staff_note=""):
    AdmissionEvent.objects.create(application=application, actor=actor, action=action, public_message=message, staff_note=staff_note)


@transaction.atomic
def submit(intake, details, photo, submission_key, actor=None):
    if actor is not None and not registrar(actor):
        raise PermissionDenied
    # Recheck the intake inside the transaction.
    if not intake.__class__.objects.filter(pk=intake.pk, accepting=True).exists():
        raise ValidationError("This intake is no longer accepting applications.")
    code = secrets.token_urlsafe(24)
    application = AdmissionApplication.objects.create(intake=intake, submission_key=submission_key,
        code_digest=code_hash(code), duplicate_key=duplicate_hash(details, intake))
    AdmissionRevision.objects.create(application=application, number=1, details=details, photo=photo)
    event(application, actor, "submitted")
    return application, code


@transaction.atomic
def decide(actor, application_id, revision, action, message):
    if not can_review(actor):
        raise PermissionDenied
    application = AdmissionApplication.objects.select_for_update().get(pk=application_id)
    latest = application.revisions.order_by("-number").first()
    if application.status != AdmissionApplication.Status.SUBMITTED or not latest or latest.number != revision:
        raise ValidationError("The application changed. Reload it before deciding.")
    status = {"approve": AdmissionApplication.Status.APPROVED, "reject": AdmissionApplication.Status.REJECTED,
              "changes": AdmissionApplication.Status.CHANGES}.get(action)
    if not status or (action != "approve" and not message.strip()):
        raise ValidationError("Choose a decision and provide a message for corrections or rejection.")
    application.status = status
    application.decided_at = timezone.now()
    application.save(update_fields=["status", "decided_at", "updated"])
    event(application, actor, action, message.strip())


@transaction.atomic
def resubmit(application_id, expected_revision, details, photo=None):
    application = AdmissionApplication.objects.select_for_update().select_related("intake").get(pk=application_id)
    latest = application.revisions.order_by("-number").first()
    if application.status != AdmissionApplication.Status.CHANGES or not latest or latest.number != expected_revision:
        raise ValidationError("The application changed. Reload before resubmitting.")
    AdmissionRevision.objects.create(application=application, number=latest.number+1, details=details,
                                    photo=photo if photo is not None else bytes(latest.photo))
    application.duplicate_key = duplicate_hash(details, application.intake)
    application.status = AdmissionApplication.Status.SUBMITTED
    application.decided_at = None
    application.save(update_fields=["duplicate_key", "status", "decided_at", "updated"])
    event(application, None, "resubmitted")


@transaction.atomic
def register(actor, application_id, revision, verified):
    if not registrar(actor):
        raise PermissionDenied
    if not verified:
        raise ValidationError("Verify the original documents in person first.")
    application = AdmissionApplication.objects.select_for_update().select_related("intake__section", "intake__term").get(pk=application_id)
    latest = application.revisions.order_by("-number").first()
    if application.status != AdmissionApplication.Status.APPROVED or not latest or latest.number != revision:
        raise ValidationError("Only a current approved application can be registered once.")
    data = latest.details
    # Match the existing registrar registration number format.
    account = Account(role=Role.STUDENT, first_name=data["first_name"], last_name=data["last_name"])
    account.set_unusable_password()
    account.username = secrets.token_hex(16)
    account.save()
    section = application.intake.section
    prefix = f"SHIS/{section.level.upper()}/{section.stream.upper()}/"
    serial = account.pk
    while Account.objects.filter(username=f"{prefix}{serial:04d}").exists():
        serial += 1
    account.username = f"{prefix}{serial:04d}"
    account.save(update_fields=["username"])
    Enrollment.objects.create(student=account, term=application.intake.term, section=section)
    application.registered_student = account
    application.status = AdmissionApplication.Status.REGISTERED
    application.save(update_fields=["registered_student", "status", "updated"])
    event(application, actor, "registered")
    AuditEvent.objects.create(actor=actor, target=account, action="Student registered from admission")
    return account


@transaction.atomic
def rotate_code(actor, application_id):
    if not registrar(actor):
        raise PermissionDenied
    application = AdmissionApplication.objects.select_for_update().get(pk=application_id)
    if not can_view(actor, application) and not actor.is_superuser:
        raise PermissionDenied
    code = secrets.token_urlsafe(24)
    application.code_digest = code_hash(code)
    application.save(update_fields=["code_digest", "updated"])
    event(application, actor, "access code reset")
    return code


@transaction.atomic
def record_contact(actor, application_id, channel, note):
    if not registrar(actor):
        raise PermissionDenied
    application = AdmissionApplication.objects.select_for_update().get(pk=application_id)
    if application.status == AdmissionApplication.Status.SUBMITTED or channel not in ("phone", "in person"):
        raise ValidationError("Record contact after a review decision.")
    event(application, actor, "contact " + channel, staff_note=note)


@transaction.atomic
def purge_rejected(actor):
    require_super(actor)
    policy = AdmissionPolicy.objects.filter(pk=1).first()
    if not policy or not policy.retention_days or policy.retention_days < 1:
        raise ValidationError("Set a retention period before deleting records.")
    cutoff = timezone.now() - timedelta(days=policy.retention_days)
    eligible = AdmissionApplication.objects.filter(status=AdmissionApplication.Status.REJECTED, decided_at__lte=cutoff)
    count = eligible.count()
    eligible.delete()
    AdmissionPurgeLog.objects.create(actor=actor, count=count)
    return count
