from datetime import date
from io import BytesIO

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook
from PIL import Image

from . import biodata
from .models import (Account, BiodataRequest, ClassTeacher, EmergencyContact, Enrollment, GuardianDetail, GuardianLink,
                     Role, Section, StaffProfile, StudentProfile, Term)


def image_bytes():
    output = BytesIO()
    Image.new("RGB", (32, 40), "blue").save(output, "PNG")
    return output.getvalue()


class BiodataTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        def user(name, role):
            return Account.objects.create_user(username=name, first_name=name, last_name="Example", role=role)
        cls.super = Account.objects.create_superuser(username="super", password="Long-test-password-123!", role=Role.ADMIN)
        cls.reg = user("registrar", Role.REGISTRAR)
        cls.principal = user("principal", Role.PRINCIPAL)
        cls.teacher = user("teacher", Role.TEACHER)
        cls.admin = user("admin", Role.ADMIN)
        cls.student = user("student", Role.STUDENT)
        cls.other = user("other", Role.STUDENT)
        cls.parent = user("parent", Role.GUARDIAN)
        cls.term = Term.objects.create(name="Term", current=True)
        cls.section = Section.objects.create(level="p4", stream="general")
        cls.section2 = Section.objects.create(level="ss3", stream="science")
        Enrollment.objects.create(student=cls.student, term=cls.term, section=cls.section)
        Enrollment.objects.create(student=cls.other, term=cls.term, section=cls.section2)
        ClassTeacher.objects.create(teacher=cls.teacher, term=cls.term, section=cls.section)
        cls.link = GuardianLink.objects.create(guardian=cls.parent, student=cls.student, verified_by=cls.reg)
        cls.profile = StudentProfile.objects.create(student=cls.student, photo=image_bytes(), birth_date=date(2012, 1, 1),
            gender="Female", address="Private address", admission_date=date(2020, 1, 1))
        GuardianDetail.objects.create(profile=cls.profile, name="Private guardian", relationship="Mother",
            phone="08012345678", address="Private guardian address", guardian_link=cls.link)
        for n in (1, 2):
            EmergencyContact.objects.create(profile=cls.profile, priority=n, name=f"Contact {n}", relationship="Relative",
                phone="08012345678", authorized_by_guardian="Guardian")
        StaffProfile.objects.create(staff=cls.teacher, staff_number="STAFF-01", photo=image_bytes(), department="Science",
            job_title="Teacher", phone="08012345678", email="teacher@example.com", address="Staff private address",
            gender="Female", birth_date=date(1985, 1, 1), employment_date=date(2010, 1, 1),
            emergency_name="Adult", emergency_relationship="Sibling", emergency_phone="08012345679")

    def url(self, name, kind="student", target=None, *extra):
        return reverse(name, args=[kind, (target or self.student).pk, *extra])

    def test_summary_and_completeness(self):
        from .biodata_views import summary_data
        summary = summary_data()
        self.assertEqual(summary["students"], 2)
        self.assertEqual(summary["student_incomplete"], 1)
        self.assertIn(("Science", 1), summary["departments"])
        self.client.force_login(self.principal)
        response = self.client.get(reverse("biodata-dashboard"))
        self.assertContains(response, "Students by class")
        self.assertNotContains(response, "Private address")
        self.assertEqual(self.client.get(self.url("biodata-detail")).status_code, 404)
        self.assertEqual(self.client.get(self.url("biodata-export", "student", self.student, "pdf")).status_code, 403)

    def test_scoped_views_and_photos(self):
        self.client.force_login(self.teacher)
        response = self.client.get(self.url("biodata-detail"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Private address")
        self.assertEqual(self.client.get(self.url("biodata-photo")).status_code, 200)
        self.assertEqual(self.client.get(self.url("biodata-detail", "student", self.other)).status_code, 404)
        self.client.force_login(self.parent)
        self.assertContains(self.client.get(self.url("biodata-detail")), "Private address")
        self.link.revoked_at = timezone.now()
        self.link.save()
        self.assertEqual(self.client.get(self.url("biodata-photo")).status_code, 404)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url("biodata-detail")).status_code, 404)

    def test_management_and_exports(self):
        self.client.force_login(self.reg)
        self.assertEqual(self.client.get(self.url("biodata-edit", "staff", self.teacher)).status_code, 403)
        for fmt in ("pdf", "xlsx"):
            response = self.client.get(self.url("biodata-export", "student", self.student, fmt))
            self.assertEqual(response.status_code, 200)
            self.assertIn("no-store", response["Cache-Control"])
            if fmt == "pdf":
                self.assertTrue(response.content.startswith(b"%PDF"))
            else:
                book = load_workbook(BytesIO(response.content))
                self.assertEqual(book.active.title, "Biodata")
                self.assertTrue(book.active._images)
        self.client.force_login(self.super)
        self.assertEqual(self.client.get(self.url("biodata-export", "staff", self.teacher, "xlsx")).status_code, 200)
        self.client.force_login(self.principal)
        self.assertEqual(self.client.get(reverse("biodata-summary-export", args=["xlsx"])).status_code, 200)

    def test_correction_approval_and_stale_request(self):
        self.client.force_login(self.student)
        data = {"first_name": "student", "last_name": "Example", "birth_date": "2012-01-01", "gender": "Female",
                "address": "New address", "admission_date": "2020-01-01", "reason": "Moved"}
        self.assertEqual(self.client.post(self.url("biodata-request"), data).status_code, 302)
        item = BiodataRequest.objects.get()
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.address, "Private address")
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("biodata-review", args=[item.pk])).status_code, 403)
        self.client.force_login(self.reg)
        response = self.client.post(reverse("biodata-review", args=[item.pk]), {"decision": "approve", "note": "Verified"})
        self.assertEqual(response.status_code, 302)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.address, "New address")
        with self.assertRaises(ValidationError):
            biodata.review(self.reg, item.pk, True, "Again")
        item = BiodataRequest.objects.create(target=self.student, requester=self.parent, kind="student",
            base_hash=biodata.fingerprint(self.student, "student"), changes={"address": "Another"}, reason="Move")
        self.link.revoked_at = timezone.now()
        self.link.save()
        with self.assertRaises(ValidationError):
            biodata.review(self.reg, item.pk, True, "Verified")

    def test_photo_request_and_other_changes(self):
        self.client.force_login(self.parent)
        upload = SimpleUploadedFile("photo.png", image_bytes(), content_type="image/png")
        data = {"first_name": "student", "last_name": "Example", "birth_date": "2012-01-01", "gender": "Female",
                "address": "Private address", "admission_date": "2020-01-01", "reason": "New photo", "photo": upload,
                "other_changes": "Please verify the backup contact."}
        self.assertEqual(self.client.post(self.url("biodata-request"), data).status_code, 302)
        item = BiodataRequest.objects.get()
        self.client.force_login(self.reg)
        self.assertEqual(self.client.get(reverse("biodata-request-photo", args=[item.pk])).status_code, 200)
        with self.assertRaises(ValidationError):
            biodata.review(self.reg, item.pk, True, "Verified")
        biodata.review(self.reg, item.pk, True, "Verified", other_confirmed=True)

    def test_staff_management_and_stale_request(self):
        self.client.force_login(self.super)
        url = self.url("biodata-edit", "staff", self.teacher)
        data = {"first_name": "teacher", "last_name": "Example", "staff_number": "STAFF-01",
                "birth_date": "1985-01-01", "gender": "Female", "address": "Staff private address",
                "phone": "08012345678", "email": "teacher@example.com", "department": "Science",
                "job_title": "Teacher", "employment_date": "2010-01-01", "emergency_name": "Adult",
                "emergency_relationship": "Sibling", "emergency_phone": "08012345679"}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(self.url("biodata-request", "staff", self.teacher),
            {**{k: v for k, v in data.items() if k != "staff_number"}, "job_title": "Senior Teacher", "reason": "Promotion"}).status_code, 302)
        item = BiodataRequest.objects.get(kind="staff")
        with self.assertRaises(PermissionDenied):
            biodata.review(self.reg, item.pk, True, "Verified")
        self.client.force_login(self.super)
        self.assertEqual(self.client.post(url, {**data, "department": "Mathematics"}).status_code, 302)
        with self.assertRaises(ValidationError):
            biodata.review(self.super, item.pk, True, "Verified")

    def test_excel_treats_user_text_as_text(self):
        from .biodata_exports import excel_bytes
        book = load_workbook(BytesIO(excel_bytes("Test", [("Name", "=1+1")])))
        self.assertEqual(book.active["B3"].data_type, "s")
        self.assertEqual(book.active["B3"].value, "=1+1")
