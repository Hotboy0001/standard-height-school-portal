import json
import secrets
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from portal.models import Account, Enrollment, Offering, Role, Score, Section, Subject, Term


class Command(BaseCommand):
    help = "Extend the fictional school with the SS1 Science report-card pilot."

    @transaction.atomic
    def handle(self, *args, **options):
        call_command("seed_demo", verbosity=0)
        term = Term.objects.get(current=True)
        section = Section.objects.get(level="SS1", stream="SCIENCE")
        credentials_path = Path(settings.DATA_DIR) / "demo-logins.json"
        credentials = json.loads(credentials_path.read_text())
        people = [("principal.demo", "Grace", "Eze", Role.PRINCIPAL)]
        people += [(f"SHIS/SS1/SCIENCE/{n:04d}", f"Pilot {n}", "Student", Role.STUDENT)
                   for n in range(1000, 1033)]
        for login, first, last, role in people:
            account, created = Account.objects.get_or_create(username=login, defaults={
                "first_name": first, "last_name": last, "role": role})
            if created:
                credentials[login] = secrets.token_urlsafe(16)
                account.set_password(credentials[login])
                account.save(update_fields=["password"])
            if role == Role.STUDENT:
                Enrollment.objects.get_or_create(student=account, term=term, defaults={"section": section})
        credentials_path.write_text(json.dumps(credentials, indent=2), encoding="utf-8")
        for name in ["Biology", "Chemistry", "Physics"]:
            subject, _ = Subject.objects.get_or_create(name=name)
            offering, created = Offering.objects.get_or_create(section=section, term=term, subject=subject)
            if created:
                offering.teachers.add(Account.objects.get(username="teacher.tomi"))
        for index, enrollment in enumerate(Enrollment.objects.filter(section=section, term=term).order_by("pk")):
            for offset, offering in enumerate(Offering.objects.filter(section=section, term=term).order_by("pk")):
                total = 45 + ((index * 7 + offset * 3) % 55)
                Score.objects.get_or_create(enrollment=enrollment, offering=offering, defaults={
                    "test": Decimal(min(30, total)), "note": Decimal(10),
                    "exam": Decimal(total - min(30, total) - 10) if index != 34 or offset != 0 else None,
                    "editor": offering.teachers.first()})
        self.stdout.write("SS1 Science pilot ready. Principal login: principal.demo. Credentials remain in local/demo-logins.json.")
