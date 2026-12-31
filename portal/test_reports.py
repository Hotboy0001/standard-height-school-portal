from decimal import Decimal
from datetime import timedelta
from io import BytesIO

from django.test import TestCase

from .models import Account, ClassTeacher, Enrollment, Offering, ReportRelease, ReportSignature, ReportSignoff, ReportSnapshot, Role, Score, ScoreChange, Section, Subject, SubjectRemark, Term
from .operations import school_today
from .presentation import default_logo, publish_signed, review_digest, sign_teacher
from .reports import calculate, class_data, fingerprint, grade
from .remarks import save_subject
from .conduct import TRAITS, save_draft
from .models import TermConduct


def prepare_signed(section, term, teacher, principal):
    if not term.start_date:
        term.start_date = school_today() - timedelta(days=7)
        term.save(update_fields=["start_date"])
    ClassTeacher.objects.get_or_create(section=section, term=term, defaults={"teacher": teacher})
    for user in (teacher, principal):
        ReportSignature.objects.get_or_create(owner=user, defaults={"image": default_logo(), "verified_by": user})
    data = class_data(section, term)
    token = fingerprint(data)
    for offering in data[1]:
        if not offering.teachers.exists():
            offering.teachers.add(teacher)
        for subject_teacher in offering.teachers.all():
            for enrollment in data[0]:
                if not SubjectRemark.objects.filter(enrollment=enrollment, offering=offering, teacher=subject_teacher).exists():
                    save_subject(subject_teacher, enrollment, offering, "Good progress in this subject.", 0, "Reviewed correction")
    for enrollment in data[0]:
        if not TermConduct.objects.filter(enrollment=enrollment).exists():
            save_draft(teacher, enrollment, {key: 4 for key, _ in TRAITS}, "Good conduct.", 0)
        sign_teacher(teacher, enrollment, "Steady progress.", token, "Reviewed correction")
    ReportSignoff.objects.filter(enrollment__in=data[0]).update(principal_remark="Well done.")


def signed_release(section, term, teacher, principal):
    prepare_signed(section, term, teacher, principal)
    data = class_data(section, term)
    signoffs = list(ReportSignoff.objects.filter(enrollment__in=data[0]))
    return publish_signed(principal, section, term, review_digest(data, signoffs, principal))


class ReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.term = Term.objects.create(name="Pilot", current=True)
        cls.section = Section.objects.create(level="SS1", stream="SCIENCE")
        cls.teacher = Account.objects.create(username="teacher", role=Role.TEACHER)
        cls.principal = Account.objects.create(username="principal", role=Role.PRINCIPAL)
        cls.offering = Offering.objects.create(term=cls.term, section=cls.section, subject=Subject.objects.create(name="Math"))
        cls.offering.teachers.add(cls.teacher)
        cls.students = []
        for i in range(35):
            user = Account.objects.create(username=f"student{i}", role=Role.STUDENT)
            enrollment = Enrollment.objects.create(student=user, term=cls.term, section=cls.section)
            cls.students.append(enrollment)
            Score.objects.create(enrollment=enrollment, offering=cls.offering, test=30, note=10,
                                 exam=None if i == 34 else 45, editor=cls.teacher)

    def test_gradebook_inline_save_validation_and_row_revisions(self):
        self.client.force_login(self.teacher)
        gradebook = f"/portal/marks/{self.offering.pk}/"
        page = self.client.get(gradebook)
        self.assertContains(page, "1 missing score")
        revisions = {row["enrollment"].pk: row["form"].initial["revision"] for row in page.context["rows"]}
        first, second = self.students[:2]

        def submit(enrollment, test):
            return self.client.post(f"{gradebook}edit/{enrollment.pk}/",
                {"test": test, "note": "0", "exam": "45", "revision": revisions[enrollment.pk]},
                headers={"X-Gradebook-Row": "1"})

        invalid = submit(first, "18.5000000001")
        self.assertEqual(invalid.status_code, 422)
        self.assertContains(invalid, "half mark", status_code=422)
        for enrollment in (first, second):
            saved = submit(enrollment, "18.5")
            self.assertEqual(saved.status_code, 200)
            self.assertEqual(saved["X-Gradebook-Row"], "1")
            score = Score.objects.get(enrollment=enrollment, offering=self.offering)
            self.assertEqual((score.test, score.note), (Decimal("18.5"), Decimal("0")))
        self.assertContains(submit(first, "20"), "Reload gradebook", status_code=409)

    def test_grades_and_incomplete_positions(self):
        self.assertEqual([grade(Decimal(n)) for n in ["39.5", "40", "50", "60", "70"]], ["F", "D", "C", "B", "A"])
        result = calculate(class_data(self.section, self.term))
        self.assertEqual(result[self.students[0].pk]["average"], "85.0")
        self.assertIsNone(result[self.students[0].pk]["position"])
        self.assertTrue(result[self.students[-1].pk]["incomplete"])

    def test_principal_publication_and_correction(self):
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        path = f"/portal/review/{self.section.pk}/{self.term.pk}/"
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(path).status_code, 403)
        self.client.force_login(self.principal)
        page = self.client.get(path)
        token = page.context["fingerprint"]
        self.assertEqual(self.client.post(path+"publish/", {"fingerprint": token}).status_code, 302)
        release = ReportRelease.objects.get()
        self.assertEqual(ReportSnapshot.objects.filter(release=release).count(), 35)
        self.client.force_login(self.students[0].student)
        self.assertEqual(self.client.get(f"/portal/reports/{release.pk}/").status_code, 200)
        self.client.force_login(self.teacher)
        mark_path = f"/portal/marks/{self.offering.pk}/edit/{self.students[-1].pk}/"
        revision = self.client.get(mark_path).context["form"].initial["revision"]
        data = {"test": "30", "note": "10", "exam": "45", "revision": revision}
        self.assertContains(self.client.post(mark_path, data), "required")
        data["reason"] = "Exam script verified"
        self.assertEqual(self.client.post(mark_path, data).status_code, 302)
        self.assertTrue(ScoreChange.objects.filter(reason=data["reason"]).exists())
        self.client.force_login(self.principal)
        self.assertEqual(self.client.post(path+"publish/", {"fingerprint": token}).status_code, 409)
        prepare_signed(self.section, self.term, self.teacher, self.principal)
        new = self.client.get(path).context["fingerprint"]
        self.client.post(path+"publish/", {"fingerprint": new})
        self.assertEqual(ReportRelease.objects.count(), 2)
        self.client.force_login(self.students[0].student)
        self.assertEqual(self.client.get(f"/portal/reports/{release.pk}/").status_code, 403)

    def test_csv_validation_and_teacher_scope(self):
        self.client.force_login(self.teacher)
        path = f"/portal/marks/{self.offering.pk}/upload/"
        def upload(exam):
            return self.client.post(path, {"file": BytesIO(
                f"registration,test,note,exam,reason\nstudent0,18.5,8,{exam},\n".encode())})
        self.assertContains(upload("60.5"), "Row 2")
        self.assertContains(upload("18.25"), "Row 2")
        token = upload("48").context["token"]
        self.assertTrue(token)
        self.assertEqual(self.client.post(path, {"token": token}).status_code, 302)
        self.assertEqual(self.client.post(path, {"token": token}).status_code, 200)
        self.client.force_login(self.students[0].student)
        self.assertEqual(self.client.get(path).status_code, 403)

    def test_primary_and_junior_classes_publish_independently(self):
        for level in ["P4", "P5", "P6", "JSS1", "JSS2", "JSS3", "SS2", "SS3"]:
            section = Section.objects.create(level=level, stream="GENERAL")
            student = Account.objects.create(username=f"{level}-student", role=Role.STUDENT)
            enrollment = Enrollment.objects.create(student=student, term=self.term, section=section)
            offering = Offering.objects.create(section=section, term=self.term, subject=self.offering.subject)
            offering.teachers.add(self.teacher)
            Score.objects.create(enrollment=enrollment, offering=offering, test=25, note=8, exam=48,
                                 editor=self.teacher)
            prepare_signed(section, self.term, self.teacher, self.principal)
            path = f"/portal/review/{section.pk}/{self.term.pk}/"
            self.client.force_login(self.principal)
            token = self.client.get(path).context["fingerprint"]
            self.assertEqual(self.client.post(path+"publish/", {"fingerprint": token}).status_code, 302)
            release = ReportRelease.objects.get(section=section)
            self.client.force_login(student)
            self.assertContains(self.client.get(f"/portal/reports/{release.pk}/"), "81.0")
            self.assertEqual(self.client.get(f"/portal/reports/{release.pk}/",
                                             {"student": self.students[0].student_id}).status_code, 200)
            self.client.force_login(self.students[0].student)
            self.assertEqual(self.client.get(f"/portal/reports/{release.pk}/").status_code, 404)
