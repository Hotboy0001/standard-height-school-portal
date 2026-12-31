from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db.models import F, Q

from portal.models import AttendanceEntry, Score


class Command(BaseCommand):
    help = "Read-only checks for legacy data before applying audit fixes."

    def handle(self, *args, **options):
        mismatched = Score.objects.exclude(enrollment__section_id=F("offering__section_id")).count()
        mismatched += Score.objects.filter(enrollment__section_id=F("offering__section_id")).exclude(
            enrollment__term_id=F("offering__term_id")).count()
        valid = {Decimal(i) / 2 for i in range(121)}
        bad_scores = 0
        for score in Score.objects.iterator():
            if any(value is not None and (value not in valid or value > maximum)
                   for value, maximum in ((score.test, 30), (score.note, 10), (score.exam, 60))):
                bad_scores += 1
        bad_days = AttendanceEntry.objects.filter(
            Q(enrollment__term__start_date__isnull=True) | Q(date__lt=F("enrollment__term__start_date")) |
            Q(date__gt=F("enrollment__term__end_date"))).count()
        self.stdout.write(f"Scores linked to another section or term: {mismatched}")
        self.stdout.write(f"Scores outside allowed ranges or increments: {bad_scores}")
        self.stdout.write(f"Attendance outside configured term dates: {bad_days}")
        self.stdout.write("Review historical enrollment edits, access resets and published ranks manually.")
