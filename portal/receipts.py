from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import AuditEvent, Enrollment, FeeEntry, FeeReceipt, PaymentCorrection, Role
from .operations import balance_for, school_today
from .presentation import logo_bytes


def can_manage(user):
    return user.is_authenticated and user.is_active and (user.is_superuser or user.role == Role.FINANCE)


def require_finance(user):
    if not can_manage(user):
        raise PermissionDenied


def snapshot(payment, balance, paid_on, method, reference):
    enrollment = Enrollment.objects.select_related("section").filter(student=payment.student, term=payment.term).first()
    if not enrollment:
        raise ValidationError("The student has no enrollment for this term.")
    return {"student": payment.student.get_full_name() or payment.student.username,
            "registration": payment.student.username, "class": str(enrollment.section), "term": str(payment.term),
            "date": paid_on.isoformat(), "amount": payment.amount, "balance": balance,
            "method": method, "reference": reference or f"Payment #{payment.pk}", "description": payment.description}


def validate_payment(payment, method):
    if payment.kind != FeeEntry.Kind.PAYMENT or payment.amount <= 0:
        raise ValidationError("Choose a positive payment entry.")
    if method not in FeeEntry.Method.values:
        raise ValidationError("Choose a payment method.")


def create_receipt(actor, payment, balance, paid_on, method, reference, previous=None, logo=None):
    data = snapshot(payment, balance, paid_on, method, reference)
    receipt = FeeReceipt.objects.create(payment=payment, snapshot=data, logo=logo or logo_bytes(),
                                       issued_by=actor, replaces=previous)
    AuditEvent.objects.create(actor=actor, target=payment.student, action=f"Receipt {receipt.number} issued")
    return receipt


@transaction.atomic
def record_payment(actor, student, term, amount, description, method, reference, submission_key):
    require_finance(actor)
    if amount <= 0 or not submission_key or not Enrollment.objects.filter(student=student, term=term).exists():
        raise ValidationError("Enter a positive payment for an enrolled student.")
    if method not in FeeEntry.Method.values:
        raise ValidationError("Choose a payment method.")
    payment, created = FeeEntry.objects.get_or_create(submission_key=submission_key, defaults={
        "student": student, "term": term, "kind": FeeEntry.Kind.PAYMENT, "amount": amount,
        "description": description, "actor": actor, "paid_on": school_today(),
        "payment_method": method, "payment_reference": reference})
    if not created:
        if (payment.student_id, payment.term_id, payment.amount, payment.payment_method, payment.payment_reference,
                payment.description, payment.actor_id) != (student.pk, term.pk, amount, method, reference, description, actor.pk):
            raise ValidationError("This submission was already used. Reload the finance form.")
        return payment
    create_receipt(actor, payment, balance_for(student, term), payment.paid_on, method, reference)
    AuditEvent.objects.create(actor=actor, target=student, action=f"Fee payment term {term.pk}")
    return payment


@transaction.atomic
def issue_historical(actor, payment_id, paid_on, method, reference, balance, verified):
    require_finance(actor)
    payment = FeeEntry.objects.select_for_update().select_related("student", "term").get(pk=payment_id)
    validate_payment(payment, method)
    if not verified or not paid_on or paid_on > school_today() or balance is None:
        raise ValidationError("Verify the payment date and balance before issuing.")
    if payment.receipts.exists():
        raise ValidationError("This payment already has a receipt. Use the correction workflow.")
    return create_receipt(actor, payment, balance, paid_on, method, reference)


@transaction.atomic
def correct(actor, receipt_id, method, reference, reason, *, amount=None, paid_on=None, balance=None,
            confirm_amount_change=False):
    require_finance(actor)
    receipt = FeeReceipt.objects.select_for_update().select_related("payment__student", "payment__term").get(pk=receipt_id)
    validate_payment(receipt.payment, method)
    if receipt.voided or not reason.strip():
        raise ValidationError("An active receipt and correction reason are required.")
    payment = receipt.payment
    data = receipt.snapshot.copy()
    new_amount = payment.amount if amount is None else amount
    new_date = paid_on or date.fromisoformat(data["date"])
    new_balance = data["balance"] if balance is None else balance
    if new_amount <= 0 or new_date > school_today():
        raise ValidationError("Enter a positive payment amount and a valid payment date.")
    if new_amount != payment.amount and (not confirm_amount_change or balance is None):
        raise ValidationError("Confirm the ledger change and verified balance before replacing this receipt.")
    before = {"amount": payment.amount, "date": data["date"], "method": data["method"],
              "reference": data["reference"], "balance": data["balance"]}
    data.update(amount=new_amount, date=new_date.isoformat(), balance=new_balance, method=method,
                reference=reference or f"Payment #{receipt.payment_id}")
    payment.amount = new_amount
    payment.paid_on = new_date
    payment.payment_method = method
    payment.payment_reference = reference
    payment.save(update_fields=["amount", "paid_on", "payment_method", "payment_reference"])
    receipt.voided = timezone.now()
    receipt.voided_by = actor
    receipt.void_reason = reason.strip()[:300]
    receipt.save(update_fields=["voided", "voided_by", "void_reason"])
    replacement = FeeReceipt.objects.create(payment=receipt.payment, snapshot=data, logo=bytes(receipt.logo),
                                            issued_by=actor, replaces=receipt)
    PaymentCorrection.objects.create(payment=payment, receipt=replacement, actor=actor, before=before,
                                     after={k: data[k] for k in before}, reason=reason.strip()[:300])
    AuditEvent.objects.create(actor=actor, target=receipt.payment.student,
                              action=f"Receipt {receipt.number} voided; replaced by {replacement.number}")
    return replacement


def authorized(user, receipt):
    if not user.is_authenticated or not user.is_active:
        return False
    if can_manage(user):
        return True
    student = receipt.payment.student
    if user.role == Role.STUDENT:
        return user.pk == student.pk
    if user.role == Role.GUARDIAN:
        from .models import GuardianLink
        return GuardianLink.objects.filter(guardian=user, student=student, revoked_at__isnull=True).exists()
    return False
