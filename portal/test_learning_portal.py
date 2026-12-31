from datetime import time, timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import (Account, AttendanceEntry, Enrollment, FeeEntry, FeeExtension, GuardianLink, Offering,
                     ReportHold, Role, ScheduleSlot, SchemeWeek, Section, Subject, TeacherAvailability, Term,
                     TimetableDraft, TimetablePeriod, TimetablePublication)
from .operations import apply_hold, release_hold
from .test_reports import signed_release
from .timetabling import generate, publish_draft, validate_slots


class LearningPortalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.registrar = Account.objects.create_user("registrar", role=Role.REGISTRAR)
        cls.academic = Account.objects.create_user("academic", role=Role.ACADEMIC)
        cls.finance = Account.objects.create_user("finance", role=Role.FINANCE)
        cls.principal = Account.objects.create_user("principal", role=Role.PRINCIPAL)
        cls.teacher = Account.objects.create_user("teacher", role=Role.TEACHER)
        cls.parent = Account.objects.create_user("parent", password="Initial-Password-123", role=Role.GUARDIAN)
        cls.parent2 = Account.objects.create_user("parent2", role=Role.GUARDIAN)
        cls.student = Account.objects.create_user("student", role=Role.STUDENT)
        cls.sibling = Account.objects.create_user("sibling", role=Role.STUDENT)
        cls.other = Account.objects.create_user("other", role=Role.STUDENT)
        cls.term = Term.objects.create(name="Term 1", current=True, start_date=timezone.localdate()-timedelta(days=7),
                                       fee_deadline=timezone.localdate()-timedelta(days=1))
        cls.section = Section.objects.create(level="p4", stream="general")
        cls.section2 = Section.objects.create(level="ss3", stream="science")
        cls.enrollment = Enrollment.objects.create(student=cls.student, term=cls.term, section=cls.section)
        Enrollment.objects.create(student=cls.sibling, term=cls.term, section=cls.section)
        Enrollment.objects.create(student=cls.other, term=cls.term, section=cls.section2)
        cls.offering = Offering.objects.create(term=cls.term, section=cls.section, subject=Subject.objects.create(name="Math"))
        cls.offering.teachers.add(cls.teacher)
        cls.offering2 = Offering.objects.create(term=cls.term, section=cls.section2, subject=cls.offering.subject)
        cls.offering2.teachers.add(cls.teacher)
        cls.link = GuardianLink.objects.create(guardian=cls.parent, student=cls.student, verified_by=cls.registrar)
        GuardianLink.objects.create(guardian=cls.parent, student=cls.sibling, verified_by=cls.registrar)
        GuardianLink.objects.create(guardian=cls.parent2, student=cls.student, verified_by=cls.registrar)

    def test_children_isolation_and_revocation(self):
        self.client.force_login(self.parent)
        self.assertContains(self.client.get(reverse("parent-dashboard")), "student")
        for name in ["parent-child", "parent-fees", "parent-attendance", "parent-learning"]:
            self.assertEqual(self.client.get(reverse(name, args=[self.other.pk])).status_code, 404)
            self.assertEqual(self.client.get(reverse(name, args=[self.student.pk])).status_code, 200)
        self.link.revoked_at = timezone.now()
        self.link.revoked_by = self.registrar
        self.link.save()
        self.assertEqual(self.client.get(reverse("parent-child", args=[self.student.pk])).status_code, 404)
        self.client.force_login(self.parent2)
        self.assertEqual(self.client.get(reverse("parent-child", args=[self.student.pk])).status_code, 200)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse("parent-dashboard")).status_code, 403)

    def test_report_hold_and_latest_version(self):
        release = signed_release(self.section, self.term, self.teacher, self.principal)
        url = reverse("parent-report", args=[self.student.pk, release.pk])
        self.client.force_login(self.parent)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(reverse("parent-report", args=[self.other.pk, release.pk])).status_code, 404)
        FeeEntry.objects.create(student=self.student, term=self.term, kind="charge", amount=10000,
                                description="Tuition", actor=self.finance)
        hold = apply_hold(self.finance, self.student, self.term, "Overdue")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertContains(self.client.get(reverse("parent-child", args=[self.student.pk])), "On hold")
        FeeExtension.objects.create(student=self.student, term=self.term, deadline=timezone.localdate()+timedelta(days=7),
                                    actor=self.finance)
        self.assertEqual(self.client.get(url).status_code, 403)
        release_hold(self.finance, hold)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_fees_and_attendance_are_scoped(self):
        FeeEntry.objects.create(student=self.student, term=self.term, kind="charge", amount=10000,
                                description="Tuition", actor=self.finance)
        FeeEntry.objects.create(student=self.other, term=self.term, kind="charge", amount=99999,
                                description="Private other charge", actor=self.finance)
        AttendanceEntry.objects.create(enrollment=self.enrollment, date=timezone.localdate(), status="pending",
                                       excuse_reason="Private medical detail")
        self.client.force_login(self.parent)
        response = self.client.get(reverse("parent-fees", args=[self.student.pk]))
        self.assertContains(response, "₦100.00")
        self.assertNotContains(response, "Private other charge")
        response = self.client.get(reverse("parent-attendance", args=[self.student.pk]))
        self.assertContains(response, "Pending")
        self.assertNotContains(response, "Private medical detail")

    def test_registrar_issues_and_resets_password(self):
        self.client.force_login(self.registrar)
        response = self.client.post(reverse("guardian-accounts"), {"username": "new.parent", "first_name": "New",
            "last_name": "Parent", "students": [self.student.pk]})
        self.assertEqual(response.status_code, 200)
        account = Account.objects.get(username="new.parent")
        self.assertTrue(account.must_change_password)
        self.assertTrue(GuardianLink.objects.filter(guardian=account, student=self.student).exists())
        password = response.context["password"]
        self.client.logout()
        self.assertTrue(self.client.login(username="new.parent", password=password))
        self.assertRedirects(self.client.get(reverse("parent-dashboard")), reverse("guardian-password"))
        response = self.client.post(reverse("guardian-password"), {"old_password": password,
            "new_password1": "New-long-password-321!", "new_password2": "New-long-password-321!"})
        self.assertEqual(response.status_code, 302)
        account.refresh_from_db()
        self.assertFalse(account.must_change_password)
        self.client.force_login(self.registrar)
        self.assertEqual(self.client.post(reverse("guardian-reset", args=[account.pk])).status_code, 200)
        account.refresh_from_db()
        self.assertTrue(account.must_change_password)
        self.assertFalse(account.check_password("New-long-password-321!"))
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("guardian-accounts")).status_code, 403)
        self.assertEqual(self.client.post(reverse("guardian-revoke", args=[self.link.pk])).status_code, 403)

    def test_scheme_draft_and_publication(self):
        self.client.force_login(self.academic)
        data = {"offering": self.offering.pk, "week": 1, "topic": "Fractions", "objectives": "Add fractions",
                "activities": "Practice", "assessment": "Quiz", "action": "save"}
        self.assertEqual(self.client.post(reverse("scheme-new"), data).status_code, 302)
        item = SchemeWeek.objects.get(offering=self.offering)
        self.client.force_login(self.parent)
        url = reverse("parent-learning", args=[self.student.pk])
        self.assertNotContains(self.client.get(url), "Fractions")
        self.assertEqual(self.client.get(reverse("schemes")).status_code, 403)
        self.client.force_login(self.academic)
        self.assertEqual(self.client.post(reverse("scheme-edit", args=[item.pk]), {**data, "action": "publish"}).status_code, 302)
        self.client.force_login(self.parent)
        self.assertContains(self.client.get(url), "Fractions")
        self.client.force_login(self.academic)
        self.client.post(reverse("scheme-edit", args=[item.pk]), {**data, "topic": "Secret draft", "action": "save"})
        self.client.force_login(self.parent)
        response = self.client.get(url)
        self.assertContains(response, "Fractions")
        self.assertNotContains(response, "Secret draft")

    def test_timetable_generation_conflicts_and_publication(self):
        p1 = TimetablePeriod.objects.create(term=self.term, weekday=0, start=time(8), end=time(9))
        p2 = TimetablePeriod.objects.create(term=self.term, weekday=0, start=time(9), end=time(10))
        TeacherAvailability.objects.create(teacher=self.teacher, period=p1)
        slots, missing = generate(self.term)
        self.assertEqual(missing, 1)
        with self.assertRaises(ValidationError):
            validate_slots(self.term, [{"offering": self.offering.pk, "period": p1.pk},
                                       {"offering": self.offering2.pk, "period": p1.pk}])
        self.client.force_login(self.academic)
        url = reverse("timetable", args=[self.term.pk])
        self.assertEqual(self.client.post(url, {"action": "generate", "revision": 1}).status_code, 302)
        draft = TimetableDraft.objects.get(term=self.term)
        with self.assertRaises(ValidationError):
            publish_draft(self.academic, draft, draft.revision)
        TeacherAvailability.objects.create(teacher=self.teacher, period=p2)
        self.assertEqual(self.client.post(url, {"action": "generate", "revision": draft.revision}).status_code, 302)
        draft.refresh_from_db()
        self.assertEqual(self.client.post(url, {"action": "publish", "revision": draft.revision}).status_code, 302)
        self.assertEqual(ScheduleSlot.objects.filter(offering__term=self.term).count(), 2)
        self.assertEqual(TimetablePublication.objects.count(), 1)
        self.assertEqual(self.client.post(url, {"action": "generate", "revision": 1}).status_code, 200)
        self.client.force_login(self.parent)
        self.assertContains(self.client.get(reverse("parent-learning", args=[self.student.pk])), "Math")
        self.assertEqual(self.client.post(url, {"action": "generate", "revision": 1}).status_code, 403)
