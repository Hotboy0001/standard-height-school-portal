import json
import secrets
from datetime import time, timedelta
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction

from portal.models import Account, Enrollment, FeeEntry, Offering, Role, ScheduleSlot, Section, Syllabus, Term
from portal.operations import school_today


def sample_pdf():
    stream = b"BT /F1 18 Tf 40 760 Td (Standard Height - Sample Syllabus) Tj 0 -30 Td /F1 12 Tf (Week 1: Introduction and review.) Tj ET"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"]
    pdf = b"%PDF-1.4\n"
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f"{index} 0 obj\n".encode() + obj + b"\nendobj\n"
    start = len(pdf)
    pdf += f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode()
    for offset in offsets[1:]:
        pdf += f"{offset:010d} 00000 n \n".encode()
    return pdf + f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()


class Command(BaseCommand):
    help = "Add fictional finance and academic operations examples to the seeded school."

    def handle(self, *args, **options):
        path = Path(settings.DATA_DIR) / "demo-logins.json"
        credentials = json.loads(path.read_text(encoding="utf-8"))
        term = Term.objects.get(current=True)
        if term.fee_deadline is None:
            term.fee_deadline = school_today() - timedelta(days=7)
            term.save(update_fields=["fee_deadline"])
        for login, role in [("finance.demo", Role.FINANCE), ("academic.demo", Role.ACADEMIC),
                            ("operations.demo", Role.OPERATIONS)]:
            account, created = Account.objects.get_or_create(username=login, defaults={
                "first_name": role.title(), "last_name": "Demo", "role": role, "is_staff": True})
            if created:
                credentials[login] = secrets.token_urlsafe(16)
                account.set_password(credentials[login])
                account.save(update_fields=["password"])
        path.write_text(json.dumps(credentials, indent=2), encoding="utf-8")
        finance = Account.objects.get(username="finance.demo")
        academic = Account.objects.get(username="academic.demo")
        section = Section.objects.get(level="SS1", stream="SCIENCE")
        with transaction.atomic():
            for index, enrollment in enumerate(Enrollment.objects.filter(section=section, term=term).order_by("pk")):
                for kind, amount in [(FeeEntry.Kind.CHARGE, 15000000),
                                     (FeeEntry.Kind.PAYMENT, 15000000 if index % 2 == 0 else 9000000)]:
                    FeeEntry.objects.get_or_create(student=enrollment.student, term=term, kind=kind,
                        description="Sample tuition" if kind == FeeEntry.Kind.CHARGE else "Sample payment",
                        defaults={"amount": amount, "actor": finance})
            for index, offering in enumerate(Offering.objects.filter(section=section, term=term).order_by("pk")):
                ScheduleSlot.objects.get_or_create(offering=offering, weekday=index % 5, start=time(9),
                                                   defaults={"end": time(10), "room": "Sample room"})
                if not Syllabus.objects.filter(offering=offering).exists():
                    syllabus = Syllabus(offering=offering, publisher=academic)
                    syllabus.file.save("sample-syllabus.pdf", ContentFile(sample_pdf()))
        self.stdout.write("Operations examples ready. See local/demo-logins.json for demo accounts.")
