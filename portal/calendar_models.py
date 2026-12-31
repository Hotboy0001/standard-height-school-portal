from django.conf import settings
from django.db import models
from django.utils import timezone


class CalendarEntry(models.Model):
    class Kind(models.TextChoices):
        EVENT = "event", "School event"
        EXAM = "exam", "Exam"
        HOLIDAY = "holiday", "Holiday"

    kind = models.CharField(max_length=12, choices=Kind.choices)
    title = models.CharField(max_length=160)
    section = models.ForeignKey("Section", null=True, blank=True, on_delete=models.PROTECT)
    term = models.ForeignKey("Term", null=True, blank=True, on_delete=models.PROTECT)
    offering = models.ForeignKey("Offering", null=True, blank=True, on_delete=models.PROTECT)
    supervisor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.PROTECT, related_name="+")
    public = models.BooleanField(default=False)
    start_date = models.DateField()
    end_date = models.DateField()
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    venue = models.CharField(max_length=160, blank=True)
    description = models.TextField(max_length=3000, blank=True)
    cancelled = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=1)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_date", "start_time", "title"]
        indexes = [models.Index(fields=["start_date", "end_date", "cancelled"])]

    def __str__(self):
        return self.title


class CalendarRevision(models.Model):
    entry = models.ForeignKey(CalendarEntry, on_delete=models.PROTECT, related_name="revisions")
    number = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    action = models.CharField(max_length=20)
    data = models.JSONField()
    acknowledgement = models.BooleanField(default=False)
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["entry", "number"], name="unique_calendar_revision")]


class CalendarNotice(models.Model):
    revision = models.ForeignKey(CalendarRevision, on_delete=models.PROTECT, related_name="notices")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    read_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["revision", "recipient"], name="unique_calendar_notice")]


class CalendarDelivery(models.Model):
    revision = models.ForeignKey(CalendarRevision, on_delete=models.PROTECT, related_name="deliveries")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    channel = models.CharField(max_length=12, choices=[("email", "Email"), ("whatsapp", "WhatsApp")])
    state = models.CharField(max_length=16, default="queued")
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["revision", "recipient", "channel"], name="unique_calendar_delivery")]


class CalendarPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    email_opt_in = models.BooleanField(default=False)
    whatsapp_opt_in = models.BooleanField(default=False)
