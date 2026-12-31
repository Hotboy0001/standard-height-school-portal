import hashlib
import json
from datetime import date

from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (Account, AuditEvent, BiodataRequest, Role, StaffProfile, StudentProfile)
from .presentation import image_bytes
from .profiles import phone, visible_students

STUDENT_FIELDS = ("birth_date", "gender", "address", "admission_date", "previous_school")
STAFF_FIELDS = ("staff_number", "birth_date", "gender", "phone", "email", "address", "department", "job_title",
                "qualifications", "employment_date", "emergency_name", "emergency_relationship", "emergency_phone")
NAME_FIELDS = ("first_name", "last_name")
STAFF_ROLES = [r for r in Role.values if r not in (Role.STUDENT, Role.GUARDIAN)]
GENDER = [("", "Not recorded"), ("Female", "Female"), ("Male", "Male"), ("Other", "Other"),
          ("Not stated", "Prefer not to say")]


def manages(user, kind):
    return user.is_authenticated and user.is_active and (user.is_superuser or
        (kind == "student" and user.role == Role.REGISTRAR))


def require_manager(user, kind):
    if not manages(user, kind):
        raise PermissionDenied


def accounts(kind):
    qs = Account.objects.filter(is_active=True)
    return qs.filter(role=Role.STUDENT) if kind == "student" else qs.filter(role__in=STAFF_ROLES)


def may_view(user, target, kind):
    if not user.is_authenticated or not user.is_active:
        return False
    if manages(user, kind) or user.pk == target.pk:
        return True
    return kind == "student" and user.role in (Role.TEACHER, Role.GUARDIAN) and visible_students(user).filter(pk=target.pk).exists()


def may_request(user, target, kind):
    if not user.is_authenticated or not user.is_active:
        return False
    if user.pk == target.pk:
        return True
    if kind == "student" and user.role == Role.GUARDIAN:
        return visible_students(user).filter(pk=target.pk).exists()
    return False


def profile_for(target, kind):
    cls, key = (StudentProfile, "student") if kind == "student" else (StaffProfile, "staff")
    return cls.objects.filter(**{key: target}).first()


def values_for(target, kind, profile=None):
    profile = profile or profile_for(target, kind)
    data = {k: getattr(target, k) for k in NAME_FIELDS}
    for key in STUDENT_FIELDS if kind == "student" else STAFF_FIELDS:
        value = getattr(profile, key, None) if profile else None
        data[key] = value.isoformat() if isinstance(value, date) else (value or "")
    return data


