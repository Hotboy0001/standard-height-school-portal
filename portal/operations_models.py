from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class FeeEntry(models.Model):
    class Kind(models.TextChoices):
        CHARGE = "charge", "Charge"
        PAYMENT = "payment", "Payment"
        ADJUSTMENT = "adjustment", "Adjustment"

    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        TRANSFER = "transfer", "Bank transfer"
        POS = "pos", "Card / POS"
        OTHER = "other", "Other"

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    term = models.ForeignKey("Term", on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    amount = models.BigIntegerField(help_text="Amount in kobo. Adjustments may be negative.")
    description = models.CharField(max_length=200)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    paid_on = models.DateField(null=True, blank=True)
    payment_method = models.CharField(max_length=12, choices=Method.choices, blank=True)
    payment_reference = models.CharField(max_length=100, blank=True)
    submission_key = models.UUIDField(null=True, blank=True, unique=True, editable=False)

    @property
    def active_receipt(self):
        if self.kind == self.Kind.PAYMENT:
            return self.receipts.filter(voided__isnull=True).first()
        return None


class FeeExtension(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    term = models.ForeignKey("Term", on_delete=models.PROTECT)
    deadline = models.DateField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created = models.DateTimeField(auto_now_add=True)


class ReportHold(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    term = models.ForeignKey("Term", on_delete=models.PROTECT)
    reason = models.CharField(max_length=200)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    released_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True)
    released = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student", "term"], condition=models.Q(released__isnull=True),
                                               name="one_active_term_hold")]


class ScheduleSlot(models.Model):
    offering = models.ForeignKey("Offering", on_delete=models.PROTECT)
    weekday = models.PositiveSmallIntegerField(choices=[(i, day) for i, day in enumerate(
        ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])])
    start = models.TimeField()
    end = models.TimeField()
    room = models.CharField(max_length=80, blank=True)

    def clean(self):
        if self.start and self.end and self.start >= self.end:
            raise ValidationError("The end time must follow the start time.")
        if not self.offering_id or not self.start or not self.end:
            return
        offering = self.offering
        overlaps = ScheduleSlot.objects.filter(offering__term=offering.term, weekday=self.weekday,
                                               start__lt=self.end, end__gt=self.start).exclude(pk=self.pk)
        if overlaps.filter(offering__section=offering.section).exists():
            raise ValidationError("This class already has a lesson at that time.")
        if overlaps.filter(offering__teachers__in=offering.teachers.all()).exists():
            raise ValidationError("An assigned teacher already has a lesson at that time.")


class Syllabus(models.Model):
    offering = models.OneToOneField("Offering", on_delete=models.PROTECT)
    file = models.FileField(upload_to="syllabuses/%Y/%m/")
    publisher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    published = models.DateTimeField(default=timezone.now)


class WeeklyProgress(models.Model):
    offering = models.ForeignKey("Offering", on_delete=models.PROTECT)
    week = models.DateField(help_text="Monday of the school week")
    update = models.TextField(max_length=2000)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("offering", "week")


class CheckIn(models.Model):
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    date = models.DateField()
    time = models.DateTimeField(default=timezone.now)
    late = models.BooleanField()

    class Meta:
        unique_together = ("teacher", "date")
