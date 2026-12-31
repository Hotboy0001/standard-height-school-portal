from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from . import receipts
from .models import FeeEntry, FeeReceipt
from .operations import school_today


def receipt_for(user, pk):
    receipt = get_object_or_404(FeeReceipt.objects.select_related("payment__student"), pk=pk)
    if not receipts.authorized(user, receipt):
        raise Http404
    return receipt


@never_cache
@login_required
def index(request):
    receipts.require_finance(request.user)
    query = request.GET.get("q", "").strip()[:100]
    payments = FeeEntry.objects.filter(kind=FeeEntry.Kind.PAYMENT).select_related("student", "term")
    if query:
        payments = payments.filter(Q(student__username__icontains=query) | Q(student__first_name__icontains=query) |
                                   Q(student__last_name__icontains=query))
    page = Paginator(payments.order_by("-created", "-pk"), 40).get_page(request.GET.get("page"))
    return render(request, "receipts/index.html", {"page": page, "q": query})


def context(receipt):
    data = receipt.snapshot.copy()
    data["method_label"] = dict(FeeEntry.Method.choices).get(data["method"], data["method"])
    data["amount_display"] = f"NGN {Decimal(data['amount']) / 100:,.2f}"
    data["balance_display"] = f"NGN {Decimal(data['balance']) / 100:,.2f}"
    return {"receipt": receipt, "data": data}


@never_cache
@login_required
def detail(request, pk):
    receipt = receipt_for(request.user, pk)
    return render(request, "receipts/detail.html", {**context(receipt), "can_correct": receipts.can_manage(request.user)})


@never_cache
@login_required
def logo(request, pk):
    receipt = receipt_for(request.user, pk)
    response = HttpResponse(bytes(receipt.logo), content_type="image/png")
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@login_required
def pdf(request, pk, paper):
    if paper not in ("a4", "thermal"):
        raise Http404
    receipt = receipt_for(request.user, pk)
    from .receipt_pdf import render_receipt
    response = HttpResponse(render_receipt(receipt, context(receipt)["data"], paper), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{receipt.number}-{paper}.pdf"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


class HistoricalForm(forms.Form):
    paid_on = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    method = forms.ChoiceField(choices=FeeEntry.Method.choices)
    reference = forms.CharField(max_length=100, required=False)
    balance = forms.DecimalField(max_digits=16, decimal_places=2, label="Verified balance after payment (NGN)")
    verified = forms.BooleanField(label="I verified the original payment date and balance.")

    def clean_paid_on(self):
        day = self.cleaned_data["paid_on"]
        if day > school_today():
            raise forms.ValidationError("The payment date cannot be in the future.")
        return day


@never_cache
@login_required
def historical(request, pk):
    receipts.require_finance(request.user)
    payment = get_object_or_404(FeeEntry, pk=pk, kind=FeeEntry.Kind.PAYMENT)
    if payment.receipts.exists():
        messages.info(request, "This payment already has a receipt.")
        return redirect("fee-receipt", pk=payment.active_receipt.pk) if payment.active_receipt else redirect("finance")
    initial = {"paid_on": payment.paid_on or timezone.localtime(payment.created).date(),
               "method": payment.payment_method, "reference": payment.payment_reference}
    form = HistoricalForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            receipt = receipts.issue_historical(request.user, pk, data["paid_on"], data["method"], data["reference"],
                                                int(data["balance"] * 100), data["verified"])
            return redirect("fee-receipt", pk=receipt.pk)
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, "receipts/form.html", {"title": f"Verify past payment #{payment.pk}", "form": form})


class CorrectionForm(forms.Form):
    amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"), label="Payment amount (NGN)")
    paid_on = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    balance = forms.DecimalField(max_digits=16, decimal_places=2, label="Verified balance after payment (NGN)")
    method = forms.ChoiceField(choices=FeeEntry.Method.choices)
    reference = forms.CharField(max_length=100, required=False)
    reason = forms.CharField(max_length=300, widget=forms.Textarea(attrs={"rows": 3}))
    confirm_amount_change = forms.BooleanField(required=False, label="Confirm any amount change to the payment ledger")

    def clean_paid_on(self):
        day = self.cleaned_data["paid_on"]
        if day > school_today():
            raise forms.ValidationError("The payment date cannot be in the future.")
        return day


@never_cache
@login_required
def correct(request, pk):
    receipts.require_finance(request.user)
    receipt = get_object_or_404(FeeReceipt, pk=pk)
    if receipt.voided:
        raise Http404
    form = CorrectionForm(request.POST if request.method == "POST" else None,
        initial={"method": receipt.snapshot["method"], "reference": receipt.snapshot["reference"],
                 "amount": Decimal(receipt.snapshot["amount"]) / 100, "paid_on": receipt.snapshot["date"],
                 "balance": Decimal(receipt.snapshot["balance"]) / 100})
    if request.method == "POST" and form.is_valid():
        try:
            data = form.cleaned_data
            replacement = receipts.correct(request.user, pk, data["method"], data["reference"], data["reason"],
                amount=int(data["amount"] * 100), paid_on=data["paid_on"], balance=int(data["balance"] * 100),
                confirm_amount_change=data["confirm_amount_change"])
            return redirect("fee-receipt", pk=replacement.pk)
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, "receipts/form.html", {"title": f"Void and replace {receipt.number}", "form": form,
        "note": "Verify the balance at the payment date. Changing the amount also corrects the ledger and requires confirmation. The original receipt is preserved."})
