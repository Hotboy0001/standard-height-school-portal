from datetime import time, timedelta

from django.core.management.base import BaseCommand, CommandError

from portal.models import Account, CalendarEntry, Offering, Role
from portal.operations import school_today
from portal.school_calendar import publish


class Command(BaseCommand):
    help = "Create clearly labeled local calendar examples for the fictional school."

    def handle(self, *args, **options):
        principal = Account.objects.filter(username="principal.demo", role=Role.PRINCIPAL, is_active=True).first()
        offering = Offering.objects.filter(section__level="SS1", section__stream="SCIENCE",
            term__current=True, teachers__username="teacher.ada").select_related("section", "term").first()
        if not principal or not offering:
            raise CommandError("Prepare the fictional school and attendance demo first.")
        day = school_today() + timedelta(days=7)
        while day.weekday() >= 5:
            day += timedelta(days=1)
        examples = [
            CalendarEntry(kind="event", title="Demo · School assembly", public=True, start_date=day,
                end_date=day, start_time=time(9), end_time=time(10), venue="School hall"),
            CalendarEntry(kind="exam", title="Demo · Subject assessment", section=offering.section,
                term=offering.term, offering=offering, start_date=day, end_date=day,
                start_time=time(11), end_time=time(12), venue="Room A"),
            CalendarEntry(kind="holiday", title="Demo · School holiday", public=True,
                start_date=day + timedelta(days=3), end_date=day + timedelta(days=3)),
        ]
        count = 0
        for entry in examples:
            if CalendarEntry.objects.filter(title=entry.title).exists():
                continue
            publish(principal, entry, 0)
            count += 1
        self.stdout.write(f"Created {count} fictional calendar entries. No external messages were sent.")
