"""Check every saved journey with live TfL data and create alerts.

    python manage.py check_journeys

Meant to run on a schedule (for example every 5 minutes with cron or Cloud
Scheduler). Running it again does not repeat alerts that already exist.
"""

from django.core.management.base import BaseCommand

from cloudProject import tfl
from cloudProject.models import SavedJourney
from cloudProject.monitoring import check_journey_and_alert


class Command(BaseCommand):
    help = "Check all saved journeys with TfL and create alerts for new disruptions."

    def handle(self, *args, **options):
        client = tfl.get_client()
        journeys = SavedJourney.objects.select_related("owner")
        total_new = 0

        for journey in journeys:
            new_alerts = check_journey_and_alert(journey, client=client)
            total_new += len(new_alerts)
            self.stdout.write(f"{journey.owner} / {journey.name}: {journey.last_status}")
            for alert in new_alerts:
                self.stdout.write(self.style.WARNING(f"  NEW ALERT: {alert.line_id} - {alert.severity}: {alert.reason}"))

        self.stdout.write(self.style.SUCCESS(f"Checked {journeys.count()} journeys, {total_new} new alerts."))
