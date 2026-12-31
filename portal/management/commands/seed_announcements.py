from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from portal.announcements import approve, save_revision
from portal.models import Account, Announcement, Offering, Role, Section, Term
from portal.operations import school_today


class Command(BaseCommand):
    help = "Add fictional announcements to the seeded local school. Never sends messages."

    @transaction.atomic
    def handle(self, *args, **options):
        principal = Account.objects.filter(username="principal.demo", role=Role.PRINCIPAL).first()
        term = Term.objects.filter(current=True, name="2026/27 · First term").first()
        section = Section.objects.filter(level="SS1", stream="SCIENCE").first()
        if not principal or not term or not section or not Account.objects.filter(username="teacher.ada").exists():
            raise CommandError("Run the fictional school seeds first.")
        offering = Offering.objects.filter(term=term, section=section, teachers__username="teacher.ada").first()
        if not offering:
            raise CommandError("The sample SS1 Science teacher assignment is missing.")
        teacher = offering.teachers.get(username="teacher.ada")
        for title, body, creator, target, urgent, publish in [
            ("Sample school assembly", "Assembly is scheduled for Friday in the school hall.", principal, None, False, True),
            ("Sample Science practical reminder", "Bring your practical notebooks to the next lesson.", teacher, offering, True, True),
            ("Sample class notice for review", "Please revise the last lesson before the next class.", teacher, offering, False, False),
        ]:
            if Announcement.objects.filter(creator=creator, revisions__title=title).exists():
                continue
            item = Announcement.objects.create(creator=creator, section=target.section if target else None,
                term=term if target else None, offering=target)
            revision = save_revision(creator, item, {"title": title, "body": body, "urgent": urgent,
                "expires": school_today() + timedelta(days=14)}, submit=True)
            if publish:
                approve(principal, revision.pk)
        self.stdout.write("Fictional announcements are ready. No external messages were sent.")
