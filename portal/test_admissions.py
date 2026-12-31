from datetime import timedelta
from io import BytesIO

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from . import admissions as service
from .models import (Account, AdmissionApplication, AdmissionEvent, AdmissionIntake, AdmissionPolicy, AdmissionPurgeLog,
                     AdmissionRevision, Enrollment, Role, Section, Term)


class AdmissionsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Account.objects.create(username="super", role=Role.ADMIN, is_staff=True, is_superuser=True)
        cls.reviewer = Account.objects.create(username="reviewer", role=Role.ACADEMIC, is_staff=True)
        cls.registrar = Account.objects.create(username="registrar", role=Role.REGISTRAR, is_staff=True)
        cls.other = Account.objects.create(username="other", role=Role.TEACHER)
        cls.student = Account.objects.create(username="student", role=Role.STUDENT)
        cls.section = Section.objects.create(level="SS1", stream="SCIENCE")
        cls.term = Term.objects.create(name="Admissions term", current=True)
        cls.intake = AdmissionIntake.objects.create(section=cls.section, term=cls.term, accepting=True)
        service.set_access(cls.admin, cls.reviewer, True)

    def image(self):
        output = BytesIO()
        Image.new("RGB", (80, 90), "white").save(output, "PNG")
        return SimpleUploadedFile("photo.png", output.getvalue(), content_type="image/png")

    def fields(self):
        return {"intake": self.intake.pk, "first_name": "Sample", "last_name": "Applicant",
                "birth_date": "2012-01-02", "gender": "Female", "previous_school": "Sample School",
                "guardian_name": "Sample Guardian", "guardian_phone": "+2348012345678",
                "guardian_email": "sample@example.com", "consent": "on"}

    def submit(self):
        url = reverse("admission-apply")
        token = self.client.get(url).context["submission_token"]
        response = self.client.post(url, {**self.fields(), "photo": self.image(), "submission_token": token})
        self.assertContains(response, "Application received")
        return response.context["application"], response.context["code"], token

    def test_complete_journey_and_permissions(self):
        app, code, token = self.submit()
        self.assertNotEqual(app.code_digest, code)
        self.assertEqual(Enrollment.objects.count(), 0)
        self.assertContains(self.client.get(reverse("admission-status")), "Awaiting review")
        self.assertContains(self.client.post(reverse("admission-apply"), {
            **self.fields(), "photo": self.image(), "submission_token": token}), "already submitted")
        self.assertEqual(AdmissionApplication.objects.count(), 1)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("admission-detail", args=[app.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("admission-photo", args=[app.pk, 1])).status_code, 403)
        self.client.force_login(self.reviewer)
        self.assertEqual(self.client.get(reverse("admission-detail", args=[app.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("admission-photo", args=[app.pk, 1])).status_code, 200)
        self.assertEqual(self.client.post(reverse("admission-detail", args=[app.pk]), {
            "revision": 1, "action": "changes", "message": "Please correct the phone number."}).status_code, 302)
        self.client.logout()
        self.assertEqual(self.client.post(reverse("admission-status-login"), {
            "reference": app.reference, "code": code}).status_code, 302)
        self.assertContains(self.client.get(reverse("admission-status")), "correct the phone")
        corrected = self.fields()
        corrected.pop("consent")
        corrected["guardian_phone"] = "+2348012345679"
        self.assertEqual(self.client.post(reverse("admission-correct"), {**corrected, "revision": 1}).status_code, 302)
        self.assertEqual(app.revisions.count(), 2)
        self.assertContains(self.client.get(reverse("admission-status")), "Awaiting review")
        with self.assertRaises(ValidationError):
            service.decide(self.reviewer, app.pk, 1, "approve", "")
        service.decide(self.reviewer, app.pk, 2, "approve", "Welcome.")
        app.refresh_from_db()
        self.assertEqual(app.status, "approved")
        with self.assertRaises(PermissionDenied):
            service.register(self.reviewer, app.pk, 2, True)
        self.client.force_login(self.registrar)
        self.assertEqual(self.client.post(reverse("admission-register", args=[app.pk]), {"revision": 2}).status_code, 200)
        response = self.client.post(reverse("admission-register", args=[app.pk]), {"revision": 2, "verified": "on"})
        self.assertContains(response, "Student registered")
        account = response.context["account"]
        activation_code = response.context["code"]
        self.assertTrue(account.username.startswith("SHIS/SS1/SCIENCE/"))
        self.assertFalse(account.has_usable_password())
        self.assertTrue(Enrollment.objects.filter(student=account, term=self.term).exists())
        with self.assertRaises(ValidationError):
            service.register(self.registrar, app.pk, 2, True)
        self.assertEqual(Enrollment.objects.count(), 1)
        self.assertTrue(AdmissionEvent.objects.filter(application=app, action="registered").exists())
        self.client.logout()
        password = "Sample-strong-password-849!"
        self.assertEqual(self.client.post(reverse("redeem"), {"identifier": account.username, "code": activation_code,
            "new_password1": password, "new_password2": password}).status_code, 302)
        account.refresh_from_db()
        self.assertTrue(account.check_password(password))
        self.assertContains(self.client.post(reverse("redeem"), {"identifier": account.username, "code": activation_code,
            "new_password1": password, "new_password2": password}), "invalid or expired")

    def test_code_reset_and_revoked_staff(self):
        app, code, _ = self.submit()
        service.set_access(self.admin, self.reviewer, False)
        self.client.force_login(self.reviewer)
        self.assertEqual(self.client.get(reverse("admission-detail", args=[app.pk])).status_code, 403)
        with self.assertRaises(PermissionDenied):
            service.set_access(self.registrar, self.other, True)
        with self.assertRaises(PermissionDenied):
            service.rotate_code(self.registrar, app.pk)
        new_code = service.rotate_code(self.admin, app.pk)
        self.client.logout()
        self.assertContains(self.client.post(reverse("admission-status-login"), {
            "reference": app.reference, "code": code}), "incorrect")
        self.assertEqual(self.client.post(reverse("admission-status-login"), {
            "reference": app.reference, "code": new_code}).status_code, 302)
        service.rotate_code(self.admin, app.pk)
        self.assertEqual(self.client.get(reverse("admission-status")).status_code, 403)

    def test_upload_validation_csrf_and_closed_intake(self):
        url = reverse("admission-apply")
        token = self.client.get(url).context["submission_token"]
        bad = SimpleUploadedFile("fake.png", b"<script>bad</script>", content_type="image/png")
        response = self.client.post(url, {**self.fields(), "photo": bad, "submission_token": token})
        self.assertIn("photo", response.context["form"].errors)
        self.intake.accepting = False
        self.intake.save()
        response = self.client.post(url, {**self.fields(), "photo": self.image(), "submission_token": token})
        self.assertEqual(AdmissionApplication.objects.count(), 0)
        self.assertContains(response, "closed")
        csrf = Client(enforce_csrf_checks=True)
        self.assertEqual(csrf.post(url, {}).status_code, 403)

    def test_retention_requires_policy_and_superadmin(self):
        app, _, _ = self.submit()
        service.decide(self.reviewer, app.pk, 1, "reject", "No place available.")
        self.client.force_login(self.registrar)
        self.assertEqual(self.client.get(reverse("admission-detail", args=[app.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("admission-photo", args=[app.pk, 1])).status_code, 403)
        self.assertEqual(self.client.post(reverse("admission-contact", args=[app.pk]), {
            "channel": "phone", "note": "Guardian informed."}).status_code, 302)
        self.assertTrue(app.events.filter(action="contact phone", staff_note="Guardian informed.").exists())
        self.assertNotContains(self.client.get(reverse("admission-status")), "Guardian informed.")
        with self.assertRaises(PermissionDenied):
            service.record_contact(self.other, app.pk, "phone", "")
        with self.assertRaises(ValidationError):
            service.purge_rejected(self.admin)
        with self.assertRaises(PermissionDenied):
            service.purge_rejected(self.registrar)
        AdmissionPolicy.objects.create(pk=1, retention_days=30)
        self.assertEqual(service.purge_rejected(self.admin), 0)
        AdmissionApplication.objects.filter(pk=app.pk).update(decided_at=timezone.now()-timedelta(days=31))
        self.assertEqual(service.purge_rejected(self.admin), 1)
        self.assertFalse(AdmissionRevision.objects.exists())
        self.assertEqual(AdmissionPurgeLog.objects.latest("pk").count, 1)

    def test_assisted_submission_and_settings(self):
        self.client.force_login(self.registrar)
        url = reverse("admission-assisted")
        token = self.client.get(url).context["submission_token"]
        response = self.client.post(url, {**self.fields(), "photo": self.image(), "submission_token": token})
        self.assertContains(response, "Application received")
        app = response.context["application"]
        self.assertTrue(app.events.filter(actor=self.registrar, action="submitted").exists())
        self.assertNotIn("admission_access", self.client.session)
        self.assertEqual(self.client.post(reverse("admission-settings"), {
            "mode": "access", "account": self.other.pk, "active": "on"}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse("admission-settings"), {
            "mode": "policy", "retention_days": 90}).status_code, 302)
        self.assertEqual(AdmissionPolicy.objects.get(pk=1).retention_days, 90)
