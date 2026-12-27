from django import forms

from .models import Account, Role, Section, Term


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
