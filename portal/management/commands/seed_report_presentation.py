from datetime import timedelta
from io import BytesIO

from django.core.management.base import BaseCommand, CommandError
from PIL import Image, ImageDraw

from portal.models import Account, ClassTeacher, ReportSignature, Role, Term
from portal.operations import school_today


class Command(BaseCommand):
    help = "Prepare clearly marked fictional signatures for the local pilot demo."

    def handle(self, *args, **options):
        term = Term.objects.filter(name="2026/27 · First term", current=True).first()
        teacher = Account.objects.filter(username="teacher.ada", role=Role.TEACHER).first()
        principal = Account.objects.filter(username="principal.demo", role=Role.PRINCIPAL).first()
        if not term or not teacher or not principal or not ClassTeacher.objects.filter(
                term=term, section__level="SS1", section__stream="SCIENCE", teacher=teacher).exists():
            raise CommandError("Run the fictional school and attendance seeds first.")
        image = Image.new("RGB", (240, 65), "white")
        ImageDraw.Draw(image).text((20, 20), "DEMO - NOT A SIGNATURE", fill="#10254a")
        output = BytesIO()
        image.save(output, "PNG")
        for account in (teacher, principal):
            ReportSignature.objects.get_or_create(owner=account, defaults={
                "image": output.getvalue(), "verified_by": account})
        if not term.start_date:
            term.start_date = school_today() - timedelta(days=30)
        if not term.end_date:
            term.end_date = school_today() + timedelta(days=60)
        term.save(update_fields=["start_date", "end_date"])
        self.stdout.write("Demo report settings ready. Sign and publish manually from the portal.")
