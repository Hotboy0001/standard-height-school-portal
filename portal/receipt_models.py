import uuid

from django.conf import settings
from django.db import models


def receipt_number():
    return "SHIS-FR-" + uuid.uuid4().hex.upper()


class FeeReceipt(models.Model):
    number = models.CharField(max_length=48, unique=True, default=receipt_number, editable=False)
    payment = models.ForeignKey("FeeEntry", on_delete=models.PROTECT, related_name="receipts")
    snapshot = models.JSONField()
    logo = models.BinaryField()
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    issued = models.DateTimeField(auto_now_add=True)
    voided = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True)
    void_reason = models.CharField(max_length=300, blank=True)
    replaces = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, related_name="replacement")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["payment"], condition=models.Q(voided__isnull=True),
                                               name="one_active_payment_receipt")]


class PaymentCorrection(models.Model):
    payment = models.ForeignKey("FeeEntry", on_delete=models.PROTECT, related_name="corrections")
    receipt = models.ForeignKey(FeeReceipt, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    before = models.JSONField()
    after = models.JSONField()
    reason = models.CharField(max_length=300)
    created = models.DateTimeField(auto_now_add=True)
