from datetime import timedelta
from io import StringIO
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .models import AccessCode, Account, AuditEvent, Enrollment, Offering, Role, Section, Term


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class FoundationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with TemporaryDirectory() as directory, override_settings(DATA_DIR=directory):
            for _ in range(2):
                call_command("seed_demo", stdout=StringIO())
        cls.student = Account.objects.get(username="SHIS/SS1/SCIENCE/0042")
        cls.teacher = Account.objects.get(username="teacher.ada")
        cls.registrar = Account.objects.get(username="registrar.demo")
        cls.primary = Account.objects.get(username="primary.demo")
        cls.backup = Account.objects.get(username="backup.demo")
        cls.offering = Offering.objects.get(teachers=cls.teacher)

    def test_repeatable_seed_and_public_navigation(self):
        self.assertEqual(Account.objects.count(), 9)
        self.assertEqual(Enrollment.objects.count(), 4)
        for path in ["/", "/about/", "/admissions/", "/contact/", "/sign-in/", "/activate/"]:
            self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get("/portal/").status_code, 302)

    def test_double_submit_csrf(self):
        self.assertEqual(Client(enforce_csrf_checks=True).post("/sign-in/", {}).status_code, 403)

    def test_login_attempt_limit(self):
        for _ in range(12):
            self.assertEqual(self.client.post("/sign-in/", {"username": "missing", "password": "wrong"}).status_code, 200)
        self.assertEqual(self.client.post("/sign-in/", {"username": "missing", "password": "wrong"}).status_code, 429)

    def test_signin_role_hint_does_not_select_an_account_role(self):
        self.teacher.set_password("Fictional-portal-password!")
        self.teacher.save(update_fields=["password"])
        data = {"username": self.teacher.username, "role_hint": "parent"}
        invalid = self.client.post("/sign-in/", {**data, "password": "incorrect"})
        self.assertContains(invalid, "The sign-in details were not accepted.")
        self.assertEqual(invalid.context["role_hint"], "parent")
        self.assertEqual(self.client.post("/sign-in/", data).context["form"].errors["password"],
                         ["This field is required."])
        valid = self.client.post("/sign-in/", {**data, "password": "Fictional-portal-password!"})
        self.assertRedirects(valid, "/portal/")
        self.assertEqual(self.client.get("/portal/").wsgi_request.user.role, Role.TEACHER)

    def test_registrar_cannot_enroll_a_teacher(self):
        self.client.force_login(self.registrar)
        response = self.client.post("/admin/portal/enrollment/add/", {
            "student": self.teacher.pk, "term": self.offering.term_id, "section": self.offering.section_id})
        self.assertContains(response, "Select a valid choice")
        self.assertFalse(Enrollment.objects.filter(student=self.teacher).exists())

    def test_roster_scopes_for_full_page_fragment_and_filters(self):
        self.client.force_login(self.teacher)
        path = f"/portal/rosters/{self.offering.pk}/"
        for headers in [{}, {"HX-Request": "true"}]:
            page = self.client.get(path, {"q": "Amara"}, headers=headers)
            self.assertContains(page, self.student.username)
            self.assertNotContains(page, "Seyi")
            for other in Offering.objects.exclude(pk=self.offering.pk):
                denied = self.client.get(f"/portal/rosters/{other.pk}/", headers=headers)
                self.assertEqual(denied.status_code, 404)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(path, headers={"HX-Request": "true"}).status_code, 403)
        self.assertNotContains(self.client.get("/portal/?student=999"), "Seyi")
        self.assertEqual(self.client.get("/portal/recovery/").status_code, 403)

    def test_registration_promotion_and_activation(self):
        self.client.force_login(self.registrar)
        section = self.offering.section
        term = self.offering.term
        response = self.client.post("/admin/portal/account/add/", {
            "first_name": "Fictional", "last_name": "Student", "role": "student",
            "entry_section": section.pk, "entry_term": term.pk,
            "is_superuser": "on", "is_staff": "on", "_save": "Save"})
        self.assertEqual(response.status_code, 302)
        account = Account.objects.get(first_name="Fictional")
        self.assertFalse(account.is_superuser or account.is_staff or account.has_usable_password())
        self.assertTrue(account.username.startswith("SHIS/SS1/SCIENCE/"))
        code = self.issue(self.registrar, account)
        self.redeem(account, code)
        term.current = False
        term.save()
        next_term = Term.objects.create(name="Next term", current=True)
        next_class = Section.objects.create(level="SS2", stream="SCIENCE")
        Enrollment.objects.create(student=account, term=next_term, section=next_class)
        self.assertContains(self.client.get("/portal/"), "SS2 Science")
        self.assertEqual(Enrollment.objects.filter(student=account).count(), 2)

    def issue(self, actor, target):
        self.client.force_login(actor)
        result = self.client.post("/portal/recovery/", {"account": target.pk})
        self.assertEqual(result.status_code, 200)
        return result.context["code"]

    def redeem(self, target, code):
        self.client.logout()
        password = "Local-sample-only-93!Sun"
        payload = {"identifier": target.username, "code": code, "new_password1": password, "new_password2": password}
        self.assertEqual(self.client.post("/activate/", payload).status_code, 302)
        self.assertContains(self.client.post("/activate/", payload), "invalid or expired")
        self.assertEqual(self.client.post("/sign-in/", {"username": target.username, "password": password}).status_code, 302)
        self.assertContains(self.client.get("/portal/"), target.first_name)
        self.assertFalse(AuditEvent.objects.filter(action__contains=code).exists())

    def test_reset_exclusions_expiry_and_reissue(self):
        self.client.force_login(self.registrar)
        for target in [self.teacher, self.primary, self.registrar]:
            self.assertEqual(self.client.post("/portal/recovery/", {"account": target.pk}).status_code, 404)
        code = self.issue(self.registrar, self.student)
        AccessCode.objects.update(expires=timezone.now()-timedelta(seconds=1))
        data = {"identifier": self.student.username, "code": code}
        self.assertContains(self.client.post("/activate/", data), "invalid or expired")
        next_code = self.issue(self.registrar, self.student)
        self.assertNotEqual(code, next_code)
        self.assertContains(self.client.post("/activate/", data), "invalid or expired")
        self.student.set_password("old-demo-password")
        self.student.save()
        self.redeem(self.student, next_code)
        self.student.refresh_from_db()
        self.assertFalse(self.student.check_password("old-demo-password"))

    def test_staff_recovery_both_super_admins_and_audit(self):
        for actor, target in [(self.primary, self.teacher), (self.backup, self.registrar)]:
            self.redeem(target, self.issue(actor, target))
            self.assertTrue(AuditEvent.objects.filter(actor=actor, target=target, action="Single-use code issued").exists())

    def test_role_changes_and_positive_and_negative_admin_paths(self):
        target = self.teacher
        for actor, new_role in [(self.primary, "registrar"), (self.backup, "teacher")]:
            self.client.force_login(actor)
            self.assertEqual(self.client.post("/portal/roles/", {"account": target.pk, "role": new_role}).status_code, 302)
            target.refresh_from_db()
            self.assertEqual(target.role, new_role)
            self.assertTrue(AuditEvent.objects.filter(actor=actor, target=target, action__startswith="Role:").exists())
        self.client.force_login(self.registrar)
        self.assertEqual(self.client.get("/admin/").status_code, 200)
        self.assertEqual(self.client.get("/admin/portal/offering/add/").status_code, 200)
        self.assertEqual(self.client.post("/portal/roles/", {"account": self.registrar.pk, "role":"admin"}).status_code, 403)
        self.assertEqual(self.client.post(f"/admin/portal/account/{self.registrar.pk}/change/", {"is_superuser": 1}).status_code, 403)
        result = self.client.post("/admin/portal/account/add/", {"first_name":"Test","role":"registrar","staff_username":"bad"})
        self.assertEqual(result.status_code, 200)
        self.assertFalse(Account.objects.filter(username="bad").exists())
