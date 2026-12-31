from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class WeeklyRemark(models.Model):
    enrollment = models.ForeignKey("Enrollment", on_delete=models.PROTECT)
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    offering = models.ForeignKey("Offering", null=True, blank=True, on_delete=models.PROTECT)
    week_start = models.DateField()
    draft = models.TextField(max_length=1500, blank=True)
    revision = models.PositiveIntegerField(default=0)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["enrollment", "teacher", "week_start"],
                condition=Q(offering__isnull=True), name="unique_class_week_remark"),
            models.UniqueConstraint(fields=["enrollment", "teacher", "offering", "week_start"],
                condition=Q(offering__isnull=False), name="unique_subject_week_remark"),
        ]


class WeeklyRemarkVersion(models.Model):
    remark = models.ForeignKey(WeeklyRemark, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    text = models.TextField(max_length=1500)
    reason = models.CharField(max_length=300, blank=True)
    published = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["remark", "number"], name="unique_week_remark_version")]


class SubjectRemark(models.Model):
    enrollment = models.ForeignKey("Enrollment", on_delete=models.PROTECT)
    offering = models.ForeignKey("Offering", on_delete=models.PROTECT)
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["enrollment", "offering", "teacher"], name="unique_final_subject_remark")]


class SubjectRemarkVersion(models.Model):
    remark = models.ForeignKey(SubjectRemark, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    text = models.TextField(max_length=1500)
    reason = models.CharField(max_length=300, blank=True)
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["remark", "number"], name="unique_subject_remark_version")]
