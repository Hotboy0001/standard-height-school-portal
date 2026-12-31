import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Homework(models.Model):
    offering = models.ForeignKey("Offering", on_delete=models.PROTECT, related_name="homework")
    title = models.CharField(max_length=160)
    instructions = models.TextField(max_length=5000)
    due = models.DateTimeField()
    possible = models.DecimalField(max_digits=6, decimal_places=1)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created = models.DateTimeField(default=timezone.now)
    revision = models.PositiveIntegerField(default=1)


class HomeworkRevision(models.Model):
    homework = models.ForeignKey(Homework, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    data = models.JSONField()
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["homework", "number"], name="unique_homework_revision")]


class HomeworkWork(models.Model):
    homework = models.ForeignKey(Homework, on_delete=models.PROTECT, related_name="work")
    enrollment = models.ForeignKey("Enrollment", on_delete=models.PROTECT)
    allow_attempt = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=0)
    draft_attempt = models.ForeignKey("HomeworkAttempt", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    draft_score = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    draft_feedback = models.TextField(max_length=2000, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["homework", "enrollment"], name="unique_homework_work")]


class HomeworkAttempt(models.Model):
    work = models.ForeignKey(HomeworkWork, on_delete=models.PROTECT, related_name="attempts")
    number = models.PositiveIntegerField()
    text = models.TextField(max_length=10000, blank=True)
    submitted = models.DateTimeField(default=timezone.now)
    late = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["work", "number"], name="unique_homework_attempt")]


def homework_path(instance, filename):
    return f"homework/{uuid.uuid4().hex}{'.' + filename.rsplit('.', 1)[-1].lower()}"


class HomeworkFile(models.Model):
    attempt = models.ForeignKey(HomeworkAttempt, on_delete=models.PROTECT, related_name="files")
    file = models.FileField(upload_to=homework_path)
    name = models.CharField(max_length=160)
    size = models.PositiveIntegerField()


class HomeworkGrade(models.Model):
    work = models.ForeignKey(HomeworkWork, on_delete=models.PROTECT, related_name="grades")
    attempt = models.ForeignKey(HomeworkAttempt, null=True, on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    score = models.DecimalField(max_digits=6, decimal_places=1)
    feedback = models.TextField(max_length=2000, blank=True)
    reason = models.CharField(max_length=300, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    published = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["work", "number"], name="unique_homework_grade")]


class HomeworkNote(models.Model):
    enrollment = models.ForeignKey("Enrollment", on_delete=models.PROTECT)
    offering = models.ForeignKey("Offering", on_delete=models.PROTECT)
    score = models.DecimalField(max_digits=3, decimal_places=1)
    fingerprint = models.CharField(max_length=64)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["enrollment", "offering", "id"])]


class HomeworkNotice(models.Model):
    homework = models.ForeignKey(Homework, on_delete=models.PROTECT)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    key = models.CharField(max_length=100)
    message = models.CharField(max_length=200)
    available = models.DateTimeField(default=timezone.now)
    read_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["recipient", "key"], name="unique_homework_notice")]
