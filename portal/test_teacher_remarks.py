from datetime import date
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from . import remarks
from .models import (Account, ClassTeacher, Enrollment, GuardianLink, Offering, ReportSignature, ReportSignoff,
                     ReportSnapshot, Role, SchoolHoliday, Score, Section, Subject, SubjectRemarkVersion, Term,
                     WeeklyRemark, WeeklyRemarkVersion)
from .presentation import default_logo, publish_signed, review_digest, sign_teacher
from .conduct import TRAITS, save_draft
from .reports import class_data, fingerprint


class TeacherRemarkTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.monday = date(2026, 12, 14)
        cls.term = Term.objects.create(name="Remark term", current=True, start_date=cls.monday, end_date=date(2027, 1, 8))
        cls.section = Section.objects.create(level="P4", stream="GENERAL")
        cls.class_teacher = Account.objects.create(username="class", role=Role.TEACHER)
        cls.subject_teacher = Account.objects.create(username="math", role=Role.TEACHER)
        cls.other = Account.objects.create(username="other", role=Role.TEACHER)
        cls.principal = Account.objects.create(username="principal", role=Role.PRINCIPAL)
        cls.parent = Account.objects.create(username="parent", role=Role.GUARDIAN)
        cls.student = Account.objects.create(username="student", role=Role.STUDENT)
        cls.other_student = Account.objects.create(username="other-student", role=Role.STUDENT)
        cls.enrollment = Enrollment.objects.create(student=cls.student, section=cls.section, term=cls.term)
        cls.other_enrollment = Enrollment.objects.create(student=cls.other_student, section=cls.section, term=cls.term)
        ClassTeacher.objects.create(section=cls.section, term=cls.term, teacher=cls.class_teacher)
        cls.offering = Offering.objects.create(section=cls.section, term=cls.term, subject=Subject.objects.create(name="Math"))
        cls.offering.teachers.add(cls.subject_teacher)
        for enrollment in (cls.enrollment, cls.other_enrollment):
            Score.objects.create(enrollment=enrollment, offering=cls.offering, test=25, note=8, exam=50, editor=cls.subject_teacher)
        GuardianLink.objects.create(guardian=cls.parent, student=cls.student, verified_by=cls.principal)

    def test_weekly_draft_publish_correction_and_visibility(self):
        with patch("portal.remarks.school_today", return_value=date(2026, 12, 17)):
            item = remarks.save_weekly(self.subject_teacher, self.enrollment, self.offering, self.monday, "Draft", 0)
            with self.assertRaises(ValidationError):
                remarks.save_weekly(self.subject_teacher, self.enrollment, self.offering, self.monday, "Draft", item.revision, True)
        self.client.force_login(self.parent)
        url = reverse("parent-remarks", args=[self.student.pk])
        self.assertNotContains(self.client.get(url), "Draft")
        self.assertEqual(self.client.get(reverse("parent-remarks", args=[self.other_student.pk])).status_code, 404)
        with patch("portal.remarks.school_today", return_value=date(2026, 12, 18)):
            item = remarks.save_weekly(self.subject_teacher, self.enrollment, self.offering, self.monday, "Published", item.revision, True)
            with self.assertRaises(ValidationError):
                remarks.save_weekly(self.subject_teacher, self.enrollment, self.offering, self.monday, "Corrected", item.revision, True)
            item = remarks.save_weekly(self.subject_teacher, self.enrollment, self.offering, self.monday,
                                       "Corrected", item.revision, True, "Corrected observation")
        self.assertEqual(item.versions.count(), 2)
        self.assertContains(self.client.get(url), "Corrected")
        self.client.force_login(self.student)
        self.assertContains(self.client.get(reverse("my-remarks")), "Corrected")
        self.client.force_login(self.other_student)
        self.assertNotContains(self.client.get(reverse("my-remarks")), "Corrected")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("remark-roster", args=["subject", self.offering.pk])).status_code, 404)
        with self.assertRaises(PermissionDenied):
            remarks.save_weekly(self.other, self.enrollment, self.offering, self.monday, "No", 0)

    def test_late_and_holiday_week(self):
        SchoolHoliday.objects.create(date=date(2026, 12, 18), name="Holiday")
        self.assertEqual(remarks.week_end(self.term, self.monday), date(2026, 12, 17))
        with patch("portal.remarks.school_today", return_value=date(2026, 12, 19)):
            with self.assertRaises(ValidationError):
                remarks.save_weekly(self.class_teacher, self.enrollment, None, self.monday, "Late", 0, True)
            item = remarks.save_weekly(self.class_teacher, self.enrollment, None, self.monday, "Late", 0, True, "Teacher absent")
            self.assertEqual(item.versions.get().reason, "Teacher absent")
        with self.assertRaises(ValidationError):
            remarks.week_end(self.term, date(2026, 12, 15))

    def token(self):
        data = class_data(self.section, self.term)
        return review_digest(data, list(ReportSignoff.objects.filter(enrollment__in=data[0])), self.principal)

    @patch("portal.presentation.school_today", return_value=date(2026, 12, 28))
    def test_final_required_frozen_and_review_invalidated(self, _today):
        save_draft(self.class_teacher, self.enrollment, {key: 4 for key, _ in TRAITS}, "Good conduct.", 0)
        for user in (self.class_teacher, self.principal):
            ReportSignature.objects.create(owner=user, verified_by=user, image=default_logo())
        data = class_data(self.section, self.term)
        sign_teacher(self.class_teacher, self.enrollment, "Overall", fingerprint(data))
        ReportSignoff.objects.filter(enrollment=self.enrollment).update(principal_remark="Principal")
        with self.assertRaises(ValidationError):
            publish_signed(self.principal, self.section, self.term, self.token(), [self.enrollment.pk])
        with self.assertRaises(PermissionDenied):
            remarks.save_subject(self.class_teacher, self.enrollment, self.offering, "No", 0)
        remarks.save_subject(self.subject_teacher, self.enrollment, self.offering, "Strong progress", 0)
        token = self.token()
        remarks.save_subject(self.subject_teacher, self.enrollment, self.offering, "Excellent progress", 1)
        with self.assertRaises(ValidationError):
            publish_signed(self.principal, self.section, self.term, token, [self.enrollment.pk])
        release = publish_signed(self.principal, self.section, self.term, self.token(), [self.enrollment.pk])
        snapshot = ReportSnapshot.objects.get(release=release, student=self.student)
        self.assertEqual(snapshot.result["subject_remarks"][0]["text"], "Excellent progress")
        with self.assertRaises(ValidationError):
            remarks.save_subject(self.subject_teacher, self.enrollment, self.offering, "Correction", 2)
        remarks.save_subject(self.subject_teacher, self.enrollment, self.offering, "Correction", 2, "Checked work")
        snapshot.refresh_from_db()
        self.assertEqual(snapshot.result["subject_remarks"][0]["text"], "Excellent progress")
        self.client.force_login(self.student)
        self.assertContains(self.client.get(reverse("report", args=[release.pk])), "Excellent progress")
        self.assertEqual(self.client.get(reverse("report-pdf", args=[release.pk, self.student.pk])).status_code, 200)
        sign_teacher(self.class_teacher, self.enrollment, "Overall correction", fingerprint(data), "Updated subject remark")
        ReportSignoff.objects.filter(enrollment=self.enrollment).update(principal_remark="Reviewed correction")
        newer = publish_signed(self.principal, self.section, self.term, self.token(), [self.enrollment.pk])
        updated = ReportSnapshot.objects.get(release=newer, student=self.student)
        self.assertEqual(updated.result["subject_remarks"][0]["text"], "Correction")
        snapshot.refresh_from_db()
        self.assertEqual(snapshot.result["subject_remarks"][0]["text"], "Excellent progress")
        self.assertEqual(self.client.get(reverse("report", args=[release.pk])).status_code, 403)

    def test_teacher_forms(self):
        self.client.force_login(self.subject_teacher)
        roster = reverse("remark-roster", args=["subject", self.offering.pk])
        self.assertEqual(self.client.get(roster).status_code, 200)
        url = reverse("remark-edit", args=["subject", self.offering.pk, self.enrollment.pk, "final"])
        self.assertEqual(self.client.post(url, {"text": "Good work", "revision": 0, "action": "save"}).status_code, 302)
        self.assertTrue(SubjectRemarkVersion.objects.filter(text="Good work").exists())
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(url).status_code, 403)
