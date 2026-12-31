from datetime import timedelta
from io import BytesIO
import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import (Account, AttendanceEntry, ClassTeacher, Enrollment, GuardianLink, Offering, ReportHold,
                     ReportRelease, ReportSignature, ReportSignoff, ReportSnapshot, Role, SchoolHoliday, Score, Section, Subject, Term)
from .operations import school_today
from .presentation import attendance_summary, default_logo, publish_signed, review_digest, sign_teacher
from .reports import calculate, class_data, fingerprint
from .test_reports import prepare_signed


class ProfessionalReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = school_today()
        cls.term = Term.objects.create(name="Professional term", current=True, start_date=cls.today-timedelta(days=7))
        cls.section = Section.objects.create(level="SS1", stream="SCIENCE")
        cls.teacher = Account.objects.create(username="class-teacher", role=Role.TEACHER)
        cls.other_teacher = Account.objects.create(username="other-teacher", role=Role.TEACHER)
        cls.principal = Account.objects.create(username="principal", role=Role.PRINCIPAL)
        cls.registrar = Account.objects.create(username="registrar", role=Role.REGISTRAR)
        cls.parent = Account.objects.create(username="parent", role=Role.GUARDIAN)
        cls.students = [Account.objects.create(username=f"student{i}", role=Role.STUDENT) for i in range(2)]
        cls.enrollments = [Enrollment.objects.create(student=s, section=cls.section, term=cls.term) for s in cls.students]
        cls.offering = Offering.objects.create(section=cls.section, term=cls.term, subject=Subject.objects.create(name="Math"))
        for enrollment in cls.enrollments:
            Score.objects.create(enrollment=enrollment, offering=cls.offering, test=25, note=8, exam=50, editor=cls.teacher)
        GuardianLink.objects.create(guardian=cls.parent, student=cls.students[0], verified_by=cls.registrar)

    def token(self):
        data = class_data(self.section, self.term)
        return review_digest(data, list(ReportSignoff.objects.filter(enrollment__in=data[0])), self.principal)

    def test_signoff_required_and_selection_preserves_other_reports(self):
        ClassTeacher.objects.create(section=self.section, term=self.term, teacher=self.teacher)
        for user in (self.teacher, self.principal):
            ReportSignature.objects.create(owner=user, verified_by=user, image=default_logo())
        with self.assertRaises(ValidationError):
            publish_signed(self.principal, self.section, self.term, self.token())
        with self.assertRaises(PermissionDenied):
            sign_teacher(self.other_teacher, self.enrollments[0], "Comment", fingerprint(class_data(self.section, self.term)))
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        first = publish_signed(self.principal, self.section, self.term, self.token(), [self.enrollments[0].pk])
        second = publish_signed(self.principal, self.section, self.term, self.token())
        self.assertEqual(first.reportsnapshot_set.count(), 1)
        self.assertEqual(second.reportsnapshot_set.count(), 1)
        self.client.force_login(self.students[0])
        url = reverse("report-pdf", args=[first.pk, self.students[0].pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF-"))
        self.assertIn(b"/MediaBox [ 0 0 595.2756 841.8898 ]", response.content)
        self.assertEqual(self.client.get(reverse("report-pdf", args=[second.pk, self.students[1].pk])).status_code, 403)
        self.client.force_login(self.parent)
        self.assertEqual(self.client.get(url).status_code, 200)
        ReportHold.objects.create(student=self.students[0], term=self.term, actor=self.registrar, reason="Test hold")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.other_teacher)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_attendance_and_review_changes(self):
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        old = self.token()
        day = self.today
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        AttendanceEntry.objects.create(enrollment=self.enrollments[0], date=day, status="pending")
        self.assertNotEqual(old, self.token())
        with self.assertRaises(ValidationError):
            publish_signed(self.principal, self.section, self.term, old)
        summary = attendance_summary(self.enrollments[0], self.today)
        self.assertEqual(summary["pending"], 1)
        self.assertEqual(summary["not_recorded"], summary["school_days"] - 1)
        SchoolHoliday.objects.create(date=day, name="Holiday")
        summary = attendance_summary(self.enrollments[0], self.today)
        self.assertEqual(summary["pending"], 0)
        self.assertEqual(summary["not_recorded"], summary["school_days"])

    def test_signature_upload_requires_authorization_and_verification(self):
        def upload():
            image = BytesIO()
            Image.new("RGB", (100, 30), "white").save(image, "PNG")
            return SimpleUploadedFile("signature.png", image.getvalue(), content_type="image/png")
        url = reverse("staff-report-signature", args=[self.teacher.pk])
        self.client.force_login(self.other_teacher)
        self.assertEqual(self.client.post(url, {"image": upload(), "verified": "on"}).status_code, 403)
        self.client.force_login(self.registrar)
        self.assertEqual(self.client.post(url, {"image": upload()}).status_code, 200)
        self.assertEqual(self.client.post(url, {"image": upload(), "verified": "on"}).status_code, 302)
        self.assertEqual(ReportSignature.objects.get(owner=self.teacher).verified_by, self.registrar)

    def test_correction_requires_reason_and_keeps_frozen_version(self):
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        release = publish_signed(self.principal, self.section, self.term, self.token())
        snapshot = release.reportsnapshot_set.get(student=self.students[0])
        original = snapshot.content
        score = Score.objects.get(enrollment=self.enrollments[0])
        score.exam = 55
        score.save()
        with self.assertRaises(ValidationError):
            sign_teacher(self.teacher, self.enrollments[0], "Updated", fingerprint(class_data(self.section, self.term)))
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        with self.assertRaises(ValidationError):
            publish_signed(self.principal, self.section, self.term, self.token(), [self.enrollments[0].pk])
        newer = publish_signed(self.principal, self.section, self.term, self.token())
        snapshot.refresh_from_db()
        self.assertEqual(snapshot.content, original)
        self.assertGreater(newer.version, release.version)
        self.client.force_login(self.students[0])
        self.assertEqual(self.client.get(reverse("report-pdf", args=[release.pk, self.students[0].pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("report-pdf", args=[newer.pk, self.students[0].pk])).status_code, 200)

    def test_legacy_report_and_revoked_parent_access(self):
        release = ReportRelease.objects.create(section=self.section, term=self.term, version=1, approver=self.principal)
        result = calculate(class_data(self.section, self.term))[self.enrollments[0].pk]
        ReportSnapshot.objects.create(release=release, student=self.students[0], content=json.dumps(result))
        self.client.force_login(self.parent)
        url = reverse("report-pdf", args=[release.pk, self.students[0].pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        GuardianLink.objects.filter(guardian=self.parent).update(revoked_at=timezone.now())
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.students[0])
        page = self.client.get(reverse("report", args=[release.pk]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Class Teacher’s comment")

    def test_long_report_pdf_paginates(self):
        from .report_pdf import render_pdf
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        release = publish_signed(self.principal, self.section, self.term, self.token(), [self.enrollments[0].pk])
        result = release.reportsnapshot_set.get().result
        result["presentation"]["student"] = "A long student name " * 12
        result["subjects"] *= 80
        pdf = render_pdf(result, release, self.students[0])
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertGreater(pdf.count(b"/Type /Page\n"), 1)
