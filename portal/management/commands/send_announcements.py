from django.core.management.base import BaseCommand
from django.utils import timezone

from portal.announcement_delivery import process_delivery
from portal.models import AnnouncementDelivery as Delivery


class Command(BaseCommand):
    help = "Process configured announcement channels. Requires --send to perform external delivery."

    def add_arguments(self, parser):
        parser.add_argument("--send", action="store_true", help="Allow configured external delivery.")

    def handle(self, *args, **options):
        rows = Delivery.objects.filter(state__in=[Delivery.State.DISABLED, Delivery.State.PENDING],
            next_attempt__lte=timezone.now(), attempts__lt=3).order_by("pk")
        if not options["send"]:
            self.stdout.write(f"Dry run. {rows.count()} records await configuration or delivery.")
            return
        for pk in rows.values_list("pk", flat=True).iterator():
            process_delivery(pk)
        self.stdout.write("Announcement delivery pass completed.")
