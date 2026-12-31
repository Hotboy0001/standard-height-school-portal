from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import (Account, AdmissionApplication, AdmissionIntake, AdmissionRevision, AuditEvent, ClassTeacher,
                     EmergencyContact, Enrollment, GuardianDetail, GuardianLink, Offering, Role, Section,
                     StudentProfile, Subject, Term)


def png():
    output = BytesIO()
    Image.new("RGB", (40, 50), "blue").save(output, "PNG")
    return output.getvalue()


class StudentProfileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        def account(name, role):
            return Account.objects.create_user(username=name, role=role, first_name=name)
        cls.registrar = account("registrar", Role.REGISTRAR)
        cls.admin = account("admin", Role.ADMIN)
        cls.teacher = account("class-teacher", Role.TEACHER)
        cls.subject_teacher = account("subject-teacher", Role.TEACHER)
        cls.parent = account("parent", Role.GUARDIAN)
        cls.student = account("student", Role.STUDENT)
        cls.other = account("other", Role.STUDENT)
        cls.term = Term.objects.create(name="Current", current=True)
        cls.section = Section.objects.create(level="ss1", stream="science")
        cls.other_section = Section.objects.create(level="ss2", stream="science")
        Enrollment.objects.create(student=cls.student, term=cls.term, section=cls.section)
        Enrollment.objects.create(student=cls.other, term=cls.term, section=cls.other_section)
        ClassTeacher.objects.create(teacher=cls.teacher, section=cls.section, term=cls.term)
        offering = Offering.objects.create(section=cls.section, term=cls.term, subject=Subject.objects.create(name="Math"))
        offering.teachers.add(cls.subject_teacher)
        cls.link = GuardianLink.objects.create(guardian=cls.parent, student=cls.student, verified_by=cls.registrar)
        cls.profile = StudentProfile.objects.create(student=cls.student, photo=png())
        StudentProfile.objects.create(student=cls.other, photo=png())
        GuardianDetail.objects.create(profile=cls.profile, name="Private Guardian", relationship="Mother",
            phone="08012345678", email="parent@example.com", address="Private Address", guardian_link=cls.link)
        for priority in (1, 2):
            EmergencyContact.objects.create(profile=cls.profile, priority=priority, name=f"Contact {priority}",
                relationship="Relative", phone="08012345678", authorized_by_guardian="Private Guardian")

    def url(self, name, *args):
        return reverse(name, args=args or [self.student.pk])

    def test_scoped_views_and_photo(self):
        for actor in (self.registrar, self.admin, self.teacher, self.subject_teacher, self.parent, self.student):
            self.client.force_login(actor)
            self.assertEqual(self.client.get(self.url("student-profile-photo")).status_code, 200)
            response = self.client.get(self.url("student-profile"))
            self.assertEqual(response.status_code, 200)
            if actor in (self.registrar, self.admin, self.parent):
                self.assertContains(response, "Private Address")
            else:
                self.assertNotContains(response, "Private Address")
            if actor in (self.registrar, self.admin, self.teacher, self.parent):
                self.assertContains(response, "Contact 1")
            else:
                self.assertNotContains(response, "Contact 1")
            if actor not in (self.registrar, self.admin):
                self.assertEqual(self.client.get(self.url("student-profile-photo", self.other.pk)).status_code, 404)
                self.assertEqual(self.client.get(self.url("student-profile-edit")).status_code, 403)
        self.link.revoked_at = timezone.now()
        self.link.revoked_by = self.registrar
        self.link.save()
        self.client.force_login(self.parent)
        self.assertEqual(self.client.get(self.url("student-profile")).status_code, 404)
        self.assertEqual(self.client.get(self.url("student-profile-photo")).status_code, 404)

    def test_photo_validation_and_private_response(self):
        self.client.force_login(self.registrar)
        url = self.url("student-profile-edit")
        bad = SimpleUploadedFile("bad.png", b"<script>bad</script>", content_type="image/png")
        self.assertIn("photo", self.client.post(url, {"photo": bad}).context["form"].errors)
        upload = SimpleUploadedFile("ok.png", png(), content_type="image/png")
        self.assertEqual(self.client.post(url, {"photo": upload}).status_code, 302)
        response = self.client.get(self.url("student-profile-photo"))
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertTrue(AuditEvent.objects.filter(actor=self.registrar, target=self.student).exists())

    def test_contacts_and_guardian_link_validation(self):
        self.client.force_login(self.registrar)
        url = self.url("student-contacts-edit")
        data = {f"{n}-{key}": value for n in (1, 2) for key, value in {
            "name": f"Adult {n}", "relationship": "Relative", "phone": "08012345678",
            "authorized_by_guardian": "Guardian"}.items()}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(self.profile.emergency_contacts.get(priority=2).name, "Adult 2")
        self.assertEqual(self.client.post(url, {**data, "2-phone": "invalid"}).status_code, 200)
        self.assertEqual(self.profile.emergency_contacts.get(priority=2).phone, "08012345678")
        other_link = GuardianLink.objects.create(guardian=self.parent, student=self.other, verified_by=self.registrar)
        response = self.client.post(self.url("student-guardian-new"), {"name": "New", "relationship": "Father",
            "phone": "08012345678", "email": "", "address": "Address", "guardian_link": other_link.pk})
        self.assertIn("guardian_link", response.context["form"].errors)

    def test_admission_import_requires_verification(self):
        intake = AdmissionIntake.objects.create(section=self.section, term=self.term)
        application = AdmissionApplication.objects.create(intake=intake, registered_student=self.other,
            status="registered", submission_key="key", code_digest="x", duplicate_key="x")
        AdmissionRevision.objects.create(application=application, number=1, photo=png(), details={
            "guardian_name": "Admission Guardian", "guardian_phone": "08012345678", "guardian_email": "a@example.com"})
        self.client.force_login(self.registrar)
        url = self.url("student-profile-import", self.other.pk)
        data = {"name": "Admission Guardian", "relationship": "Mother", "phone": "08012345678",
                "email": "a@example.com", "address": "Verified address", "copy_photo": "on"}
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertEqual(self.client.post(url, {**data, "verified": "on"}).status_code, 302)
        profile = StudentProfile.objects.get(student=self.other)
        self.assertTrue(profile.guardian_details.filter(name="Admission Guardian", guardian_link__isnull=True).exists())
        self.assertFalse(GuardianLink.objects.filter(student=self.other).exists())
