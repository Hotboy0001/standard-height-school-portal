from datetime import time
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .models import (Account, AuditEvent, CheckIn, Enrollment, FeeEntry, FeeExtension, Offering,
                     ReportHold, Role, ScheduleSlot, Syllabus, Term, WeeklyProgress)
from .operations import apply_hold, balance_for, deadline_for, release_hold, school_today


class FinanceForm(forms.Form):
    submission_key = forms.UUIDField(required=False, initial=uuid4, widget=forms.HiddenInput)
    student = forms.ModelChoiceField(queryset=Account.objects.filter(role=Role.STUDENT, is_active=True))
    term = forms.ModelChoiceField(queryset=Term.objects.all())
    action = forms.ChoiceField(choices=[("charge", "Charge"), ("payment", "Payment"),
        ("adjustment", "Adjustment"), ("extension", "Approve extension"), ("hold", "Apply hold")])
    amount = forms.DecimalField(required=False, max_digits=14, decimal_places=2)
    deadline = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    description = forms.CharField(max_length=200)
    payment_method = forms.ChoiceField(required=False, choices=[("", "Select for payments")] + list(FeeEntry.Method.choices))
    payment_reference = forms.CharField(required=False, max_length=100, help_text="Bank or payment reference, if available.")

    def clean(self):
        data = super().clean()
        action = data.get("action")
        if data.get("student") and data.get("term") and not Enrollment.objects.filter(
                student=data["student"], term=data["term"]).exists():
            self.add_error("student", "This student has no enrollment for the selected term.")
        if action in ["charge", "payment", "adjustment"]:
            amount = data.get("amount")
            if not amount or (action != "adjustment" and amount < 0):
                self.add_error("amount", "Enter a positive amount, or a signed adjustment.")
        if action == "extension" and not data.get("deadline"):
            self.add_error("deadline", "Enter the approved deadline.")
        if action == "payment":
            if not data.get("payment_method"):
                self.add_error("payment_method", "Choose the payment method.")
            if not data.get("submission_key"):
                self.add_error(None, "Reload the form before recording a payment.")
        return data


def finance_access(user):
    return user.is_active and (user.is_superuser or user.role == Role.FINANCE)


@never_cache
@login_required
def finance(request):
    if not finance_access(request.user):
        raise PermissionDenied
    form = FinanceForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        student, term, action = data["student"], data["term"], data["action"]
        try:
            with transaction.atomic():
                if action == "hold":
                    apply_hold(request.user, student, term, data["description"])
                elif action == "extension":
                    FeeExtension.objects.create(student=student, term=term, deadline=data["deadline"], actor=request.user)
                    AuditEvent.objects.create(actor=request.user, target=student, action=f"Extended term {term.pk} deadline")
                elif action == "payment":
                    from .receipts import record_payment
                    record_payment(request.user, student, term, int(data["amount"] * 100), data["description"],
                                   data["payment_method"], data["payment_reference"], data["submission_key"])
                else:
                    FeeEntry.objects.create(student=student, term=term, kind=action,
                        amount=int(data["amount"] * 100), description=data["description"], actor=request.user)
                    AuditEvent.objects.create(actor=request.user, target=student, action=f"Fee {action} term {term.pk}")
            messages.success(request, "Finance record saved.")
            return redirect("finance")
        except ValidationError as error:
            form.add_error(None, error)
    holds = ReportHold.objects.filter(released__isnull=True).select_related("student", "term")
    from django.db.models import Prefetch
    from .models import FeeReceipt
    entries = list(FeeEntry.objects.select_related("student", "term").prefetch_related(
        Prefetch("receipts", queryset=FeeReceipt.objects.filter(voided__isnull=True).only("pk", "number", "payment_id"),
                 to_attr="active_receipts")).order_by("-created")[:100])
    for entry in entries:
        entry.amount_display = naira(entry.amount)
        entry.receipt = entry.active_receipts[0] if entry.active_receipts else None
    totals = {row["kind"]: row["total"] for row in FeeEntry.objects.values("kind").annotate(total=Sum("amount"))}
    outstanding = totals.get("charge", 0) - totals.get("payment", 0) + totals.get("adjustment", 0)
    return render(request, "operations/finance.html", {"form": form, "holds": holds, "entries": entries,
        "charged": naira(totals.get("charge", 0)), "paid": naira(totals.get("payment", 0)),
        "outstanding": naira(outstanding)})


@login_required
@require_POST
def unlock(request, pk):
    if not finance_access(request.user):
        raise PermissionDenied
    hold = get_object_or_404(ReportHold, pk=pk)
    release_hold(request.user, hold)
    messages.success(request, "Hold released.")
    return redirect("finance")


