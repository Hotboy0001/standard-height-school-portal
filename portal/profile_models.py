from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models


class StudentProfile(models.Model):
    student = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="student_profile")
    photo = models.BinaryField(blank=True, default=bytes)
    updated = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True)
    birth_date = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=20, blank=True)
    address = models.TextField(max_length=500, blank=True)
    admission_date = models.DateField(null=True, blank=True)
    previous_school = models.CharField(max_length=200, blank=True)


class GuardianDetail(models.Model):
    profile = models.ForeignKey(StudentProfile, on_delete=models.PROTECT, related_name="guardian_details")
    name = models.CharField(max_length=200)
    relationship = models.CharField(max_length=80)
    phone = models.CharField(max_length=30)
    email = models.EmailField(blank=True)
    address = models.TextField(max_length=500)
    guardian_link = models.OneToOneField("GuardianLink", on_delete=models.PROTECT, null=True, blank=True)


class EmergencyContact(models.Model):
    profile = models.ForeignKey(StudentProfile, on_delete=models.PROTECT, related_name="emergency_contacts")
    priority = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(2)])
    name = models.CharField(max_length=200)
    relationship = models.CharField(max_length=80)
    phone = models.CharField(max_length=30)
    authorized_by_guardian = models.CharField(max_length=200, help_text="Name of the guardian who authorized this contact.")

    class Meta:
        ordering = ["priority"]
        constraints = [models.UniqueConstraint(fields=["profile", "priority"], name="unique_emergency_priority"),
                       models.CheckConstraint(condition=models.Q(priority__in=[1, 2]), name="valid_emergency_priority")]
