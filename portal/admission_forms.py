from django import forms
from django.utils import timezone

from .admission_models import AdmissionIntake
from .models import Account
from .admissions import STAFF_ROLES


class ApplicationForm(forms.Form):
    intake = forms.ModelChoiceField(queryset=AdmissionIntake.objects.none(), label="Entry class and term")
    first_name = forms.CharField(max_length=150, label="Student first name")
    last_name = forms.CharField(max_length=150, label="Student surname")
    birth_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    gender = forms.ChoiceField(choices=[("", "Select"), ("Female", "Female"), ("Male", "Male"),
                                       ("Other", "Other"), ("Not stated", "Prefer not to say")])
    previous_school = forms.CharField(max_length=160, required=False)
    guardian_name = forms.CharField(max_length=200)
    guardian_phone = forms.CharField(max_length=30)
    guardian_email = forms.EmailField(required=False)
    photo = forms.FileField(label="Passport photo", help_text="JPEG or PNG, up to 2 MB.")
    consent = forms.BooleanField(label="I am the parent or guardian, or am authorized to submit these details.")

    def __init__(self, *args, application=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.application = application
        self.fields["intake"].queryset = AdmissionIntake.objects.filter(accepting=True).select_related("section", "term")
        if application:
            self.fields["intake"].queryset = AdmissionIntake.objects.filter(pk=application.intake_id)
            self.fields["intake"].disabled = True
            self.fields["photo"].required = False
            self.fields.pop("consent")

    def clean_birth_date(self):
        value = self.cleaned_data["birth_date"]
        if value >= timezone.localdate():
            raise forms.ValidationError("Enter a past date of birth.")
        return value

    def clean_guardian_phone(self):
        value = self.cleaned_data["guardian_phone"].strip()
        if not all(c.isdigit() or c in "+ -()" for c in value) or not 7 <= sum(c.isdigit() for c in value) <= 16:
            raise forms.ValidationError("Enter a valid phone number.")
        return value

    def clean_photo(self):
        from .presentation import image_bytes
        photo = self.cleaned_data.get("photo")
        return image_bytes(photo, (640, 640)) if photo else None

    def details(self):
        keys = ("first_name", "last_name", "birth_date", "gender", "previous_school",
                "guardian_name", "guardian_phone", "guardian_email")
        return {key: str(self.cleaned_data[key]) for key in keys}


class StatusForm(forms.Form):
    reference = forms.CharField(max_length=32, label="Application reference")
    code = forms.CharField(max_length=100, label="Private access code", widget=forms.PasswordInput)


class DecisionForm(forms.Form):
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    action = forms.ChoiceField(choices=[("approve", "Approve"), ("reject", "Reject"), ("changes", "Request changes")])
    message = forms.CharField(max_length=1000, required=False, widget=forms.Textarea,
                              label="Message for the parent")


class ContactForm(forms.Form):
    channel = forms.ChoiceField(choices=[("phone", "Phone"), ("in person", "In person")])
    note = forms.CharField(max_length=500, required=False, widget=forms.Textarea, label="Staff note")


class AccessForm(forms.Form):
    account = forms.ModelChoiceField(queryset=Account.objects.filter(is_active=True, role__in=STAFF_ROLES).order_by("username"))
    active = forms.BooleanField(required=False, label="Grant access")


class IntakeForm(forms.ModelForm):
    class Meta:
        model = AdmissionIntake
        fields = ["section", "term", "accepting"]
