from django.conf import settings
from django.db import models


class ClassTeacher(models.Model):
    section = models.ForeignKey("Section", on_delete=models.PROTECT)
    term = models.ForeignKey("Term", on_delete=models.PROTECT)
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, limit_choices_to={"role": "teacher"})

    class Meta:
        constraints = [models.UniqueConstraint(fields=["section", "term"], name="one_class_teacher")]

    def __str__(self):
        return f"{self.section} · {self.term} · {self.teacher}"


class SchoolHoliday(models.Model):
    date = models.DateField(unique=True)
    name = models.CharField(max_length=120)
    calendar_entry = models.ForeignKey("CalendarEntry", null=True, blank=True, on_delete=models.PROTECT,
                                       related_name="holiday_days")

    def __str__(self):
        return f"{self.date} · {self.name}"


class AttendanceEntry(models.Model):
    class Status(models.TextChoices):
        PRESENT = "present", "Present"
        ABSENT = "absent", "Absent"
        LATE = "late", "Late"
        EXCUSED = "excused", "Excused"
        PENDING = "pending", "Pending"

    enrollment = models.ForeignKey("Enrollment", on_delete=models.PROTECT)
    date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices)
    arrival = models.TimeField(null=True, blank=True)
    excuse_reason = models.CharField(max_length=300, blank=True)
    review_note = models.CharField(max_length=300, blank=True)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    reviewed = models.DateTimeField(null=True)
    updated = models.DateTimeField(auto_now=True)
    revision = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["enrollment", "date"], name="unique_daily_attendance")]


class AttendanceChange(models.Model):
    entry = models.ForeignKey(AttendanceEntry, on_delete=models.PROTECT, related_name="changes")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    before = models.TextField(blank=True)
    after = models.TextField()
    reason = models.CharField(max_length=300)
    created = models.DateTimeField(auto_now_add=True)
