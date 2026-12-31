from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from . import announcements as service
from .announcement_delivery import channel_ready, process_delivery
from .models import (Account, Announcement, AnnouncementContact, AnnouncementDelivery, AnnouncementRead,
                     AnnouncementRevision, Enrollment, GuardianLink, Offering, Role, Section, Subject, Term)
from .operations import school_today


class AnnouncementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.principal = Account.objects.create_user("principal", role=Role.PRINCIPAL)
        cls.teacher = Account.objects.create_user("teacher", role=Role.TEACHER)
        cls.other_teacher = Account.objects.create_user("otherteacher", role=Role.TEACHER)
        cls.student = Account.objects.create_user("student", role=Role.STUDENT)
        cls.other = Account.objects.create_user("other", role=Role.STUDENT)
        cls.parent = Account.objects.create_user("parent", role=Role.GUARDIAN)
        cls.term = Term.objects.create(name="Current", current=True)
        cls.a = Section.objects.create(level="p4", stream="a")
        cls.b = Section.objects.create(level="ss3", stream="b")
        Enrollment.objects.create(student=cls.student, term=cls.term, section=cls.a)
        Enrollment.objects.create(student=cls.other, term=cls.term, section=cls.b)
        cls.link = GuardianLink.objects.create(guardian=cls.parent, student=cls.student, verified_by=cls.principal)
        subject = Subject.objects.create(name="Math")
        cls.offering = Offering.objects.create(term=cls.term, section=cls.a, subject=subject)
        cls.offering.teachers.add(cls.teacher)
        Offering.objects.create(term=cls.term, section=cls.b, subject=subject).teachers.add(cls.other_teacher)

    def data(self, **overrides):
        return {"title": "Class notice", "body": "Bring your books.", "urgent": True,
                "expires": school_today() + timedelta(days=5), **overrides}

    def notice(self, whole=False):
        item = Announcement.objects.create(creator=self.principal if whole else self.teacher,
            section=None if whole else self.a, term=None if whole else self.term)
        revision = service.save_revision(self.principal if whole else self.teacher, item, self.data(), True)
        service.approve(self.principal, revision.pk)
        item.refresh_from_db()
        return item, revision

    def test_class_scope_and_guardian_revocation(self):
        item, revision = self.notice()
        for user, visible in [(self.student, True), (self.teacher, True), (self.parent, True),
                              (self.other, False), (self.other_teacher, False)]:
            self.client.force_login(user)
            response = self.client.get(reverse("announcement-feed"))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b"Class notice" in response.content, visible)
        self.link.revoked_at = service.timezone.now()
        self.link.save()
        self.client.force_login(self.parent)
        self.assertNotContains(self.client.get(reverse("announcement-feed")), "Class notice")
        self.assertEqual(self.client.post(reverse("announcement-read", args=[item.pk])).status_code, 404)

    def test_teacher_cannot_target_other_class_or_publish(self):
        self.client.force_login(self.teacher)
        data = {"section": self.b.pk, "offering": "", "title": "Invalid", "body": "Text",
                "expires": self.data()["expires"], "action": "submit"}
        response = self.client.post(reverse("announcement-new"), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Announcement.objects.exists())
        data.update(section=self.a.pk, offering=self.offering.pk)
        self.assertEqual(self.client.post(reverse("announcement-new"), data).status_code, 302)
        revision = AnnouncementRevision.objects.get()
        self.assertEqual(revision.state, "submitted")
        self.assertEqual(self.client.post(reverse("announcement-decide", args=[revision.pk]),
                                          {"action": "approve"}).status_code, 403)
        self.assertEqual(self.client.get(reverse("announcement-review", args=[revision.pk])).status_code, 403)

    def test_revision_approval_and_read_state(self):
        item, first = self.notice()
        self.client.force_login(self.student)
        self.assertContains(self.client.get(reverse("announcement-feed")), "Unread")
        self.client.post(reverse("announcement-read", args=[item.pk]))
        self.assertTrue(AnnouncementRead.objects.filter(user=self.student, revision=first).exists())
        second = service.save_revision(self.teacher, item, self.data(title="Changed"), True)
        self.assertNotContains(self.client.get(reverse("announcement-feed")), "Changed")
        service.approve(self.principal, second.pk)
        self.assertContains(self.client.get(reverse("announcement-feed")), "Changed")
        self.assertContains(self.client.get(reverse("announcement-feed")), "Unread")
        with self.assertRaises(ValidationError):
            service.approve(self.principal, first.pk)
        self.assertEqual(AnnouncementDelivery.objects.filter(revision=second).count(), 6)

    def test_schoolwide_expiry_and_disabled_delivery(self):
        item, revision = self.notice(whole=True)
        self.client.force_login(self.other)
        self.assertContains(self.client.get(reverse("announcement-feed")), "Class notice")
        revision.expires = school_today() - timedelta(days=1)
        revision.save(update_fields=["expires"])
        self.assertNotContains(self.client.get(reverse("announcement-feed")), "Class notice")
        self.assertContains(self.client.get(reverse("announcement-feed") + "?history=1"), "Class notice")
        delivery = AnnouncementDelivery.objects.filter(revision=revision).first()
        with patch("portal.announcement_delivery.send_email") as email, patch("portal.announcement_delivery.send_whatsapp") as wa:
            process_delivery(delivery.pk)
            email.assert_not_called()
            wa.assert_not_called()

    @override_settings(ANNOUNCEMENT_SITE_URL="https://school.example", ANNOUNCEMENT_EMAIL_ENABLED=True,
        ANNOUNCEMENT_EMAIL_ZERO_COST_VERIFIED=True, EMAIL_HOST="smtp.school.example",
        DEFAULT_FROM_EMAIL="school@example.com")
    def test_delivery_rechecks_consent_and_scope(self):
        item, revision = self.notice()
        contact = AnnouncementContact.objects.create(user=self.parent, email="parent@example.com",
            email_verified=True, email_opt_in=True, verified_by=self.principal)
        self.assertTrue(channel_ready("email", contact))
        delivery = AnnouncementDelivery.objects.get(revision=revision, recipient=self.parent, channel="email")
        self.link.revoked_at = service.timezone.now()
        self.link.save()
        with patch("portal.announcement_delivery.send_email") as email:
            process_delivery(delivery.pk)
            email.assert_not_called()
        self.assertFalse(channel_ready("whatsapp", contact))

    @override_settings(ANNOUNCEMENT_SITE_URL="https://school.example", ANNOUNCEMENT_EMAIL_ENABLED=True,
        ANNOUNCEMENT_EMAIL_ZERO_COST_VERIFIED=True, EMAIL_HOST="smtp.school.example",
        DEFAULT_FROM_EMAIL="school@example.com")
    def test_delivery_is_not_duplicated(self):
        item, revision = self.notice()
        AnnouncementContact.objects.create(user=self.parent, email="parent@example.com", email_verified=True,
                                           email_opt_in=True, verified_by=self.principal)
        delivery = AnnouncementDelivery.objects.get(revision=revision, recipient=self.parent, channel="email")
        with patch("portal.announcement_delivery.send_email") as email:
            process_delivery(delivery.pk)
            process_delivery(delivery.pk)
            self.assertEqual(email.call_count, 1)
        delivery.refresh_from_db()
        self.assertEqual(delivery.state, "sent")

    def test_whatsapp_requires_matching_free_template_and_market(self):
        contact = AnnouncementContact.objects.create(user=self.parent, whatsapp="+2348012345678",
            whatsapp_verified=True, whatsapp_opt_in=True, verified_by=self.principal)
        config = dict(ANNOUNCEMENT_SITE_URL="https://school.example", ANNOUNCEMENT_WHATSAPP_ENABLED=True,
            ANNOUNCEMENT_WHATSAPP_VERIFIED_UNTIL=(school_today()+timedelta(days=1)).isoformat(),
            ANNOUNCEMENT_WHATSAPP_FREE_PREFIX="+234", ANNOUNCEMENT_WHATSAPP_TOKEN="test",
            ANNOUNCEMENT_WHATSAPP_PHONE_ID="123", ANNOUNCEMENT_WHATSAPP_API_VERSION="v99.0",
            ANNOUNCEMENT_WHATSAPP_TEMPLATE="school_notice", ANNOUNCEMENT_WHATSAPP_VERIFIED_TEMPLATE="school_notice")
        with override_settings(**config):
            self.assertTrue(channel_ready("whatsapp", contact))
            with override_settings(ANNOUNCEMENT_WHATSAPP_VERIFIED_TEMPLATE="different"):
                self.assertFalse(channel_ready("whatsapp", contact))
            with override_settings(ANNOUNCEMENT_WHATSAPP_FREE_PREFIX="+44"):
                self.assertFalse(channel_ready("whatsapp", contact))
            with override_settings(ANNOUNCEMENT_WHATSAPP_VERIFIED_UNTIL="2000-01-01"):
                self.assertFalse(channel_ready("whatsapp", contact))
