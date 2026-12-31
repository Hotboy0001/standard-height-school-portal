from datetime import date, time

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from . import school_calendar as cal
from .models import (Account, AnnouncementContact, AttendanceEntry, CalendarDelivery, CalendarEntry,
                     CalendarNotice, CalendarPreference, ClassTeacher, Enrollment, GuardianLink, Offering,
                     Role, SchoolHoliday, Section, Subject, Term)


class CalendarTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.term = Term.objects.create(name="Calendar term", current=True)
        cls.section = Section.objects.create(level="P4", stream="GENERAL")
        cls.other_section = Section.objects.create(level="SS3", stream="SCIENCE")
        cls.principal = Account.objects.create(username="principal", role=Role.PRINCIPAL)
        cls.academic = Account.objects.create(username="academic", role=Role.ACADEMIC)
        cls.teacher = Account.objects.create(username="teacher", role=Role.TEACHER)
        cls.other = Account.objects.create(username="other", role=Role.TEACHER)
        cls.student = Account.objects.create(username="student", role=Role.STUDENT)
        cls.other_student = Account.objects.create(username="other-student", role=Role.STUDENT)
        cls.parent = Account.objects.create(username="parent", role=Role.GUARDIAN)
        cls.enrollment = Enrollment.objects.create(student=cls.student, section=cls.section, term=cls.term)
        Enrollment.objects.create(student=cls.other_student, section=cls.other_section, term=cls.term)
        ClassTeacher.objects.create(teacher=cls.teacher, section=cls.section, term=cls.term)
        ClassTeacher.objects.create(teacher=cls.other, section=cls.other_section, term=cls.term)
        cls.offering = Offering.objects.create(section=cls.section, term=cls.term, subject=Subject.objects.create(name="Math"))
        cls.other_offering = Offering.objects.create(section=cls.other_section, term=cls.term, subject=cls.offering.subject)
        GuardianLink.objects.create(guardian=cls.parent, student=cls.student, verified_by=cls.principal)
        cls.day = date(2026, 12, 21)

    def event(self, **kwargs):
        defaults = dict(kind="event", title="Assembly", public=True, start_date=self.day, end_date=self.day)
        defaults.update(kwargs)
        return CalendarEntry(**defaults)

    def exam(self, **kwargs):
        defaults = dict(kind="exam", title="Math exam", public=False, section=self.section, term=self.term,
            offering=self.offering, supervisor=self.teacher, venue="Hall A", start_time=time(9), end_time=time(10))
        defaults.update(kwargs)
        return self.event(**defaults)

    def test_scope_public_private_and_revocation(self):
        public = cal.publish(self.principal, self.event(), 0)
        private = cal.publish(self.academic, self.exam(), 0)
        with self.assertRaises(PermissionDenied):
            cal.publish(self.teacher, self.event(), 0)
        self.assertTrue(cal.visible_entries(self.parent).filter(pk=private.pk).exists())
        self.assertFalse(cal.visible_entries(self.other_student).filter(pk=private.pk).exists())
        self.assertTrue(cal.visible_entries(self.teacher).filter(pk=private.pk).exists())
        self.assertFalse(cal.visible_entries(self.other).filter(pk=private.pk).exists())
        self.assertContains(self.client.get(reverse("public-calendar"), {"year": 2026, "month": 12}), public.title)
        self.assertNotContains(self.client.get(reverse("public-calendar"), {"year": 2026, "month": 12}), private.title)
        GuardianLink.objects.filter(guardian=self.parent).update(revoked_at=__import__("django").utils.timezone.now())
        self.assertFalse(cal.visible_entries(self.parent).filter(pk=private.pk).exists())
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("calendar-new")).status_code, 403)

    def test_conflict_acknowledgement_and_revision(self):
        cal.publish(self.principal, self.exam(), 0)
        second = self.exam(title="Second exam")
        with self.assertRaises(ValidationError):
            cal.publish(self.academic, second, 0)
        cal.publish(self.academic, second, 0, acknowledge_conflict=True)
        self.assertTrue(second.revisions.get().acknowledgement)
        second.title = "Updated"
        with self.assertRaises(ValidationError):
            cal.publish(self.principal, second, 0, acknowledge_conflict=True)
        cal.publish(self.principal, second, 1, acknowledge_conflict=True)
        self.assertEqual(second.revisions.count(), 2)
        cal.publish(self.principal, second, 2, cancel=True)
        self.assertTrue(second.cancelled)
        self.assertFalse(cal.visible_entries(self.student).filter(pk=second.pk).exists())

    def test_holiday_confirmation_preserves_attendance(self):
        attendance = AttendanceEntry.objects.create(enrollment=self.enrollment, date=self.day, status="present")
        holiday = self.event(kind="holiday", title="Break", end_date=date(2026, 12, 23))
        with self.assertRaises(ValidationError):
            cal.publish(self.principal, holiday, 0)
        cal.publish(self.principal, holiday, 0, confirm_attendance=True)
        self.assertEqual(SchoolHoliday.objects.filter(calendar_entry=holiday).count(), 3)
        attendance.refresh_from_db()
        self.assertEqual(attendance.status, "present")
        assignment = ClassTeacher.objects.get(teacher=self.teacher)
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(reverse("student-register", args=[assignment.pk]), {"date": str(self.day)}), "Holiday")
        cal.publish(self.principal, holiday, 1, confirm_attendance=True, cancel=True)
        self.assertFalse(SchoolHoliday.objects.filter(date=self.day).exists())
        attendance.refresh_from_db()
        self.assertEqual(attendance.status, "present")

    def test_notifications_and_preferences(self):
        AnnouncementContact.objects.create(user=self.parent, email="parent@example.org", email_verified=True,
            whatsapp="+2348012345678", whatsapp_verified=True, verified_by=self.principal)
        self.client.force_login(self.parent)
        self.assertEqual(self.client.post(reverse("calendar-preferences"), {"email_opt_in": "on"}).status_code, 302)
        exam = cal.publish(self.principal, self.exam(), 0)
        revision = exam.revisions.get()
        self.assertTrue(CalendarNotice.objects.filter(revision=revision, recipient=self.student).exists())
        self.assertEqual(list(CalendarDelivery.objects.filter(revision=revision).values_list("channel", flat=True)), ["email"])
        self.assertFalse(CalendarDelivery.objects.filter(recipient=self.student).exists())
        CalendarPreference.objects.filter(user=self.parent).update(email_opt_in=False)
        exam.title = "Revised"
        cal.publish(self.principal, exam, 1)
        self.assertFalse(CalendarDelivery.objects.filter(revision__entry=exam, revision__number=2).exists())
        notice = CalendarNotice.objects.get(revision=revision, recipient=self.parent)
        self.assertEqual(self.client.post(reverse("calendar-read", args=[notice.pk])).status_code, 302)
        notice.refresh_from_db()
        self.assertIsNotNone(notice.read_at)
        GuardianLink.objects.filter(guardian=self.parent).update(revoked_at=__import__("django").utils.timezone.now())
        self.assertEqual(self.client.post(reverse("calendar-read", args=[notice.pk])).status_code, 404)

    def test_form_requires_preview_before_conflict_confirmation(self):
        cal.publish(self.principal, self.exam(), 0)
        self.client.force_login(self.academic)
        data = {"kind": "exam", "title": "Second exam", "section": self.section.pk, "term": self.term.pk,
            "offering": self.offering.pk, "supervisor": self.teacher.pk, "start_date": str(self.day),
            "end_date": str(self.day), "start_time": "09:30", "end_time": "10:30", "venue": "Hall A",
            "expected": 0, "acknowledge": "on"}
        response = self.client.post(reverse("calendar-new"), data)
        self.assertContains(response, "Review the affected records")
        self.assertEqual(CalendarEntry.objects.count(), 1)
        data["preview"] = response.context["preview_token"]
        self.assertEqual(self.client.post(reverse("calendar-new"), data).status_code, 302)
        self.assertEqual(CalendarEntry.objects.count(), 2)
