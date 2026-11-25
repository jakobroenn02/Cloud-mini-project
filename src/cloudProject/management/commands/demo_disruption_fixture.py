"""FIXTURE DEMO: show the disruption-matching algorithm on invented scenarios.

    python manage.py demo_disruption_fixture

Uses representative TfL payloads from cloudProject/tfl_fixtures.py - NOT live
TfL data - so every outcome can be shown on demand. Everything runs inside a
transaction that is rolled back, so the database is left unchanged.
"""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management.base import BaseCommand
from django.db import transaction

from cloudProject import tfl
from cloudProject import tfl_fixtures as fx
from cloudProject.disruptions import check_journey_status
from cloudProject.journeys import create_saved_journey, parse_itinerary


class _Rollback(Exception):
    pass


SCENARIOS = [
    ("Central line suspended, journey uses only the Jubilee line",
     dict(lines={"jubilee": fx.line("jubilee"), "central": fx.line("central", fx.CENTRAL_SUSPENSION)})),
    ("Jubilee part-suspended between Canada Water and Waterloo (stations on this journey)",
     dict(lines={"jubilee": fx.line("jubilee", fx.JUBILEE_SEGMENT_DISRUPTION)})),
    ("Jubilee closed between Wembley Park and Stanmore (same line, not this segment)",
     dict(lines={"jubilee": fx.line("jubilee", fx.JUBILEE_ELSEWHERE_DISRUPTION)})),
    ("Jubilee minor delays with no location detail (line-level advisory)",
     dict(lines={"jubilee": fx.line("jubilee", fx.JUBILEE_LINE_DELAYS)})),
    ("TfL times out", dict(line_error=tfl.TfLTimeout("TfL did not answer within 8s"))),
]


class Command(BaseCommand):
    help = "FIXTURE demo of route-specific disruption matching (no live TfL, no DB changes)."

    def handle(self, *args, **options):
        self.stdout.write(self.style.WARNING(
            "FIXTURE DEMONSTRATION - TfL responses below are representative fixtures, not live data.\n"))
        try:
            with transaction.atomic():
                user = get_user_model().objects.create_user("fixture-demo-user")
                option = parse_itinerary(fx.JOURNEY_JUBILEE)[0]
                journey = create_saved_journey(user, {"from": "E14 5AB", "to": "SE1 7PB", "option": option})
                self.stdout.write(f"Saved journey: {journey.summary}")
                for leg in journey.legs.all():
                    self.stdout.write(f"  leg {leg.order}: {leg.mode:<8} line={leg.line_id or '-':<8} "
                                      f"stops={len(leg.stop_ids)}")
                for title, kwargs in SCENARIOS:
                    cache.clear()
                    fake = fx.FakeTfLClient(**kwargs)
                    result = check_journey_status(journey, client=fake, save=False)
                    self.stdout.write("\n" + self.style.MIGRATE_HEADING(f"Scenario: {title}"))
                    self.stdout.write(f"  TfL requests made: {fake.calls}")
                    self.stdout.write(f"  overall status:    {result['status']} "
                                      f"(complete={result['is_complete']})")
                    leg = result["legs"][1]
                    for m in leg["matches"]:
                        self.stdout.write(f"  MATCH  scope={m['scope']} confirmed={m['confirmed']} "
                                          f"severity={m['severity_description']} stops={m['matched_stops']}")
                        self.stdout.write(f"         reason: {m['reason']}")
                    for m in leg["ignored"]:
                        self.stdout.write(f"  IGNORED scope={m['scope']}: {m['reason']}")
                    if leg.get("error"):
                        self.stdout.write(f"  UNVERIFIED: {leg['error']['code']} - {leg['error']['message']}")
                raise _Rollback
        except _Rollback:
            pass
        cache.clear()
        self.stdout.write(self.style.SUCCESS("\nDone. Database unchanged (transaction rolled back)."))
