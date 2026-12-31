import secrets

from django.conf import settings
from django.db import models


def application_reference():
    return "SHIS-APP-" + secrets.token_hex(8).upper()


class AdmissionIntake(models.Model):
    section = models.ForeignKey("Section", on_delete=models.PROTECT)
    term = models.ForeignKey("Term", on_delete=models.PROTECT)
    accepting = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["section", "term"], name="unique_admission_intake")]

    def __str__(self):
        return f"{self.section} · {self.term}"


class AdmissionsAccess(models.Model):
    account = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    active = models.BooleanField(default=True)
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    updated = models.DateTimeField(auto_now=True)


class AdmissionPolicy(models.Model):
    # The school must choose a period before any real rejected records are purged.
    retention_days = models.PositiveIntegerField(null=True, blank=True)


class AdmissionApplication(models.Model):
    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Awaiting review"
        CHANGES = "changes", "Changes requested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        REGISTERED = "registered", "Registered"

    reference = models.CharField(max_length=32, unique=True, default=application_reference, editable=False)
    submission_key = models.CharField(max_length=64, unique=True, editable=False)
    code_digest = models.CharField(max_length=64, editable=False)
    intake = models.ForeignKey(AdmissionIntake, on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SUBMITTED)
    duplicate_key = models.CharField(max_length=64, db_index=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    decided_at = models.DateTimeField(null=True)
    registered_student = models.OneToOneField("Account", on_delete=models.PROTECT, null=True, related_name="+")


class AdmissionRevision(models.Model):
    application = models.ForeignKey(AdmissionApplication, on_delete=models.CASCADE, related_name="revisions")
    number = models.PositiveIntegerField()
    details = models.JSONField()
    photo = models.BinaryField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["application", "number"], name="unique_admission_revision")]


class AdmissionEvent(models.Model):
    application = models.ForeignKey(AdmissionApplication, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    action = models.CharField(max_length=32)
    public_message = models.CharField(max_length=1000, blank=True)
    staff_note = models.CharField(max_length=500, blank=True)
    created = models.DateTimeField(auto_now_add=True)


class AdmissionPurgeLog(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    count = models.PositiveIntegerField()
    created = models.DateTimeField(auto_now_add=True)
