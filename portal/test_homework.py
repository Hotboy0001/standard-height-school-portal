import io
import tempfile
import zipfile
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from . import homework as hw
from .models import (Account, Enrollment, GuardianLink, HomeworkGrade, HomeworkNotice, HomeworkWork,
                     Offering, ReportSnapshot, Role, Score, Section, Subject, Term)
from .presentation import publish_signed, review_digest
from .reports import class_data
from .test_reports import prepare_signed
from .models import ReportSignoff


class HomeworkTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.term = Term.objects.create(name="Homework term", current=True,
                                       start_date=timezone.localdate()-timedelta(days=10))
        cls.section = Section.objects.create(level="P4", stream="GENERAL")
        cls.teacher = Account.objects.create(username="teacher", role=Role.TEACHER)
        cls.other = Account.objects.create(username="other", role=Role.TEACHER)
        cls.principal = Account.objects.create(username="principal", role=Role.PRINCIPAL)
        cls.student = Account.objects.create(username="student", role=Role.STUDENT)
        cls.peer = Account.objects.create(username="peer", role=Role.STUDENT)
        cls.parent = Account.objects.create(username="parent", role=Role.GUARDIAN)
        cls.enrollment = Enrollment.objects.create(student=cls.student, section=cls.section, term=cls.term)
        cls.peer_enrollment = Enrollment.objects.create(student=cls.peer, section=cls.section, term=cls.term)
        cls.offering = Offering.objects.create(section=cls.section, term=cls.term, subject=Subject.objects.create(name="Math"))
        cls.offering.teachers.add(cls.teacher)
        GuardianLink.objects.create(guardian=cls.parent, student=cls.student, verified_by=cls.principal)
        for enrollment in (cls.enrollment, cls.peer_enrollment):
            Score.objects.create(enrollment=enrollment, offering=cls.offering, test=25, note=8, exam=50, editor=cls.teacher)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = override_settings(MEDIA_ROOT=self.temp.name)
        self.settings.enable()
        self.addCleanup(self.settings.disable)

    def create(self, possible=10, title="Homework"):
        return hw.create_homework(self.teacher, self.offering, title, "Show your work.",
                                  timezone.now()+timedelta(days=2), Decimal(possible))

    def work(self, item, enrollment=None):
        return HomeworkWork.objects.get(homework=item, enrollment=enrollment or self.enrollment)

    def publish_grade(self, item, score, enrollment=None):
        enrollment = enrollment or self.enrollment
        work = HomeworkWork.objects.filter(homework=item, enrollment=enrollment).first()
        attempt = hw.submit(enrollment.student, item, enrollment, "My answer", [], work.revision if work else 0)
        work = self.work(item, enrollment)
        hw.grade_work(self.teacher, item, enrollment, work.revision, attempt.pk, score, "Good work", action="publish")
        return attempt

    def test_access_uploads_and_parent_revocation(self):
        with self.assertRaises(PermissionDenied):
            hw.create_homework(self.other, self.offering, "No", "No", timezone.now()+timedelta(days=1), 10)
        item = self.create()
        with self.assertRaises(PermissionDenied):
            hw.submit(self.peer, item, self.enrollment, "No", [], 0)
        with self.assertRaises(ValidationError):
            hw.submit(self.student, item, self.enrollment, "", [SimpleUploadedFile("bad.exe", b"bad")], 0)
        with self.assertRaises(ValidationError):
            hw.submit(self.student, item, self.enrollment, "", [SimpleUploadedFile("bad.pdf", b"not pdf")], 0)
        with self.assertRaises(ValidationError):
            hw.submit(self.student, item, self.enrollment, "", [SimpleUploadedFile("big.pdf", b"x"*(hw.MAX_BYTES+1))], 0)
        data = io.BytesIO()
        Image.new("RGB", (10, 10), "white").save(data, "PNG")
        attempt = hw.submit(self.student, item, self.enrollment, "", [SimpleUploadedFile("work.png", data.getvalue())], 0)
        file = attempt.files.get()
        url = reverse("homework-file", args=[file.pk])
        for user, status in [(self.student, 200), (self.teacher, 200), (self.peer, 403), (self.parent, 403), (self.other, 403)]:
            self.client.force_login(user)
            response = self.client.get(url)
            self.assertEqual(response.status_code, status)
            response.close()
        detail = reverse("homework-detail", args=[item.pk, self.enrollment.pk])
        self.client.force_login(self.parent)
        self.assertEqual(self.client.get(detail).status_code, 200)
        GuardianLink.objects.filter(guardian=self.parent).update(revoked_at=timezone.now())
        self.assertEqual(self.client.get(detail).status_code, 404)

    def test_pending_zero_late_and_latest_attempt(self):
        item = self.create()
        self.assertFalse(hw.note_state(self.enrollment, self.offering)["complete"])
        hw.grade_work(self.teacher, item, self.enrollment, 0, None, None, "", action="missing")
        self.assertEqual(hw.note_state(self.enrollment, self.offering)["score"], "0.0")
        item.due = timezone.now()-timedelta(days=1)
        item.save(update_fields=["due"])
        work = self.work(item)
        first = hw.submit(self.student, item, self.enrollment, "Late answer", [], work.revision)
        self.assertTrue(first.late)
        self.assertFalse(hw.note_state(self.enrollment, self.offering)["complete"])
        work.refresh_from_db()
        hw.grade_work(self.teacher, item, self.enrollment, work.revision, first.pk, 6, "First", action="publish")
        work.refresh_from_db()
        with self.assertRaises(ValidationError):
            hw.submit(self.student, item, self.enrollment, "Again", [], work.revision)
        hw.open_attempt(self.teacher, item, self.enrollment, work.revision)
        work.refresh_from_db()
        second = hw.submit(self.student, item, self.enrollment, "Second", [], work.revision)
        work.refresh_from_db()
        hw.grade_work(self.teacher, item, self.enrollment, work.revision, second.pk, 8, "Second", action="draft")
        self.assertFalse(hw.note_state(self.enrollment, self.offering)["complete"])
        work.refresh_from_db()
        hw.grade_work(self.teacher, item, self.enrollment, work.revision, second.pk, 8, "Second", action="publish")
        work.refresh_from_db()
        with self.assertRaises(ValidationError):
            hw.grade_work(self.teacher, item, self.enrollment, work.revision, first.pk, 7, "Correction", action="publish")
        hw.grade_work(self.teacher, item, self.enrollment, work.revision, first.pk, 7, "Correction",
                      reason="Checked script", action="publish")
        self.assertEqual(hw.note_state(self.enrollment, self.offering)["score"], "8.0")
        self.assertEqual(work.grades.count(), 4)

    def test_note_formula_confirmation_and_stale_report(self):
        a, b, c = self.create(10, "A"), self.create(20, "B"), self.create(10, "C")
        self.publish_grade(a, 8)
        self.publish_grade(b, 15)
        hw.grade_work(self.teacher, c, self.enrollment, 0, None, None, "", action="missing")
        state = hw.note_state(self.enrollment, self.offering)
        self.assertEqual(state["score"], "6.0")  # 5.75 rounds half up to 6
        hw.confirm_note(self.teacher, self.enrollment, self.offering, state["fingerprint"])
        self.assertEqual(Score.objects.get(enrollment=self.enrollment, offering=self.offering).note, Decimal("6"))
        from .report_views import save_mark
        with self.assertRaises(ValidationError):
            save_mark(self.teacher, self.enrollment, self.offering, {"test": 25, "note": 9, "exam": 50})
        work = self.work(a)
        attempt = work.attempts.get()
        hw.grade_work(self.teacher, a, self.enrollment, work.revision, attempt.pk, 9, "Updated",
                      reason="Rechecked", action="publish")
        self.assertFalse(hw.note_state(self.enrollment, self.offering)["confirmed"])
        with self.assertRaises(ValidationError):
            hw.confirm_note(self.teacher, self.enrollment, self.offering, state["fingerprint"])

    def test_principal_cannot_publish_unconfirmed_homework(self):
        item = self.create()
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        data = class_data(self.section, self.term)
        token = review_digest(data, list(ReportSignoff.objects.filter(enrollment__in=data[0])), self.principal)
        with self.assertRaisesMessage(ValidationError, "Resolve and confirm"):
            publish_signed(self.principal, self.section, self.term, token)
        for enrollment in (self.enrollment, self.peer_enrollment):
            hw.grade_work(self.teacher, item, enrollment, 0, None, None, "", action="missing")
            state = hw.note_state(enrollment, self.offering)
            hw.confirm_note(self.teacher, enrollment, self.offering, state["fingerprint"])
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        data = class_data(self.section, self.term)
        token = review_digest(data, list(ReportSignoff.objects.filter(enrollment__in=data[0])), self.principal)
        release = publish_signed(self.principal, self.section, self.term, token)
        snapshot = ReportSnapshot.objects.get(release=release, student=self.student)
        self.assertEqual(Decimal(snapshot.result["subjects"][0]["note"]), 0)
        work = self.work(item)
        attempt = hw.submit(self.student, item, self.enrollment, "Late", [], work.revision)
        work.refresh_from_db()
        hw.grade_work(self.teacher, item, self.enrollment, work.revision, attempt.pk, 9, "Late work", action="publish")
        state = hw.note_state(self.enrollment, self.offering)
        with self.assertRaises(ValidationError):
            hw.confirm_note(self.teacher, self.enrollment, self.offering, state["fingerprint"])
        snapshot.refresh_from_db()
        self.assertEqual(Decimal(snapshot.result["subjects"][0]["note"]), 0)

    def test_portal_forms_and_notifications(self):
        item = self.create()
        self.assertTrue(HomeworkNotice.objects.filter(recipient=self.parent, homework=item).exists())
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("homework-manage", args=[item.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("homework-grade", args=[item.pk, self.enrollment.pk])).status_code, 200)
        self.client.force_login(self.student)
        path = reverse("homework-detail", args=[item.pk, self.enrollment.pk])
        self.assertEqual(self.client.post(path, {"text": "Answer", "revision": 0}).status_code, 302)
        work = self.work(item)
        hw.grade_work(self.teacher, item, self.enrollment, work.revision, work.attempts.get().pk,
                      8, "Private draft feedback", action="draft")
        self.assertNotContains(self.client.get(path), "Private draft feedback")
        self.client.force_login(self.parent)
        self.assertNotContains(self.client.get(path), "Answer")
        self.assertEqual(self.client.get(reverse("homework-notices")).status_code, 200)
        self.client.force_login(self.peer)
        self.assertEqual(self.client.get(path).status_code, 404)

    def test_upload_types_and_request_limit(self):
        document = io.BytesIO()
        with zipfile.ZipFile(document, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", "<document/>")
        files = [SimpleUploadedFile("answer.docx", document.getvalue()),
                 SimpleUploadedFile("answer.pdf", b"%PDF-1.4\n%%EOF")]
        self.assertEqual(len(hw.validate_uploads(files)), 2)
        item = self.create()
        self.client.force_login(self.student)
        response = self.client.post(reverse("homework-detail", args=[item.pk, self.enrollment.pk]),
            {"revision": 0, "files": SimpleUploadedFile("large.pdf", b"x"*(hw.MAX_BYTES+300000))})
        self.assertEqual(response.status_code, 413)