@never_cache
@login_required
def my_fees(request):
    if request.user.role != Role.STUDENT:
        raise PermissionDenied
    rows = []
    for term in Term.objects.filter(enrollment__student=request.user).distinct():
        balance = balance_for(request.user, term)
        deadline = deadline_for(request.user, term)
        hold = ReportHold.objects.filter(student=request.user, term=term, released__isnull=True).exists()
        rows.append({"term": term, "balance": naira(balance), "deadline": deadline, "hold": hold,
                     "overdue": bool(deadline and school_today() > deadline and balance > 0),
                     "entries": [(e, naira(e.amount)) for e in FeeEntry.objects.filter(student=request.user, term=term).order_by("created")]})
    return render(request, "operations/fees.html", {"rows": rows})


def naira(kobo):
    return f"₦{Decimal(kobo) / 100:,.2f}"


def visible_offerings(user):
    if user.role == Role.STUDENT:
        pairs = Enrollment.objects.filter(student=user, term__current=True)
        return Offering.objects.filter(term__current=True, section_id__in=pairs.values("section_id"))
    if user.role == Role.TEACHER:
        return Offering.objects.filter(term__current=True, teachers=user)
    if user.is_superuser or user.role == Role.ACADEMIC:
        return Offering.objects.filter(term__current=True)
    return Offering.objects.none()


@never_cache
@login_required
def academics(request):
    from .models import SchemeWeek
    offerings = visible_offerings(request.user)
    slots = ScheduleSlot.objects.filter(offering__in=offerings).select_related("offering__subject", "offering__section").order_by("weekday", "start")
    syllabuses = Syllabus.objects.filter(offering__in=offerings).select_related("offering__subject", "offering__section")
    progress = WeeklyProgress.objects.filter(offering__in=offerings).select_related("offering__subject", "offering__section").order_by("-week")
    return render(request, "operations/academics.html", {"slots": slots, "syllabuses": syllabuses,
        "progress": progress, "offerings": offerings.select_related("subject", "section"),
        "schemes": SchemeWeek.objects.filter(offering__in=offerings, published__isnull=False).select_related("offering__subject", "offering__section")})


@never_cache
@login_required
def syllabus_file(request, pk):
    syllabus = get_object_or_404(Syllabus, pk=pk, offering__in=visible_offerings(request.user))
    return FileResponse(syllabus.file.open("rb"), content_type="application/pdf", as_attachment=True,
                        filename=Path(syllabus.file.name).name)


class ProgressForm(forms.Form):
    week = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    update = forms.CharField(max_length=2000, widget=forms.Textarea)

    def clean_week(self):
        week = self.cleaned_data["week"]
        if week.weekday() != 0:
            raise ValidationError("Choose the Monday of the school week.")
        return week


@never_cache
@login_required
def progress_edit(request, pk):
    if request.user.role != Role.TEACHER:
        raise PermissionDenied
    offering = get_object_or_404(visible_offerings(request.user), pk=pk)
    form = ProgressForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        WeeklyProgress.objects.update_or_create(offering=offering, week=form.cleaned_data["week"],
            defaults={"update": form.cleaned_data["update"], "author": request.user})
        AuditEvent.objects.create(actor=request.user, target=request.user, action=f"Progress saved offering {offering.pk}")
        messages.success(request, "Weekly progress saved.")
        return redirect("academics")
    return render(request, "operations/progress.html", {"form": form, "offering": offering})


@never_cache
@login_required
def checkin(request):
    if request.user.role != Role.TEACHER:
        raise PermissionDenied
    now = timezone.now()
    local = timezone.localtime(now, ZoneInfo("Africa/Lagos"))
    record = CheckIn.objects.filter(teacher=request.user, date=local.date()).first()
    if request.method == "POST" and not record:
        record, created = CheckIn.objects.get_or_create(teacher=request.user, date=local.date(),
            defaults={"time": now, "late": local.time() >= time(8)})
        if created:
            AuditEvent.objects.create(actor=request.user, target=request.user, action="Teacher checked in")
        template = "operations/checkin_status.html" if request.headers.get("HX-Request") == "true" else "operations/checkin.html"
        return render(request, template, {"record": record})
    return render(request, "operations/checkin.html", {"record": record})


@never_cache
@login_required
def attendance(request):
    if not (request.user.is_superuser or request.user.role == Role.OPERATIONS):
        raise PermissionDenied
    records = CheckIn.objects.filter(date=school_today()).select_related("teacher").order_by("-time")
    return render(request, "operations/attendance.html", {"records": records, "today": school_today()})
