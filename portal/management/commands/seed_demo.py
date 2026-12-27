import json
import secrets
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from portal.models import Account, Enrollment, Offering, Role, Section, Subject, Term


class Command(BaseCommand):
    help = "Create fictional foundation data and private local demo credentials."

    @transaction.atomic
    def handle(self, *args, **options):
        term, _ = Term.objects.get_or_create(name="2026/27 · First term", defaults={"current": True})
        science, _ = Section.objects.get_or_create(level="SS1", stream="SCIENCE")
        arts, _ = Section.objects.get_or_create(level="SS1", stream="ARTS")
        people = [
            ("primary.demo", "Ada", "Okoli", Role.ADMIN, True),
            ("backup.demo", "David", "Bello", Role.ADMIN, True),
            ("registrar.demo", "Joy", "Dike", Role.REGISTRAR, False),
            ("teacher.ada", "Ada", "Ibe", Role.TEACHER, False),
            ("teacher.tomi", "Tomi", "Ojo", Role.TEACHER, False),
            ("SHIS/SS1/SCIENCE/0042", "Amara", "Obi", Role.STUDENT, False),
            ("SHIS/SS1/SCIENCE/0043", "Seyi", "Ade", Role.STUDENT, False),
            ("SHIS/SS1/ARTS/0044", "Zainab", "Bello", Role.STUDENT, False),
            ("SHIS/SS1/ARTS/0045", "Efe", "Ono", Role.STUDENT, False),
        ]
        file = Path(settings.DATA_DIR) / "demo-logins.json"
        credentials = json.loads(file.read_text()) if file.exists() else {}
        for login, first, last, role, privileged in people:
            if login not in credentials:
                credentials[login] = secrets.token_urlsafe(16)
        file.write_text(json.dumps(credentials, indent=2), encoding="utf-8")
        for login, first, last, role, privileged in people:
            account, created = Account.objects.get_or_create(username=login, defaults={
                "first_name": first, "last_name": last, "role": role,
                "is_staff": privileged or role == Role.REGISTRAR, "is_superuser": privileged})
            if created:
                account.set_password(credentials[login])
                account.save(update_fields=["password"])
            if role == Role.STUDENT:
                Enrollment.objects.get_or_create(student=account, term=term, defaults={
                    "section": science if "/SCIENCE/" in login else arts})
        for section in [science, arts]:
            for title in ["Mathematics", "English"]:
                subject, _ = Subject.objects.get_or_create(name=title)
                offering, created = Offering.objects.get_or_create(term=term, section=section, subject=subject)
                if created:
                    login = "teacher.ada" if section == science and title == "Mathematics" else "teacher.tomi"
                    offering.teachers.add(Account.objects.get(username=login))
        self.stdout.write(f"Fictional school ready. Private local demo credentials: {file}")
