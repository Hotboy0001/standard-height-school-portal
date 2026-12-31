from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from .models import (AuditEvent, Offering, Role, ScheduleSlot, SchemeWeek, Term, TimetableDraft, TimetablePeriod)
from .timetabling import generate, publish_draft, validate_slots


def academic(user):
    if not user.is_active or not (user.is_superuser or user.role == Role.ACADEMIC):
        raise PermissionDenied


class SchemeForm(forms.ModelForm):
    week = forms.IntegerField(min_value=1, max_value=53)

    class Meta:
        model = SchemeWeek
        fields = ["offering", "week", "topic", "objectives", "activities", "assessment"]


@never_cache
@login_required
def schemes(request):
    academic(request.user)
    return render(request, "learning/schemes.html", {"schemes": SchemeWeek.objects.select_related(
        "offering__section", "offering__term", "offering__subject")})


@never_cache
@login_required
def scheme_edit(request, pk=None):
    academic(request.user)
    item = get_object_or_404(SchemeWeek, pk=pk) if pk else None
    form = SchemeForm(request.POST if request.method == "POST" else None, instance=item)
    if item:
        form.fields["offering"].disabled = True
        form.fields["week"].disabled = True
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            item = form.save()
            if request.POST.get("action") == "publish":
                item.published_content = {key: getattr(item, key) for key in ("topic", "objectives", "activities", "assessment")}
                item.published = timezone.now()
                item.publisher = request.user
                item.save(update_fields=["published_content", "published", "publisher"])
            AuditEvent.objects.create(actor=request.user, target=request.user, action=f"Scheme week saved {item.pk}")
        return redirect("schemes")
    return render(request, "learning/scheme_form.html", {"form": form, "item": item})


class SlotForm(forms.Form):
    offering = forms.ModelChoiceField(queryset=Offering.objects.none())
    period = forms.ModelChoiceField(queryset=TimetablePeriod.objects.none())
    room = forms.CharField(max_length=80, required=False)
    revision = forms.IntegerField(widget=forms.HiddenInput)

    def __init__(self, *args, term, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["offering"].queryset = Offering.objects.filter(term=term).select_related("section", "subject")
        self.fields["period"].queryset = TimetablePeriod.objects.filter(term=term)


def get_draft(term, actor):
    draft, created = TimetableDraft.objects.get_or_create(term=term, defaults={"editor": actor})
    if created:
        periods = {(p.weekday, p.start, p.end): p.pk for p in TimetablePeriod.objects.filter(term=term)}
        slots = []
        for slot in ScheduleSlot.objects.filter(offering__term=term):
            period = periods.get((slot.weekday, slot.start, slot.end))
            if period:
                slots.append({"offering": slot.offering_id, "period": period, "room": slot.room})
        draft.slots = slots
        draft.save(update_fields=["slots", "updated"])
    return draft


@never_cache
@login_required
def timetable(request, term_pk):
    academic(request.user)
    term = get_object_or_404(Term, pk=term_pk)
    draft = get_draft(term, request.user)
    form = SlotForm(request.POST if request.method == "POST" else None, term=term,
                    initial={"revision": draft.revision})
    error = None
    if request.method == "POST":
        try:
            revision = int(request.POST.get("revision", ""))
            action = request.POST.get("action")
            if revision != draft.revision:
                raise ValidationError("The draft changed. Reload before editing.")
            if action == "publish":
                publish_draft(request.user, draft, revision)
                messages.success(request, "Timetable published.")
                return redirect("timetable", term_pk=term.pk)
            slots = list(draft.slots)
            if action == "add":
                if not form.is_valid():
                    raise ValidationError("Check the lesson fields.")
                slots.append({"offering": form.cleaned_data["offering"].pk, "period": form.cleaned_data["period"].pk,
                              "room": form.cleaned_data["room"]})
            elif action == "remove":
                index = int(request.POST.get("index", "-1"))
                if not 0 <= index < len(slots):
                    raise ValidationError("Unknown lesson.")
                slots.pop(index)
            elif action == "generate":
                slots, missing = generate(term)
                messages.info(request, f"Generated draft. {missing} lessons remain unscheduled.")
            else:
                raise ValidationError("Unknown action.")
            validate_slots(term, slots)
            with transaction.atomic():
                changed = TimetableDraft.objects.filter(pk=draft.pk, revision=revision).update(
                    slots=slots, revision=revision + 1, editor=request.user, published=None, updated=timezone.now())
                if not changed:
                    raise ValidationError("The draft changed. Reload before editing.")
                AuditEvent.objects.create(actor=request.user, target=request.user, action=f"Timetable draft saved term {term.pk}")
            return redirect("timetable", term_pk=term.pk)
        except (ValidationError, ValueError) as exc:
            error = "; ".join(exc.messages) if isinstance(exc, ValidationError) else "Invalid revision or lesson."
    offerings = {o.pk: o for o in Offering.objects.filter(term=term).select_related("section", "subject")}
    periods = {p.pk: p for p in TimetablePeriod.objects.filter(term=term)}
    rows = [{"index": i, "offering": offerings.get(s.get("offering")), "period": periods.get(s.get("period")),
             "room": s.get("room", "")} for i, s in enumerate(draft.slots)]
    return render(request, "learning/timetable.html", {"term": term, "draft": draft, "form": form,
        "rows": rows, "error": error, "has_periods": bool(periods)})


@never_cache
@login_required
def timetable_index(request):
    academic(request.user)
    return render(request, "learning/timetable_index.html", {"terms": Term.objects.order_by("-current", "-pk")})
