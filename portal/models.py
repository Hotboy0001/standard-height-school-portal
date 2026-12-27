import json

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q


class Role(models.TextChoices):
    STUDENT = "student", "Student"
    TEACHER = "teacher", "Teacher"
    REGISTRAR = "registrar", "Registrar"
    ADMIN = "admin", "School administrator"
    PRINCIPAL = "principal", "Principal"
    FINANCE = "finance", "Finance administrator"
    ACADEMIC = "academic", "Academic administrator"
    OPERATIONS = "operations", "Operations administrator"


class Section(models.Model):
    level = models.SlugField(max_length=16)
    stream = models.SlugField(max_length=32)

    class Meta:
        unique_together = ("level", "stream")

    def __str__(self):
        return f"{self.level.upper()} {self.stream.title()}"


class Account(AbstractUser):
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.TEACHER)
    # Login also accepts generated admission numbers with slashes.
    username = models.CharField(max_length=150, unique=True, verbose_name="Login identifier")

    def __str__(self):
        return self.get_full_name() or self.username


class Term(models.Model):
    name = models.CharField(max_length=80, unique=True)
    current = models.BooleanField(default=False)
    fee_deadline = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["current"], condition=Q(current=True), name="one_current_term")]

    def __str__(self):
        return self.name


class Subject(models.Model):
    name = models.CharField(max_length=64, unique=True)

    def __str__(self):
        return self.name


class Enrollment(models.Model):
    student = models.ForeignKey(Account, on_delete=models.PROTECT, limit_choices_to={"role": Role.STUDENT})
    term = models.ForeignKey(Term, on_delete=models.PROTECT)
    section = models.ForeignKey(Section, on_delete=models.PROTECT)

    class Meta:
        unique_together = ("student", "term")

    def __str__(self):
        return f"{self.student} · {self.section} · {self.term}"


class Offering(models.Model):
    section = models.ForeignKey(Section, on_delete=models.PROTECT)
    term = models.ForeignKey(Term, on_delete=models.PROTECT)
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    teachers = models.ManyToManyField(Account, limit_choices_to={"role": Role.TEACHER}, blank=True)

    class Meta:
        unique_together = ("term", "section", "subject")

    def __str__(self):
        return f"{self.section} · {self.subject} · {self.term}"


class AccessCode(models.Model):
    account = models.OneToOneField(Account, on_delete=models.CASCADE)
    digest = models.CharField(max_length=128)
    expires = models.DateTimeField()


class AuditEvent(models.Model):
    actor = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    target = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=120)
    created = models.DateTimeField(auto_now_add=True)


class AttemptBucket(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    count = models.PositiveIntegerField(default=0)
    until = models.DateTimeField()


class Score(models.Model):
    enrollment = models.ForeignKey(Enrollment, on_delete=models.PROTECT)
    offering = models.ForeignKey(Offering, on_delete=models.PROTECT)
    test = models.DecimalField(max_digits=4, decimal_places=1, null=True)
    note = models.DecimalField(max_digits=4, decimal_places=1, null=True)
    exam = models.DecimalField(max_digits=4, decimal_places=1, null=True)
    reason = models.CharField(max_length=300, blank=True)
    editor = models.ForeignKey(Account, on_delete=models.PROTECT)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["enrollment", "offering"], name="unique_score")]


class ReportRelease(models.Model):
    section = models.ForeignKey(Section, on_delete=models.PROTECT)
    term = models.ForeignKey(Term, on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    approver = models.ForeignKey(Account, on_delete=models.PROTECT)
    fingerprint = models.CharField(max_length=64, blank=True)
    published = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["section", "term", "version"], name="unique_release")]


class ScoreChange(models.Model):
    score = models.ForeignKey(Score, on_delete=models.PROTECT)
    actor = models.ForeignKey(Account, on_delete=models.PROTECT)
    before = models.TextField()
    after = models.TextField()
    reason = models.CharField(max_length=300, blank=True)
    created = models.DateTimeField(auto_now_add=True)


class ReportSnapshot(models.Model):
    release = models.ForeignKey(ReportRelease, on_delete=models.PROTECT)
    student = models.ForeignKey(Account, on_delete=models.PROTECT)
    content = models.TextField()

    @property
    def result(self):
        return json.loads(self.content)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["release", "student"], name="unique_snapshot")]


from .operations_models import CheckIn, FeeEntry, FeeExtension, ReportHold, ScheduleSlot, Syllabus, WeeklyProgress
