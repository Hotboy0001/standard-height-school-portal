from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from .models import (Account, CheckIn, Enrollment, FeeEntry, FeeExtension, Offering, ReportHold,
                     Role, ScheduleSlot, Section, Subject, Term, WeeklyProgress)
from .operations import apply_hold, balance_for, release_hold, school_today
from .reports import class_data, fingerprint, publish


class OperationsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.term = Term.objects.create(name="Term 2", current=True, fee_deadline=school_today()-timedelta(days=1))
        cls.section = Section.objects.create(level="P4", stream="GENERAL")
        cls.student = Account.objects.create(username="student", role=Role.STUDENT)
        cls.other = Account.objects.create(username="other", role=Role.STUDENT)
        cls.teacher = Account.objects.create(username="teacher", role=Role.TEACHER)
        cls.finance = Account.objects.create(username="finance", role=Role.FINANCE)
        cls.principal = Account.objects.create(username="principal", role=Role.PRINCIPAL)
        cls.academic = Account.objects.create(username="academic", role=Role.ACADEMIC)
        Enrollment.objects.create(student=cls.student, term=cls.term, section=cls.section)
        cls.offering = Offering.objects.create(section=cls.section, term=cls.term, subject=Subject.objects.create(name="Math"))
        cls.offering.teachers.add(cls.teacher)

    def test_hold_is_term_scoped_and_requires_manual_release(self):
        FeeEntry.objects.create(student=self.student, term=self.term, kind="charge", amount=10000,
                                description="Tuition", actor=self.finance)
        hold = apply_hold(self.finance, self.student, self.term, "Overdue")
        release = publish(self.principal, self.section, self.term, fingerprint(class_data(self.section, self.term)))
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(f"/portal/reports/{release.pk}/").status_code, 403)
        FeeEntry.objects.create(student=self.student, term=self.term, kind="payment", amount=10000,
                                description="Payment", actor=self.finance)
        self.assertEqual(balance_for(self.student, self.term), 0)
        FeeExtension.objects.create(student=self.student, term=self.term, deadline=school_today()+timedelta(days=5), actor=self.finance)
        self.assertEqual(self.client.get(f"/portal/reports/{release.pk}/").status_code, 403)
        self.assertEqual(self.client.get("/portal/fees/").status_code, 200)
        release_hold(self.finance, hold)
        self.assertEqual(self.client.get(f"/portal/reports/{release.pk}/").status_code, 200)

    def test_finance_and_progress_permissions(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get("/portal/finance/").status_code, 403)
        path = f"/portal/progress/{self.offering.pk}/"
        self.assertEqual(self.client.post(path, {"week": "2026-12-21", "update": "Fractions"}).status_code, 302)
        self.assertEqual(WeeklyProgress.objects.count(), 1)
        self.client.force_login(self.student)
        self.assertContains(self.client.get("/portal/academics/"), "Fractions")
        self.assertEqual(self.client.post(path, {}).status_code, 403)
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get("/portal/academics/"), "Fractions")

    def test_checkin_cutoff_and_duplicate(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        self.client.force_login(self.teacher)
        with patch("portal.operations_views.timezone.now", return_value=datetime(2026, 12, 22, 8, 0, tzinfo=ZoneInfo("Africa/Lagos"))):
            self.client.post("/portal/check-in/")
            self.client.post("/portal/check-in/")
        self.assertEqual(CheckIn.objects.count(), 1)
        self.assertTrue(CheckIn.objects.get().late)
        self.assertEqual(self.client.get("/portal/attendance/").status_code, 403)
