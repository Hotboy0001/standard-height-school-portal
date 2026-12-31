import json
import secrets
from datetime import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from portal.models import (Account, Enrollment, GuardianLink, Offering, Role, SchemeWeek, Term,
                           TimetableDraft, TimetablePeriod, WeeklyProgress)
from portal.timetabling import generate


class Command(BaseCommand):
    help = "Add fictional guardian and learning examples to the local demo school."

    def handle(self, *args, **options):
        path = Path(settings.DATA_DIR) / "demo-logins.json"
        if not path.exists() or not Account.objects.filter(username="academic.demo", role=Role.ACADEMIC).exists():
            raise CommandError("Run seed_school and seed_operations on a fictional local database first.")
        credentials = json.loads(path.read_text(encoding="utf-8"))
        term = Term.objects.get(current=True)
        academic = Account.objects.get(username="academic.demo")
        registrar = Account.objects.get(username="registrar.demo", role=Role.REGISTRAR, is_active=True)
        students = list(Enrollment.objects.filter(term=term, student__username__startswith="SHIS/SS1/SCIENCE/")
                        .select_related("student").order_by("pk")[:2])
        if len(students) < 2:
            raise CommandError("The fictional SS1 Science sample students are missing.")
        with transaction.atomic():
            for username, linked in [("parent.demo", students), ("guardian.demo", students[:1])]:
                parent, created = Account.objects.get_or_create(username=username, defaults={
                    "first_name": "Sample", "last_name": username.split(".")[0].title(), "role": Role.GUARDIAN,
                    "must_change_password": True})
                if parent.role != Role.GUARDIAN:
                    raise CommandError("A demo guardian username is already in use.")
                if created:
                    credentials[username] = secrets.token_urlsafe(20)
                    parent.set_password(credentials[username])
                    parent.save(update_fields=["password"])
                for enrollment in linked:
                    GuardianLink.objects.get_or_create(guardian=parent, student=enrollment.student,
                        revoked_at__isnull=True, defaults={"verified_by": registrar})
            offerings = Offering.objects.filter(term=term, section_id__in=Enrollment.objects.filter(
                term=term, student__username__startswith="SHIS/").values("section_id")).distinct()
            for offering in offerings:
                content = {"topic": f"Introduction to {offering.subject.name}", "objectives": "Explain the key concepts.",
                           "activities": "Guided practice and discussion.", "assessment": "Short class exercise."}
                SchemeWeek.objects.get_or_create(offering=offering, week=1, defaults={
                    **content, "published_content": content, "published": timezone.now(), "publisher": academic})
                teacher = offering.teachers.first()
                if teacher:
                    from portal.operations import school_today
                    day = school_today()
                    from datetime import timedelta
                    WeeklyProgress.objects.get_or_create(offering=offering, week=day-timedelta(days=day.weekday()),
                        defaults={"author": teacher, "update": "Introduced the topic and completed guided practice."})
            for weekday in range(5):
                for hour in range(8, 16):
                    period, created = TimetablePeriod.objects.get_or_create(term=term, weekday=weekday,
                        start=time(hour), defaults={"end": time(hour + 1)})
                    if created:
                        period.full_clean()
            if not TimetableDraft.objects.filter(term=term).exists():
                slots, _ = generate(term)
                TimetableDraft.objects.create(term=term, editor=academic, slots=slots)
        path.write_text(json.dumps(credentials, indent=2), encoding="utf-8")
        self.stdout.write("Fictional parent accounts and weekly schemes are ready. See local/demo-logins.json.")
