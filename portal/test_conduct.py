from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

from .conduct import TRAITS, reissue_conduct, save_draft
from .models import (Account, ClassTeacher, ConductReissue, Enrollment, GuardianLink, Offering, ReportHold,
                     ReportSignoff, ReportSnapshot, Role, Score, Section, Subject, Term)
from .operations import school_today
from .presentation import publish_signed, review_digest
from .reports import class_data
from .test_reports import prepare_signed


class ConductTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.term = Term.objects.create(name="Conduct term", start_date=school_today()-timedelta(days=7))
        cls.section = Section.objects.create(level="P4", stream="GENERAL")
        cls.teacher = Account.objects.create(username="class", role=Role.TEACHER)
        cls.other = Account.objects.create(username="other", role=Role.TEACHER)
        cls.principal = Account.objects.create(username="principal", role=Role.PRINCIPAL)
        cls.parent = Account.objects.create(username="parent", role=Role.GUARDIAN)
        cls.student = Account.objects.create(username="student", role=Role.STUDENT)
        cls.enrollment = Enrollment.objects.create(student=cls.student, section=cls.section, term=cls.term)
        ClassTeacher.objects.create(section=cls.section, term=cls.term, teacher=cls.teacher)
        offering = Offering.objects.create(section=cls.section, term=cls.term, subject=Subject.objects.create(name="Math"))
        cls.score = Score.objects.create(enrollment=cls.enrollment, offering=offering, test=25, note=8, exam=50,
                                         editor=cls.teacher)
        GuardianLink.objects.create(guardian=cls.parent, student=cls.student, verified_by=cls.principal)
        cls.ratings = {key: 4 for key, _ in TRAITS}

    def token(self):
        data = class_data(self.section, self.term)
        return review_digest(data, list(ReportSignoff.objects.filter(enrollment__in=data[0])), self.principal)

    def test_required_and_scoped(self):
        with self.assertRaises(PermissionDenied):
            save_draft(self.other, self.enrollment, self.ratings, "Comment", 0)
        with self.assertRaises(ValidationError):
            save_draft(self.teacher, self.enrollment, {"respect": 6}, "", 0)
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        from .models import TermConduct
        TermConduct.objects.filter(enrollment=self.enrollment).update(ratings={"respect": 3})
        with self.assertRaises(ValidationError):
            publish_signed(self.principal, self.section, self.term, self.token())
        url = reverse("teacher-conduct", args=[self.enrollment.pk])
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_conduct_only_reissue_preserves_approved_content(self):
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        release = publish_signed(self.principal, self.section, self.term, self.token())
        original = ReportSnapshot.objects.get(release=release, student=self.student)
        old_content = original.content
        self.score.exam = 59
        self.score.save()
        ratings = {**self.ratings, "respect": 5}
        with self.assertRaises(ValidationError):
            reissue_conduct(self.teacher, self.enrollment, ratings, "Improved", 1, original.pk, "")
        with self.assertRaises(PermissionDenied):
            reissue_conduct(self.other, self.enrollment, ratings, "Improved", 1, original.pk, "Correction")
        newer = reissue_conduct(self.teacher, self.enrollment, ratings, "Improved", 1, original.pk, "Reviewed record")
        updated = ReportSnapshot.objects.get(release=newer, student=self.student)
        original.refresh_from_db()
        self.assertEqual(original.content, old_content)
        self.assertEqual({k: v for k, v in updated.result.items() if k != "conduct"},
                         {k: v for k, v in original.result.items() if k != "conduct"})
        self.assertEqual(newer.approver_id, release.approver_id)
        self.assertEqual(ConductReissue.objects.get(snapshot=updated).previous, original)
        with self.assertRaises(ValidationError):
            reissue_conduct(self.teacher, self.enrollment, self.ratings, "Again", 2, original.pk, "Stale")
        self.client.force_login(self.parent)
        pdf = reverse("report-pdf", args=[newer.pk, self.student.pk])
        self.assertEqual(self.client.get(pdf).status_code, 200)
        self.assertEqual(self.client.get(reverse("report-pdf", args=[release.pk, self.student.pk])).status_code, 403)
        ReportHold.objects.create(student=self.student, term=self.term, actor=self.principal, reason="Fees")
        self.assertEqual(self.client.get(pdf).status_code, 403)
