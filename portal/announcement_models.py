from django.conf import settings
from django.db import models
from django.utils import timezone


class Announcement(models.Model):
    section = models.ForeignKey("Section", null=True, blank=True, on_delete=models.PROTECT)
    term = models.ForeignKey("Term", null=True, blank=True, on_delete=models.PROTECT)
    offering = models.ForeignKey("Offering", null=True, blank=True, on_delete=models.PROTECT)
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    published_revision = models.ForeignKey("AnnouncementRevision", null=True, blank=True,
        on_delete=models.PROTECT, related_name="+")


class AnnouncementRevision(models.Model):
    class State(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Awaiting approval"
        PUBLISHED = "published", "Published"
        SUPERSEDED = "superseded", "Superseded"
        REJECTED = "rejected", "Returned for revision"

    announcement = models.ForeignKey(Announcement, on_delete=models.PROTECT, related_name="revisions")
    number = models.PositiveIntegerField()
    title = models.CharField(max_length=160)
    body = models.TextField(max_length=5000)
    urgent = models.BooleanField(default=False)
    expires = models.DateField()
    state = models.CharField(max_length=16, choices=State.choices, default=State.DRAFT)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True)
    approved_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["announcement", "number"], name="unique_announcement_revision")]


class AnnouncementRead(models.Model):
    revision = models.ForeignKey(AnnouncementRevision, on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    read_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["revision", "user"], name="unique_announcement_read")]


class AnnouncementContact(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    email = models.EmailField(blank=True)
    email_verified = models.BooleanField(default=False)
    email_opt_in = models.BooleanField(default=False)
    whatsapp = models.CharField(max_length=16, blank=True, help_text="International number, e.g. +234…")
    whatsapp_verified = models.BooleanField(default=False)
    whatsapp_opt_in = models.BooleanField(default=False)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    updated = models.DateTimeField(auto_now=True)


class AnnouncementDelivery(models.Model):
    class Channel(models.TextChoices):
        EMAIL = "email", "Email"
        WHATSAPP = "whatsapp", "WhatsApp"

    class State(models.TextChoices):
        DISABLED = "disabled", "Not configured"
        PENDING = "pending", "Pending"
        SENDING = "sending", "Sending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        UNKNOWN = "unknown", "Delivery uncertain"

    revision = models.ForeignKey(AnnouncementRevision, on_delete=models.PROTECT, related_name="deliveries")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    channel = models.CharField(max_length=12, choices=Channel.choices)
    state = models.CharField(max_length=12, choices=State.choices, default=State.DISABLED)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt = models.DateTimeField(default=timezone.now)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["revision", "recipient", "channel"], name="unique_announcement_delivery")]
