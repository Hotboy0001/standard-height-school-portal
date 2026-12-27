import json
import secrets
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from portal.models import Account, Enrollment, Offering, Role, Score, Section, Subject, Term


class Command(BaseCommand):
    help = "Extend the local fictional school from Primary 4 through SS3."

    def handle(self, *args, **options):
        call_command("seed_pilot", verbosity=0)
        path = Path(settings.DATA_DIR) / "demo-logins.json"
        credentials = json.loads(path.read_text(encoding="utf-8"))
        term = Term.objects.get(current=True)
        levels = ["P4", "P5", "P6", "JSS1", "JSS2", "JSS3", "SS1", "SS2", "SS3"]
        with transaction.atomic():
            arts = Section.objects.get(level="SS1", stream="ARTS")
            for index, enrollment in enumerate(Enrollment.objects.filter(
                    section=arts, term=term, student__username__startswith="SHIS/SS1/ARTS/")):
                for offering in Offering.objects.filter(section=arts, term=term):
                    teacher = offering.teachers.first()
                    if teacher:
                        Score.objects.get_or_create(enrollment=enrollment, offering=offering, defaults={
                            "test": 22 + index % 8, "note": 8, "exam": 45 + index % 15, "editor": teacher})
            for level in levels:
                if level == "SS1":
                    continue
                section, _ = Section.objects.get_or_create(level=level, stream="GENERAL")
                for name in ["Mathematics", "English", "Basic Science"]:
                    subject, _ = Subject.objects.get_or_create(name=name)
                    offering, created = Offering.objects.get_or_create(section=section, term=term, subject=subject)
                    if created:
                        teacher = Account.objects.get(username="teacher.ada" if name == "Mathematics" else "teacher.tomi")
                        offering.teachers.add(teacher)
                for number in range(1, 9):
                    login = f"SHIS/{level}/GENERAL/{number:04d}"
                    account, created = Account.objects.get_or_create(username=login, defaults={
                        "first_name": f"{level} Sample {number}", "last_name": "Student", "role": Role.STUDENT})
                    if created:
                        credentials[login] = secrets.token_urlsafe(16)
                        account.set_password(credentials[login])
                        account.save(update_fields=["password"])
                    Enrollment.objects.get_or_create(student=account, term=term, defaults={"section": section})
                enrollments = Enrollment.objects.filter(section=section, term=term,
                                                        student__username__startswith=f"SHIS/{level}/GENERAL/").order_by("pk")
                offerings = Offering.objects.filter(section=section, term=term,
                                                     subject__name__in=["Mathematics", "English", "Basic Science"]).order_by("pk")
                for index, enrollment in enumerate(enrollments):
                    for offset, offering in enumerate(offerings):
                        teacher = offering.teachers.first()
                        if teacher is None:
                            continue
                        Score.objects.get_or_create(enrollment=enrollment, offering=offering, defaults={
                            "test": 20 + index % 10, "note": 7 + offset % 4,
                            "exam": 40 + (index * 3 + offset) % 20,
                            "editor": teacher})
        path.write_text(json.dumps(credentials, indent=2), encoding="utf-8")
        self.stdout.write("Primary 4 through SS3 sample sections are ready. Credentials are in local/demo-logins.json.")
