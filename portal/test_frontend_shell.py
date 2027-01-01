from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model


class FrontendShellTests(TestCase):
    def test_selection_styles_loaded_in_portal_and_admin(self):
        self.assertContains(self.client.get(reverse("signin")), "selection-controls.css")
        user = get_user_model().objects.create_superuser(username="selection-admin", password="test-password-123")
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse("admin:index")), "selection-controls.css")

    def test_school_information_and_contact_links(self):
        about = self.client.get(reverse("about"))
        for heading in ("Who We Are", "Our Mission", "Our Vision", "Our Approach to Education", "What Parents Can Expect"):
            self.assertContains(about, heading)
        admissions = self.client.get(reverse("admissions"))
        self.assertContains(admissions, "How to Enroll")
        self.assertContains(admissions, "Frequently Asked Questions")
        self.assertContains(admissions, f'href="{reverse("admission-apply")}"')
        self.assertContains(admissions, f'{reverse("contact")}#school-visit')
        contact = self.client.get(reverse("contact"))
        self.assertContains(contact, "mailto:standardheightinternationalsch@gmail.com")
        self.assertContains(contact, "tel:+2349132623991")
        self.assertContains(contact, "https://wa.me/2349093610545")

    def test_public_homepage_school_copy_and_links(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, "Where Brilliance Is Built, and Quality Education Meets True Affordability")
        self.assertContains(response, "Our Mission")
        self.assertContains(response, "Why Choose Us")
        self.assertContains(response, "Dedicated, Passionate Teachers")
        self.assertContains(response, f'href="{reverse("admissions")}"')
        self.assertContains(response, f'href="{reverse("about")}"')
        self.assertContains(response, "public-home.css")
        self.assertNotContains(response, "glass-atmosphere.js")

    def test_signin_has_solid_panel_and_csrf(self):
        response = self.client.get(reverse("signin"))
        self.assertNotContains(response, "glass-atmosphere.js")
        self.assertContains(response, "signin-card")
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, 'data-password-toggle hidden')
        for role in ("admin", "teacher", "student", "parent", "bursar"):
            self.assertContains(response, f'value="{role}"')

    def test_public_pages_do_not_load_shader(self):
        for name in ("home", "about", "admissions", "contact"):
            with self.subTest(name=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "glass-atmosphere.js")

    def test_invalid_credentials_keep_accessible_error(self):
        response = self.client.post(reverse("signin"), {
            "username": "unknown", "password": "wrong", "role_hint": "teacher",
        })
        self.assertContains(response, 'role="alert"')
        self.assertContains(response, "The sign-in details were not accepted.")
        self.assertEqual(response.context["role_hint"], "teacher")
