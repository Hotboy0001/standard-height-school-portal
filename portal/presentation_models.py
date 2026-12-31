from django.conf import settings
from django.db import models
from django.utils import timezone


class ReportSignature(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    image = models.BinaryField()
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    updated = models.DateTimeField(default=timezone.now)


class ReportBranding(models.Model):
    # The supplied school logo is the default when no replacement is configured.
    logo = models.BinaryField()
    editor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    updated = models.DateTimeField(default=timezone.now)


class ReportSignoff(models.Model):
    enrollment = models.OneToOneField("Enrollment", on_delete=models.PROTECT)
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    comment = models.TextField(max_length=1500)
    correction_reason = models.CharField(max_length=300, blank=True)
    signed_at = models.DateTimeField(default=timezone.now)
    fingerprint = models.CharField(max_length=64)
    teacher_name = models.CharField(max_length=300)
    teacher_image = models.BinaryField()
    principal_remark = models.TextField(max_length=1500, blank=True)
    published_at = models.DateTimeField(null=True)
