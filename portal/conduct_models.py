from django.conf import settings
from django.db import models
from django.utils import timezone


class TermConduct(models.Model):
    enrollment = models.OneToOneField("Enrollment", on_delete=models.PROTECT)
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    ratings = models.JSONField(default=dict)
    comment = models.TextField(max_length=1500, blank=True)
    revision = models.PositiveIntegerField(default=0)
    updated = models.DateTimeField(default=timezone.now)


class ConductRevision(models.Model):
    conduct = models.ForeignKey(TermConduct, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    ratings = models.JSONField()
    comment = models.TextField(max_length=1500, blank=True)
    reason = models.CharField(max_length=300, blank=True)
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["conduct", "number"], name="unique_conduct_revision")]


class ConductReissue(models.Model):
    snapshot = models.OneToOneField("ReportSnapshot", on_delete=models.PROTECT, related_name="conduct_reissue")
    previous = models.ForeignKey("ReportSnapshot", on_delete=models.PROTECT, related_name="+")
    revision = models.ForeignKey(ConductRevision, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=300)
    created = models.DateTimeField(default=timezone.now)
