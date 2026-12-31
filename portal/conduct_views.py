from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache

from .conduct import SCALE, TRAITS, check_teacher, latest_for, reissue_conduct, save_draft
from .models import Enrollment, TermConduct


class ConductForm(forms.Form):
    revision = forms.IntegerField(widget=forms.HiddenInput)
    snapshot = forms.IntegerField(required=False, widget=forms.HiddenInput)
    comment = forms.CharField(required=False, max_length=1500, widget=forms.Textarea)
    reason = forms.CharField(required=False, max_length=300, label="Correction reason")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for key, label in TRAITS:
            self.fields[key] = forms.ChoiceField(label=label, required=False,
                choices=[("", "Select rating")] + [(n, f"{n} · {name}") for n, name in SCALE.items()])


@never_cache
@login_required
def edit(request, enrollment_pk):
    enrollment = get_object_or_404(Enrollment.objects.select_related("student", "section", "term"), pk=enrollment_pk)
    check_teacher(request.user, enrollment)
    record = TermConduct.objects.filter(enrollment=enrollment).first()
    latest = latest_for(enrollment)
    published = latest.result.get("conduct") if latest else None
    ratings = published["ratings"] if published else record.ratings if record else {}
    initial = {**ratings, "comment": published["comment"] if published else record.comment if record else "",
               "revision": record.revision if record else 0, "snapshot": latest.pk if published else None}
    form = ConductForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        values = {key: int(data[key]) for key, _ in TRAITS if data[key]}
        try:
            if published:
                reissue_conduct(request.user, enrollment, values, data["comment"], data["revision"],
                                data["snapshot"], data["reason"])
            else:
                if data["snapshot"]:
                    raise ValidationError("The report changed. Reload before saving.")
                save_draft(request.user, enrollment, values, data["comment"], data["revision"])
            messages.success(request, "Conduct reissued." if published else "Conduct draft saved.")
            return redirect("teacher-reports")
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, "conduct/edit.html", {"form": form, "enrollment": enrollment, "published": bool(published)})
