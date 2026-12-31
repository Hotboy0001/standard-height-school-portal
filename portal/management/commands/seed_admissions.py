from django.core.management.base import BaseCommand, CommandError

from portal.admission_models import AdmissionIntake
from portal.admissions import set_access
from portal.models import Account, Role, Section, Term


class Command(BaseCommand):
    help = "Open two fictional intakes and grant the demo academic account admissions access."

    def handle(self, *args, **options):
        term = Term.objects.filter(name="2026/27 · First term", current=True).first()
        admin = Account.objects.filter(username="primary.demo", is_superuser=True).first()
        reviewer = Account.objects.filter(username="academic.demo", role=Role.ACADEMIC).first()
        if not term or not admin or not reviewer:
            raise CommandError("Run the fictional school seed first.")
        for section in Section.objects.filter(level="SS1", stream="SCIENCE") | Section.objects.filter(level="P4", stream="GENERAL"):
            AdmissionIntake.objects.get_or_create(section=section, term=term, defaults={"accepting": True})
        set_access(admin, reviewer, True)
        self.stdout.write("Demo intakes ready. academic.demo can review; registrar.demo can register students.")
