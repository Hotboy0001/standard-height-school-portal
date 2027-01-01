from pathlib import Path

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.core.paginator import Paginator
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .learning_views import academic
from .models import AuditEvent, Offering, SchemeReference, Syllabus


class PublishReferenceForm(forms.Form):
    offering = forms.ModelChoiceField(queryset=Offering.objects.none())
    confirmed = forms.BooleanField(label="I verified the subject, class and term match this offering.")

    def __init__(self, *args, reference, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["offering"].queryset = Offering.objects.filter(
            section__level__iexact=reference.level).select_related("section", "subject", "term")

    def clean_offering(self):
        offering = self.cleaned_data["offering"]
        if Syllabus.objects.filter(offering=offering).exists():
            raise forms.ValidationError("This offering already has a published syllabus. It will not be replaced.")
        return offering


@never_cache
@login_required
def index(request):
    academic(request.user)
    level = request.GET.get("level", "").upper()
    query = request.GET.get("q", "").strip()[:100]
    references = SchemeReference.objects.all()
    if level in {"JSS1", "JSS2", "JSS3", "SS1", "SS2", "SS3"}:
        references = references.filter(level=level)
    if query:
        references = references.filter(subject__icontains=query)
    page = Paginator(references, 40).get_page(request.GET.get("page"))
    return render(request, "learning/reference_index.html", {"page": page, "level": level, "q": query,
                  "levels": ["JSS1", "JSS2", "JSS3", "SS1", "SS2", "SS3"]})


@never_cache
@login_required
def preview(request, pk):
    academic(request.user)
    reference = get_object_or_404(SchemeReference, pk=pk)
    return FileResponse(reference.file.open("rb"), content_type="application/pdf",
                        as_attachment=False, filename=Path(reference.file.name).name)


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def publish(request, pk):
    academic(request.user)
    reference = get_object_or_404(SchemeReference, pk=pk)
    form = PublishReferenceForm(request.POST if request.method == "POST" else None, reference=reference)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            offering = Offering.objects.select_for_update().get(pk=form.cleaned_data["offering"].pk)
            if Syllabus.objects.filter(offering=offering).exists():
                form.add_error("offering", "This offering already has a published syllabus.")
            else:
                syllabus = Syllabus(offering=offering, publisher=request.user)
                with reference.file.open("rb") as source:
                    syllabus.file.save(f"scheme-reference-{reference.pk}.pdf", ContentFile(source.read()), save=True)
                AuditEvent.objects.create(actor=request.user, target=request.user,
                                          action=f"Scheme reference {reference.pk} published to offering {offering.pk}")
                messages.success(request, "Scheme published to the selected offering.")
                return redirect("scheme-references")
    return render(request, "learning/reference_publish.html", {"reference": reference, "form": form})
