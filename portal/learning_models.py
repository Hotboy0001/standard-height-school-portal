from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class GuardianLink(models.Model):
    guardian = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="guardian_links")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="student_guardian_links")
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    verified_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["guardian", "student"], condition=models.Q(revoked_at__isnull=True),
                                               name="unique_active_guardian_link")]


class SchemeWeek(models.Model):
    offering = models.ForeignKey("Offering", on_delete=models.PROTECT)
    week = models.PositiveSmallIntegerField()
    topic = models.CharField(max_length=200)
    objectives = models.TextField()
    activities = models.TextField()
    assessment = models.TextField(blank=True)
    published_content = models.JSONField(default=dict, blank=True)
    published = models.DateTimeField(null=True, blank=True)
    publisher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["offering", "week"], name="unique_scheme_week")]
        ordering = ["offering__subject__name", "week"]


class SchemeReference(models.Model):
    """A private, unassigned extract of a school scheme book."""

    level = models.CharField(max_length=16)
    subject = models.CharField(max_length=150)
    term_number = models.PositiveSmallIntegerField()
    start_page = models.PositiveIntegerField()
    end_page = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64, unique=True)
    file = models.FileField(upload_to="scheme-references/%Y/%m/")

    class Meta:
        ordering = ["level", "subject", "term_number"]

    def __str__(self):
        return f"{self.level} · {self.subject} · Term {self.term_number}"


class TimetablePeriod(models.Model):
    term = models.ForeignKey("Term", on_delete=models.PROTECT)
    weekday = models.PositiveSmallIntegerField(choices=[(i, day) for i, day in enumerate(
        ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])])
    start = models.TimeField()
    end = models.TimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["term", "weekday", "start"], name="unique_period_start")]
        ordering = ["weekday", "start"]

    def clean(self):
        if self.start and self.end and self.start >= self.end:
            raise ValidationError("End must follow start.")
        if self.term_id and self.start and self.end and TimetablePeriod.objects.filter(
                term_id=self.term_id, weekday=self.weekday, start__lt=self.end, end__gt=self.start).exclude(pk=self.pk).exists():
            raise ValidationError("Periods cannot overlap.")

    def __str__(self):
        return f"{self.term} · {self.get_weekday_display()} {self.start}–{self.end}"


class TeacherAvailability(models.Model):
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, limit_choices_to={"role": "teacher"})
    period = models.ForeignKey(TimetablePeriod, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["teacher", "period"], name="unique_teacher_period")]

    def __str__(self):
        return f"{self.teacher} · {self.period}"


class TimetableDraft(models.Model):
    term = models.OneToOneField("Term", on_delete=models.PROTECT)
    slots = models.JSONField(default=list)
    revision = models.PositiveIntegerField(default=1)
    editor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    updated = models.DateTimeField(auto_now=True)
    published = models.DateTimeField(null=True, blank=True)


class TimetablePublication(models.Model):
    term = models.ForeignKey("Term", on_delete=models.PROTECT)
    slots = models.JSONField()
    publisher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
