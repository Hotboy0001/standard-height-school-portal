from django.conf import settings
from django.db import models


class StaffProfile(models.Model):
    staff = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="staff_profile")
    staff_number = models.CharField(max_length=80, unique=True, verbose_name="Staff ID")
    photo = models.BinaryField(blank=True, default=bytes)
    birth_date = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=20, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(max_length=500, blank=True)
    department = models.CharField(max_length=120, blank=True)
    job_title = models.CharField(max_length=120, blank=True)
    qualifications = models.TextField(max_length=1000, blank=True)
    employment_date = models.DateField(null=True, blank=True)
    emergency_name = models.CharField(max_length=200, blank=True)
    emergency_relationship = models.CharField(max_length=80, blank=True)
    emergency_phone = models.CharField(max_length=30, blank=True)
    updated = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True)


class BiodataRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    target = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="biodata_requests")
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submitted_biodata_requests")
    kind = models.CharField(max_length=10, choices=[("student", "Student"), ("staff", "Staff")])
    changes = models.JSONField(default=dict)
    base_hash = models.CharField(max_length=64)
    photo = models.BinaryField(default=bytes, blank=True)
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True)
    review_note = models.CharField(max_length=500, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    reviewed = models.DateTimeField(null=True)
