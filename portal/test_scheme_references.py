import hashlib
import json
import tempfile
from io import StringIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Account, Enrollment, GuardianLink, Offering, Role, SchemeReference, Section, Subject, Syllabus, Term


class SchemeReferenceTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.settings = override_settings(MEDIA_ROOT=self.root / "media")
        self.settings.enable()
        self.addCleanup(self.settings.disable)
        self.academic = Account.objects.create_user("academic", role=Role.ACADEMIC)
        self.student = Account.objects.create_user("student", role=Role.STUDENT)
        self.other = Account.objects.create_user("other", role=Role.STUDENT)
        self.parent = Account.objects.create_user("parent", role=Role.GUARDIAN)
        self.term = Term.objects.create(name="First term", current=True)
        self.section = Section.objects.create(level="JSS1", stream="GENERAL")
        self.other_section = Section.objects.create(level="SS1", stream="SCIENCE")
        self.subject = Subject.objects.create(name="Mathematics")
        self.offering = Offering.objects.create(section=self.section, term=self.term, subject=self.subject)
        self.other_offering = Offering.objects.create(section=self.other_section, term=self.term, subject=self.subject)
        Enrollment.objects.create(student=self.student, section=self.section, term=self.term)
        Enrollment.objects.create(student=self.other, section=self.other_section, term=self.term)
        GuardianLink.objects.create(guardian=self.parent, student=self.student, verified_by=self.academic)
        self.pdf = b"%PDF-1.4\nSample scheme"
        self.reference = SchemeReference(level="JSS1", subject="MATHEMATICS", term_number=1,
                                         start_page=10, end_page=10, sha256=hashlib.sha256(self.pdf).hexdigest())
        self.reference.file.save("sample.pdf", ContentFile(self.pdf), save=True)

    def test_review_publish_and_profile_access(self):
        publish = reverse("scheme-reference-publish", args=[self.reference.pk])
        preview = reverse("scheme-reference-preview", args=[self.reference.pk])
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(preview).status_code, 403)
        self.assertEqual(self.client.post(publish, {"offering": self.offering.pk, "confirmed": 1}).status_code, 403)
        self.client.force_login(self.academic)
        self.assertEqual(self.client.get(preview).status_code, 200)
        self.assertContains(self.client.post(publish, {"offering": self.other_offering.pk, "confirmed": 1}),
                            "Select a valid choice")
        self.assertContains(self.client.post(publish, {"offering": self.offering.pk}), "required")
        self.assertEqual(self.client.post(publish, {"offering": self.offering.pk, "confirmed": 1}).status_code, 302)
        syllabus = Syllabus.objects.get(offering=self.offering)
        self.assertContains(self.client.post(publish, {"offering": self.offering.pk, "confirmed": 1}),
                            "already has a published syllabus")
        url = reverse("student-profile-syllabus", args=[self.student.pk, syllabus.pk])
        self.client.force_login(self.parent)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(reverse("student-profile", args=[self.student.pk])).status_code, 200)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(reverse("student-profile-syllabus", args=[self.other.pk, syllabus.pk])).status_code, 404)

    def test_import_validates_and_is_idempotent(self):
        pack = self.root / "pack"
        pack.mkdir()
        (pack / "sample.pdf").write_bytes(self.pdf)
        row = {"level": "JSS1", "subject": "MATHEMATICS", "term": 1, "start_page": 10, "end_page": 10,
               "file": "sample.pdf", "sha256": hashlib.sha256(self.pdf).hexdigest()}
        manifest = pack / "manifest.json"
        manifest.write_text(json.dumps([row]), encoding="utf-8")
        call_command("import_scheme_pack", pack, dry_run=True, stdout=StringIO())
        call_command("import_scheme_pack", pack, stdout=StringIO())
        call_command("import_scheme_pack", pack, stdout=StringIO())
        self.assertEqual(SchemeReference.objects.count(), 1)
        row["file"] = "../sample.pdf"
        manifest.write_text(json.dumps([row]), encoding="utf-8")
        with self.assertRaises(CommandError):
            call_command("import_scheme_pack", pack, stdout=StringIO())
