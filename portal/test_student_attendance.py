from datetime import date, time, timedelta
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from .attendance import review_excuse, save_attendance, validate_day
from .models import (Account, AttendanceChange, AttendanceEntry, ClassTeacher, Enrollment, Role,
                     SchoolHoliday, Section, Term)


class StudentAttendanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.day = date(2026, 12, 21)
        cls.term = Term.objects.create(name="Attendance term", current=True, start_date=cls.day-timedelta(days=7))
        cls.section = Section.objects.create(level="P4", stream="GENERAL")
        cls.other_section = Section.objects.create(level="SS1", stream="SCIENCE")
        cls.teacher = Account.objects.create(username="class.teacher", role=Role.TEACHER)
        cls.other = Account.objects.create(username="subject.teacher", role=Role.TEACHER)
        cls.admin = Account.objects.create(username="academic", role=Role.ACADEMIC)
        cls.student = Account.objects.create(username="student", role=Role.STUDENT)
        cls.stranger = Account.objects.create(username="stranger", role=Role.STUDENT)
        cls.enrollment = Enrollment.objects.create(student=cls.student, term=cls.term, section=cls.section)
        cls.assignment = ClassTeacher.objects.create(section=cls.section, term=cls.term, teacher=cls.teacher)
        cls.other_assignment = ClassTeacher.objects.create(section=cls.other_section, term=cls.term, teacher=cls.other)

    def setUp(self):
        self.today = patch("portal.attendance.school_today", return_value=self.day)
        self.today.start()
        self.addCleanup(self.today.stop)

    def test_cutoff_holidays_and_permissions(self):
        with self.assertRaises(ValidationError):
            save_attendance(self.teacher, self.enrollment, self.day, "late", time(7, 59), "", "", 0)
        with self.assertRaises(ValidationError):
            save_attendance(self.teacher, self.enrollment, self.day, "present", time(8), "", "", 0)
        entry = save_attendance(self.teacher, self.enrollment, self.day, "late", time(8), "", "", 0)
        self.assertEqual(entry.status, "late")
        with self.assertRaises(PermissionDenied):
            save_attendance(self.other, self.enrollment, self.day, "absent", None, "", "Correction", 1)
        SchoolHoliday.objects.create(date=self.day-timedelta(days=1), name="Sunday")
        SchoolHoliday.objects.create(date=self.day, name="School closure")
        with self.assertRaises(ValidationError):
            validate_day(self.day)
        with self.assertRaises(ValidationError):
            validate_day(self.day+timedelta(days=1))

    def test_excuse_review_correction_and_stale_revision(self):
        entry = save_attendance(self.teacher, self.enrollment, self.day, "pending", None, "Medical visit", "", 0)
        with self.assertRaises(PermissionDenied):
            review_excuse(self.teacher, entry.pk, 1, True, "")
        review_excuse(self.admin, entry.pk, 1, False, "More information needed")
        entry.refresh_from_db()
        self.assertEqual(entry.status, "pending")
        review_excuse(self.admin, entry.pk, 2, True, "Verified")
        entry.refresh_from_db()
        self.assertEqual(entry.status, "excused")
        with self.assertRaises(ValidationError):
            save_attendance(self.teacher, self.enrollment, self.day, "absent", None, "", "", 3)
        with self.assertRaises(ValidationError):
            save_attendance(self.teacher, self.enrollment, self.day, "absent", None, "", "Correction", 1)
        save_attendance(self.teacher, self.enrollment, self.day, "absent", None, "", "Correction", 3)
        self.assertEqual(AttendanceChange.objects.filter(entry=entry).count(), 4)

    def test_register_fragment_and_history_isolation(self):
        self.client.force_login(self.teacher)
        url = f"/portal/attendance/register/{self.assignment.pk}/"
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(f"/portal/attendance/register/{self.other_assignment.pk}/").status_code, 403)
        response = self.client.post(url+f"mark/{self.enrollment.pk}/", {
            "date": self.day.isoformat(), "status": "present", "revision": 0}, headers={"HX-Request": "true"})
        self.assertContains(response, "Attendance saved.")
        self.client.force_login(self.student)
        self.assertContains(self.client.get("/portal/student-attendance/"), "Present")
        self.client.force_login(self.stranger)
        self.assertNotContains(self.client.get("/portal/student-attendance/"), "Present")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.admin)
        summary = self.client.get("/portal/student-attendance/", {"date": self.day.isoformat()})
        self.assertContains(summary, "School daily summary")
        self.assertContains(summary, "1 students")
