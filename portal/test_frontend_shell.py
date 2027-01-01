from django.test import TestCase
from django.urls import reverse


class FrontendShellTests(TestCase):
    def test_public_homepage_school_copy_and_links(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, "Where Brilliance Is Built, and Quality Education Meets True Affordability")
        self.assertContains(response, "Our Mission")
        self.assertContains(response, "Why Choose Us")
        self.assertContains(response, "Dedicated, Passionate Teachers")
        self.assertContains(response, f'href="{reverse("admission-apply")}"')
        self.assertContains(response, f'href="{reverse("about")}"')
        self.assertContains(response, "public-home.css")
        self.assertNotContains(response, "glass-atmosphere.js")

    def test_signin_has_progressive_enhancements_and_csrf(self):
        response = self.client.get(reverse("signin"))
        self.assertContains(response, 'src="/static/glass-atmosphere.js"')
        self.assertContains(response, '<glass-atmosphere aria-hidden="true">')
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
