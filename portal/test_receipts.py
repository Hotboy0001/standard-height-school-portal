from datetime import timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import receipts
from .models import Account, Enrollment, FeeEntry, FeeReceipt, GuardianLink, PaymentCorrection, Role, Section, Term


class FeeReceiptTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        def user(name, role):
            return Account.objects.create_user(username=name, first_name=name, role=role)
        cls.finance = user("finance", Role.FINANCE)
        cls.superuser = Account.objects.create_superuser(username="super", password="Long-test-password-123!")
        cls.student = user("student", Role.STUDENT)
        cls.other = user("other", Role.STUDENT)
        cls.parent = user("parent", Role.GUARDIAN)
        cls.teacher = user("teacher", Role.TEACHER)
        cls.link = GuardianLink.objects.create(guardian=cls.parent, student=cls.student, verified_by=cls.finance)
        cls.term = Term.objects.create(name="Term 1", current=True)
        cls.section = Section.objects.create(level="ss1", stream="science")
        for student in (cls.student, cls.other):
            Enrollment.objects.create(student=student, term=cls.term, section=cls.section)
        FeeEntry.objects.create(student=cls.student, term=cls.term, kind="charge", amount=100000,
                                description="Tuition", actor=cls.finance)
        FeeEntry.objects.create(student=cls.student, term=cls.term, kind="adjustment", amount=5000,
                                description="Adjustment", actor=cls.finance)

    def pay(self, token=None):
        return receipts.record_payment(self.finance, self.student, self.term, 30000, "Tuition payment",
                                       "transfer", "BANK-123", token or uuid4())

    def test_payment_snapshot_and_idempotency(self):
        token = uuid4()
        payment = self.pay(token)
        receipt = payment.active_receipt
        self.assertEqual(receipt.snapshot["balance"], 75000)
        self.assertEqual(receipt.snapshot["amount"], 30000)
        self.assertEqual(self.pay(token).pk, payment.pk)
        self.assertEqual(FeeReceipt.objects.count(), 1)
        self.pay()
        receipt.refresh_from_db()
        self.assertEqual(receipt.snapshot["balance"], 75000)
        with self.assertRaises(ValidationError):
            receipts.record_payment(self.finance, self.other, self.term, 30000, "Tuition payment", "transfer", "BANK-123", token)

    def test_permissions_and_print_formats(self):
        receipt = self.pay().active_receipt
        for actor in (self.finance, self.superuser, self.student, self.parent):
            self.client.force_login(actor)
            self.assertEqual(self.client.get(reverse("fee-receipt", args=[receipt.pk])).status_code, 200)
            for paper in ("a4", "thermal"):
                response = self.client.get(reverse("fee-receipt-pdf", args=[receipt.pk, paper]))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], "application/pdf")
                self.assertTrue(response.content.startswith(b"%PDF"))
                self.assertIn("no-store", response["Cache-Control"])
        for actor in (self.other, self.teacher):
            self.client.force_login(actor)
            for name, args in [("fee-receipt", [receipt.pk]), ("fee-receipt-logo", [receipt.pk]),
                               ("fee-receipt-pdf", [receipt.pk, "a4"])]:
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 404)
        self.link.revoked_at = timezone.now()
        self.link.save()
        self.client.force_login(self.parent)
        self.assertEqual(self.client.get(reverse("fee-receipt", args=[receipt.pk])).status_code, 404)

    def test_correction_preserves_original_and_requires_finance(self):
        payment = self.pay()
        original = payment.active_receipt
        with self.assertRaises(PermissionDenied):
            receipts.correct(self.student, original.pk, "cash", "", "Wrong method")
        with self.assertRaises(ValidationError):
            receipts.correct(self.finance, original.pk, "cash", "", " ")
        replacement = receipts.correct(self.superuser, original.pk, "cash", "CASH-1", "Method corrected")
        original.refresh_from_db()
        self.assertIsNotNone(original.voided)
        self.assertEqual(original.void_reason, "Method corrected")
        self.assertEqual(replacement.replaces_id, original.pk)
        self.assertNotEqual(replacement.number, original.number)
        self.assertEqual(replacement.snapshot["balance"], original.snapshot["balance"])
        self.assertEqual(payment.receipts.count(), 2)
        with self.assertRaises(ValidationError):
            receipts.correct(self.finance, original.pk, "cash", "", "Again")

    def test_historical_verification(self):
        payment = FeeEntry.objects.create(student=self.student, term=self.term, kind="payment", amount=10000,
                                          description="Old payment", actor=self.finance)
        day = timezone.localdate() - timedelta(days=1)
        with self.assertRaises(ValidationError):
            receipts.issue_historical(self.finance, payment.pk, day, "cash", "", 95000, False)
        receipt = receipts.issue_historical(self.finance, payment.pk, day, "cash", "", 95000, True)
        self.assertEqual(receipt.snapshot["date"], day.isoformat())
        with self.assertRaises(ValidationError):
            receipts.issue_historical(self.finance, payment.pk, day, "cash", "", 95000, True)

    def test_amount_correction_requires_confirmation_and_audits_ledger(self):
        payment = self.pay()
        original = payment.active_receipt
        with self.assertRaises(ValidationError):
            receipts.correct(self.finance, original.pk, "cash", "", "Wrong amount", amount=20000, balance=85000)
        replacement = receipts.correct(self.finance, original.pk, "cash", "", "Wrong amount", amount=20000,
                                       balance=85000, confirm_amount_change=True)
        payment.refresh_from_db()
        original.refresh_from_db()
        self.assertEqual(payment.amount, 20000)
        self.assertEqual(original.snapshot["amount"], 30000)
        self.assertEqual(replacement.snapshot["balance"], 85000)
        revision = PaymentCorrection.objects.get(receipt=replacement)
        self.assertEqual(revision.before["amount"], 30000)
        self.assertEqual(revision.after["amount"], 20000)

    def test_finance_form_issues_receipt_and_blocks_replay(self):
        self.client.force_login(self.finance)
        data = {"student": self.student.pk, "term": self.term.pk, "action": "payment", "amount": "300.00",
                "description": "Tuition payment", "payment_method": "cash", "submission_key": str(uuid4())}
        for _ in range(2):
            self.assertEqual(self.client.post(reverse("finance"), data).status_code, 302)
        self.assertEqual(FeeEntry.objects.filter(kind="payment").count(), 1)
        self.assertEqual(FeeReceipt.objects.count(), 1)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse("fee-receipts")).status_code, 403)