def fingerprint(target, kind):
    profile = profile_for(target, kind)
    photo = bytes(profile.photo) if profile else b""
    value = [values_for(target, kind, profile), hashlib.sha256(photo).hexdigest()]
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class BiodataForm(forms.Form):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    birth_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    gender = forms.ChoiceField(required=False, choices=GENDER)
    address = forms.CharField(required=False, max_length=500, widget=forms.Textarea(attrs={"rows": 2}))
    photo = forms.FileField(required=False, help_text="JPEG or PNG, up to 2 MB. Leave blank to keep the current photo.")

    def __init__(self, *args, kind, target, request_mode=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.kind, self.target = kind, target
        if kind == "student":
            self.fields["admission_date"] = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
            self.fields["previous_school"] = forms.CharField(required=False, max_length=200)
        else:
            if not request_mode:
                self.fields["staff_number"] = forms.CharField(max_length=80, label="Staff ID")
            for key, length in [("phone", 30), ("department", 120), ("job_title", 120),
                                ("emergency_name", 200), ("emergency_relationship", 80), ("emergency_phone", 30)]:
                self.fields[key] = forms.CharField(required=False, max_length=length)
            self.fields["email"] = forms.EmailField(required=False)
            self.fields["qualifications"] = forms.CharField(required=False, max_length=1000, widget=forms.Textarea(attrs={"rows": 2}))
            self.fields["employment_date"] = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
        if request_mode:
            self.fields["reason"] = forms.CharField(max_length=500, widget=forms.Textarea(attrs={"rows": 2}))
            self.fields["other_changes"] = forms.CharField(required=False, max_length=500,
                label="Other changes for office review", widget=forms.Textarea(attrs={"rows": 2}))

    def clean_photo(self):
        upload = self.cleaned_data.get("photo")
        return image_bytes(upload, (640, 640)) if upload else None

    def clean_birth_date(self):
        value = self.cleaned_data.get("birth_date")
        if value and value >= timezone.localdate():
            raise forms.ValidationError("Enter a past date of birth.")
        return value

    def clean_staff_number(self):
        value = self.cleaned_data.get("staff_number")
        if value and StaffProfile.objects.filter(staff_number__iexact=value).exclude(staff=self.target).exists():
            raise forms.ValidationError("This staff ID is already in use.")
        return value

    def clean(self):
        data = super().clean()
        for key in ("phone", "emergency_phone"):
            if data.get(key):
                try:
                    phone(data[key])
                except ValidationError as exc:
                    self.add_error(key, exc)
        return data


def form_data(cleaned):
    return {k: v.isoformat() if isinstance(v, date) else (v or "") for k, v in cleaned.items()
            if k not in ("photo", "reason", "other_changes")}


@transaction.atomic
def apply_values(actor, target, kind, data, photo=None):
    require_manager(actor, kind)
    allowed = set(NAME_FIELDS + (STUDENT_FIELDS if kind == "student" else STAFF_FIELDS))
    if set(data) - allowed:
        raise ValidationError("Unexpected biodata fields.")
    for key in NAME_FIELDS:
        if key in data:
            setattr(target, key, data[key])
    target.save(update_fields=list(NAME_FIELDS))
    if kind == "student":
        profile, _ = StudentProfile.objects.get_or_create(student=target)
        fields = STUDENT_FIELDS
    else:
        profile = StaffProfile.objects.filter(staff=target).first()
        if not profile:
            profile = StaffProfile(staff=target, staff_number=data.get("staff_number", ""))
        fields = STAFF_FIELDS
    for key in fields:
        if key in data:
            value = data[key]
            setattr(profile, key, (date.fromisoformat(value) if value else None) if key.endswith("_date") else value)
    if photo:
        profile.photo = photo
    profile.updated_by = actor
    profile.save()
    AuditEvent.objects.create(actor=actor, target=target, action=f"{kind.title()} biodata updated")


@transaction.atomic
def review(actor, request_id, approve, note, other_confirmed=False):
    item = BiodataRequest.objects.select_for_update().get(pk=request_id)
    require_manager(actor, item.kind)
    if item.status != BiodataRequest.Status.PENDING or not note.strip():
        raise ValidationError("A pending request and review note are required.")
    if approve:
        if not accounts(item.kind).filter(pk=item.target_id).exists():
            raise ValidationError("The target account is no longer active in this category.")
        if not may_request(item.requester, item.target, item.kind):
            raise ValidationError("The requester no longer has access to this profile. Reject this request.")
        if fingerprint(item.target, item.kind) != item.base_hash:
            raise ValidationError("The profile changed. Reject this request and ask for a new one.")
        if item.changes.get("other_changes") and not other_confirmed:
            raise ValidationError("Confirm that the other changes were handled in the profile office screens.")
        data = {k: v for k, v in item.changes.items() if k != "other_changes"}
        if data or item.photo:
            apply_values(actor, item.target, item.kind, data, bytes(item.photo) if item.photo else None)
    item.status = BiodataRequest.Status.APPROVED if approve else BiodataRequest.Status.REJECTED
    item.reviewer, item.reviewed, item.review_note = actor, timezone.now(), note[:500]
    item.save(update_fields=["status", "reviewer", "reviewed", "review_note"])
    AuditEvent.objects.create(actor=actor, target=item.target, action=f"Biodata request {item.pk} {item.status}")
