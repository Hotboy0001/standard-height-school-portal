from django import forms
from django.contrib.auth.forms import AuthenticationForm

from .models import Account, Role, Section, Term


SIGNIN_ROLE_HINTS = {
    "admin": {"label": "Admin", "placeholder": "Staff username",
              "help": "Use the staff username issued by the school office."},
    "teacher": {"label": "Teacher", "placeholder": "Teacher username",
                "help": "Use your teaching staff username."},
    "student": {"label": "Student", "placeholder": "Student registration number",
                "help": "Use your student registration number."},
    "parent": {"label": "Parent", "placeholder": "Guardian username",
               "help": "Use the guardian username issued by the registrar."},
    "bursar": {"label": "Bursar", "placeholder": "Finance username",
               "help": "Use your finance staff username."},
}


class PortalSignInForm(AuthenticationForm):
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "The sign-in details were not accepted. Check your username and password and try again.",
    }

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        identifier = self.fields["username"]
        identifier.label = "Registration number or username"
        identifier.help_text = "Use the registration number or username issued by the school."
        identifier.widget.attrs.update({
            "autocapitalize": "none",
            "spellcheck": "false",
            "placeholder": "Registration number or username",
        })
        identifier.widget.attrs.pop("autofocus", None)


class RegistrationForm(forms.ModelForm):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    staff_username = forms.SlugField(required=False, max_length=100, label="Staff username",
                                    help_text="For teachers only. Students receive a permanent registration number.")
    entry_section = forms.ModelChoiceField(queryset=Section.objects.all(), required=False, label="Student entry class")
    entry_term = forms.ModelChoiceField(queryset=Term.objects.all(), required=False, label="Student entry term")
    role = forms.ChoiceField(choices=[(Role.STUDENT, "Student"), (Role.TEACHER, "Teacher")])

    class Meta:
        model = Account
        fields = ["first_name", "last_name", "role"]

    def clean(self):
        values = super().clean()
        if values.get("role") == Role.STUDENT:
            for field in ["entry_section", "entry_term"]:
                if not values.get(field):
                    self.add_error(field, "Select a value for the new enrollment.")
        elif values.get("role") == Role.TEACHER:
            username = values.get("staff_username")
            if not username:
                self.add_error("staff_username", "Enter a staff username.")
            elif Account.objects.filter(username__iexact=username).exists():
                self.add_error("staff_username", "Choose a different username.")
        return values


class CodeForm(forms.Form):
    identifier = forms.CharField(max_length=150, label="Registration number or staff username")
    code = forms.CharField(max_length=100, label="Single-use code", widget=forms.PasswordInput)
