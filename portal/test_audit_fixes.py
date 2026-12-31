from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

from django.contrib import admin
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.urls import reverse

from . import admissions
from .attendance import save_attendance
from .grading import save_mark
from .homework_middleware import UploadLimitMiddleware
from .models import (Account, AttendanceEntry, ClassTeacher, Enrollment, Offering, ReportSignoff,
                     Role, Score, Section, Subject, Term)
from .operations import school_today
from .presentation import attendance_summary, publish_signed, review_digest
from .report_views import MarkForm
from .reports import calculate, class_data
from .security import login_allowed, login_failed, login_succeeded
from .test_reports import prepare_signed


class AuditRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = school_today()
        cls.day = cls.today
        while cls.day.weekday() >= 5:
            cls.day -= timedelta(days=1)
        cls.term = Term.objects.create(name="Audit term", current=True,
            start_date=cls.day-timedelta(days=7), end_date=cls.day)
        cls.section = Section.objects.create(level="SS1", stream="SCIENCE")
        cls.teacher = Account.objects.create(username="teacher", role=Role.TEACHER, is_staff=True)
        cls.principal = Account.objects.create(username="principal", role=Role.PRINCIPAL)
        cls.academic = Account.objects.create(username="academic", role=Role.ACADEMIC)
        cls.students = [Account.objects.create(username=f"student{i}", role=Role.STUDENT) for i in range(3)]
        cls.enrollments = [Enrollment.objects.create(student=u, section=cls.section, term=cls.term) for u in cls.students]
        cls.offering = Offering.objects.create(section=cls.section, term=cls.term, subject=Subject.objects.create(name="Math"))
        cls.offering.teachers.add(cls.teacher)
        ClassTeacher.objects.create(section=cls.section, term=cls.term, teacher=cls.teacher)
        for e, exam in zip(cls.enrollments, [50, 45, 45]):
            Score.objects.create(enrollment=e, offering=cls.offering, test=25, note=8, exam=exam, editor=cls.teacher)

    def test_setup_identity_readonly_only_on_existing_objects(self):
        request = RequestFactory().get("/")
        request.user = self.teacher
        for model, obj, fields in ((Enrollment, self.enrollments[0], {"student", "term", "section"}),
                                   (Offering, self.offering, {"section", "term", "subject"})):
            model_admin = admin.site._registry[model]
            self.assertEqual(set(model_admin.get_readonly_fields(request, obj)), fields)
            self.assertEqual(tuple(model_admin.get_readonly_fields(request, None)), ())

    def test_exact_marks_and_storage_bounds(self):
        self.assertTrue(MarkForm({"test": "18.5000"}).is_valid())
        self.assertFalse(MarkForm({"test": "0.5000000001"}).is_valid())
        with self.assertRaises(ValidationError):
            save_mark(self.teacher, self.enrollments[0], self.offering, {"test": Decimal("30.5")})
        with self.assertRaises(IntegrityError), transaction.atomic():
            Score.objects.filter(enrollment=self.enrollments[0]).update(note=11)

    def test_truncated_csv_is_rejected(self):
        self.client.force_login(self.teacher)
        f = SimpleUploadedFile("marks.csv", b"registration,test,note,exam,reason\nstudent0,20,8\n")
        r = self.client.post(reverse("import-marks", args=[self.offering.pk]), {"file": f})
        self.assertContains(r, "missing columns")
        self.assertEqual(Score.objects.get(enrollment=self.enrollments[0]).test, 25)

    def test_term_bounds_and_summary(self):
        with self.assertRaises(ValidationError):
            save_attendance(self.teacher, self.enrollments[0], self.term.start_date-timedelta(days=1),
                            "present", None, "", "", 0)
        save_attendance(self.teacher, self.enrollments[0], self.day, "present", None, "", "", 0)
        summary = attendance_summary(self.enrollments[0], self.day+timedelta(days=30))
        self.assertEqual(summary["through"], str(self.day))
        self.assertEqual(summary["present"], 1)

    def test_missing_excuse_returns_404(self):
        self.client.force_login(self.academic)
        r = self.client.post(reverse("attendance-decide", args=[99999]), {"decision": "approve", "revision": 1})
        self.assertEqual(r.status_code, 404)

    def test_register_ids_and_readonly_future(self):
        self.client.force_login(self.teacher)
        assignment = ClassTeacher.objects.get(teacher=self.teacher)
        url = reverse("student-register", args=[assignment.pk])
        r = self.client.get(url, {"date": str(self.day)})
        for e in self.enrollments:
            self.assertContains(r, f'id="attendance-{e.pk}-status"')
        r = self.client.get(url, {"date": str(self.day+timedelta(days=7))})
        self.assertNotContains(r, 'name="status"')

    def test_upload_rejected_before_downstream(self):
        factory = RequestFactory()
        downstream = Mock(return_value=HttpResponse("ok"))
        request = factory.post("/admissions/apply/", data=b"x", content_type="multipart/form-data; boundary=x")
        request.META["CONTENT_LENGTH"] = str(3 * 1024 * 1024)
        response = UploadLimitMiddleware(downstream)(request)
        self.assertEqual(response.status_code, 413)
        downstream.assert_not_called()

    def test_login_failures_are_client_scoped(self):
        factory = RequestFactory()
        attacker = factory.get("/", REMOTE_ADDR="192.0.2.1")
        user = factory.get("/", REMOTE_ADDR="192.0.2.2")
        for _ in range(12):
            login_failed(attacker, "student0")
        self.assertFalse(login_allowed(attacker, "student0"))
        self.assertTrue(login_allowed(user, "student0"))
        login_failed(user, "student0")
        login_succeeded(user, "student0")
        self.assertTrue(login_allowed(user, "student0"))

    def test_rank_ties_and_partial_publication_guard(self):
        data = class_data(self.section, self.term)
        results = calculate(data)
        self.assertEqual([results[e.pk]["position"] for e in self.enrollments], [1, 2, 2])
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        def token():
            d = class_data(self.section, self.term)
            return review_digest(d, list(ReportSignoff.objects.filter(enrollment__in=d[0])), self.principal)
        publish_signed(self.principal, self.section, self.term, token())
        Score.objects.filter(enrollment=self.enrollments[1]).update(exam=55)
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        with self.assertRaises(ValidationError):
            publish_signed(self.principal, self.section, self.term, token(), [self.enrollments[1].pk])
        release = publish_signed(self.principal, self.section, self.term, token())
        self.assertEqual(release.reportsnapshot_set.count(), 3)

    def test_mark_revision_is_per_score_and_rejects_stale_edits(self):
        from .grading import score_revision
        self.client.force_login(self.teacher)
        url = reverse("edit-mark", args=[self.offering.pk, self.enrollments[0].pk])
        form = self.client.get(url).context["form"]
        revision = form.initial["revision"]
        score = Score.objects.get(enrollment=self.enrollments[0])
        self.assertEqual(revision, score_revision(score, self.enrollments[0].pk, self.offering.pk))
        Score.objects.filter(enrollment=self.enrollments[1]).update(test=20)
        payload = {"test": 26, "note": 8, "exam": 50, "revision": revision}
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        self.assertEqual(self.client.post(url, payload).status_code, 409)
        score.refresh_from_db()
        self.assertEqual(score.test, 26)

    def test_staff_report_listing_is_scoped(self):
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        data = class_data(self.section, self.term)
        token = review_digest(data, list(ReportSignoff.objects.filter(enrollment__in=data[0])), self.principal)
        publish_signed(self.principal, self.section, self.term, token)
        self.client.force_login(self.teacher)
        response = self.client.get(reverse("staff-reports"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "student0")
        other = Account.objects.create(username="other-teacher", role=Role.TEACHER)
        self.client.force_login(other)
        response = self.client.get(reverse("staff-reports"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "student0")

    def test_forwarded_address_requires_trusted_proxy(self):
        from django.test import override_settings
        from .security import client_address
        request = RequestFactory().get("/", REMOTE_ADDR="192.0.2.1", HTTP_X_REAL_IP="198.51.100.9")
        with override_settings(SHIS_TRUSTED_PROXY_IPS=("127.0.0.1",)):
            self.assertEqual(client_address(request), "192.0.2.1")
            request.META["REMOTE_ADDR"] = "127.0.0.1"
            self.assertEqual(client_address(request), "198.51.100.9")

    def test_gradebook_row_saves_zero_and_preserves_other_rows(self):
        self.client.force_login(self.teacher)
        page = self.client.get(reverse("marks", args=[self.offering.pk]))
        self.assertContains(page, 'data-gradebook')
        row = page.context["rows"][0]
        revision = row["form"].initial["revision"]
        url = reverse("edit-mark", args=[self.offering.pk, self.enrollments[0].pk])
        payload = {"test": "0", "note": "8", "exam": "50", "revision": revision}
        response = self.client.post(url, payload, headers={"X-Gradebook-Row": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Gradebook-Row"], "1")
        self.assertContains(response, 'data-missing="0"')
        self.assertContains(response, 'name="test" value="0"')
        self.assertEqual(Score.objects.get(enrollment=self.enrollments[0]).test, 0)
        self.assertEqual(Score.objects.get(enrollment=self.enrollments[1]).test, 25)
        stale = self.client.post(url, payload, headers={"X-Gradebook-Row": "1"})
        self.assertContains(stale, "These marks changed", status_code=409)

    def test_native_gradebook_post_and_broadsheet_permissions(self):
        self.client.force_login(self.teacher)
        url = reverse("edit-mark", args=[self.offering.pk, self.enrollments[0].pk])
        revision = self.client.get(url).context["form"].initial["revision"]
        self.assertEqual(self.client.post(url, {"test": "20.5", "note": "8", "exam": "50",
                                                "revision": revision}).status_code, 302)
        sheet = reverse("broadsheet", args=[self.section.pk, self.term.pk])
        self.assertEqual(self.client.get(sheet).status_code, 403)
        self.client.force_login(self.principal)
        response = self.client.get(sheet)
        self.assertContains(response, "Draft broadsheet")
        self.assertContains(response, "student0")
