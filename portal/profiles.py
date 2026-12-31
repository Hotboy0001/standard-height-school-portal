from django import forms
from django.core.exceptions import PermissionDenied, ValidationError

from .models import (Account, AuditEvent, ClassTeacher, EmergencyContact, GuardianDetail, GuardianLink,
                     Offering, Role, StudentProfile)
from .presentation import image_bytes


def manages(user):
    return user.is_authenticated and user.is_active and (user.is_superuser or user.role in (Role.REGISTRAR, Role.ADMIN))


def visible_students(user):
    if not user.is_authenticated or not user.is_active:
        return Account.objects.none()
    students = Account.objects.filter(role=Role.STUDENT, is_active=True)
    if manages(user):
        return students
    if user.role == Role.STUDENT:
        return students.filter(pk=user.pk)
    if user.role == Role.GUARDIAN:
        return students.filter(student_guardian_links__guardian=user,
                               student_guardian_links__revoked_at__isnull=True).distinct()
    if user.role == Role.TEACHER:
        from django.db.models import Q
        classes = ClassTeacher.objects.filter(teacher=user, term__current=True).values("section_id")
        subjects = Offering.objects.filter(teachers=user, term__current=True).values("section_id")
        return students.filter(Q(enrollment__term__current=True, enrollment__section_id__in=classes) |
                               Q(enrollment__term__current=True, enrollment__section_id__in=subjects)).distinct()
    return students.none()


def contact_access(user, student):
    if manages(user):
        return True
    if user.role == Role.GUARDIAN:
        return visible_students(user).filter(pk=student.pk).exists()
    return user.role == Role.TEACHER and ClassTeacher.objects.filter(
        teacher=user, term__current=True, section__enrollment__student=student,
        section__enrollment__term__current=True).exists()


def audit(actor, student, action):
    AuditEvent.objects.create(actor=actor, target=student, action=action)


def phone(value):
    if not all(c.isdigit() or c in "+ -()" for c in value) or not 7 <= sum(c.isdigit() for c in value) <= 16:
        raise ValidationError("Enter a valid phone number.")
    return value


class PhotoForm(forms.Form):
    photo = forms.FileField(required=False, help_text="JPEG or PNG, up to 2 MB.")
    clear = forms.BooleanField(required=False, label="Remove current photo")

    def clean_photo(self):
        upload = self.cleaned_data.get("photo")
        return image_bytes(upload, (640, 640)) if upload else None

    def clean(self):
        data = super().clean()
        if data.get("photo") and data.get("clear"):
            raise ValidationError("Choose a new photo or remove the current one.")
        return data


class GuardianForm(forms.ModelForm):
    class Meta:
        model = GuardianDetail
        fields = ["name", "relationship", "phone", "email", "address", "guardian_link"]
        widgets = {"address": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, student, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["guardian_link"].queryset = GuardianLink.objects.filter(
            student=student, revoked_at__isnull=True).select_related("guardian")
        self.fields["guardian_link"].help_text = "Optional. Link only a guardian already verified in person."

    def clean_phone(self):
        return phone(self.cleaned_data["phone"])


class ContactForm(forms.ModelForm):
    class Meta:
        model = EmergencyContact
        fields = ["name", "relationship", "phone", "authorized_by_guardian"]

    def clean_phone(self):
        return phone(self.cleaned_data["phone"])
