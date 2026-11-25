"""Unit tests of route-specific disruption matching (fixtures, no live TfL)."""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

from cloudProject import tfl
from cloudProject import tfl_fixtures as fx
from cloudProject.disruptions import check_journey_status, disruption_key
from cloudProject.journeys import create_saved_journey, parse_itinerary
from cloudProject.models import JourneyLeg

User = get_user_model()


class MatchingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("carol", password="c-Strong-pass-789")

    def journey(self, fixture=fx.JOURNEY_JUBILEE, index=0):
        option = parse_itinerary(fixture)[index]
        return create_saved_journey(self.user, {"from": "A", "to": "B", "option": option})

    def check(self, journey, **lines):
        fake = fx.FakeTfLClient(lines=lines)
        return check_journey_status(journey, client=fake), fake

    def test_unrelated_line_disruption_is_excluded(self):
        # Central suspended, but the journey only uses the Jubilee line.
        result, fake = self.check(self.journey(), jubilee=fx.line("jubilee"),
                                  central=fx.line("central", fx.CENTRAL_SUSPENSION))
        self.assertEqual(fake.calls, [("lines", ("jubilee",))])
        self.assertEqual(result["status"], "no_relevant_disruption")
        self.assertTrue(result["is_complete"])

    def test_confirmed_segment_match(self):
        result, _ = self.check(self.journey(), jubilee=fx.line("jubilee", fx.JUBILEE_SEGMENT_DISRUPTION))
        self.assertEqual(result["status"], "disrupted")
        leg = result["legs"][1]
        self.assertEqual(leg["result"], "disrupted")
        match = leg["matches"][0]
        self.assertEqual(match["scope"], "segment")
        self.assertTrue(match["confirmed"])
        self.assertEqual(match["severity_description"], "Part Suspended")
        self.assertIn("London Bridge Underground Station", match["matched_stops"])
        self.assertIn("signal failure", match["reason"])

    def test_disruption_elsewhere_on_same_line_is_ignored(self):
        result, _ = self.check(self.journey(), jubilee=fx.line("jubilee", fx.JUBILEE_ELSEWHERE_DISRUPTION))
        self.assertEqual(result["status"], "no_relevant_disruption")
        self.assertEqual(result["legs"][1]["ignored"][0]["scope"], "elsewhere_on_line")

    def test_line_level_advisory_is_not_presented_as_confirmed(self):
        result, _ = self.check(self.journey(), jubilee=fx.line("jubilee", fx.JUBILEE_LINE_DELAYS))
        self.assertEqual(result["status"], "advisory")
        match = result["legs"][1]["matches"][0]
        self.assertEqual((match["scope"], match["confirmed"]), ("line", False))

    def test_affected_routes_whole_route_vs_partial_section(self):
        whole = fx.disruption_status("jubilee", 9, "Minor Delays", "Delays", routes=[
            fx.route_section(["940GZZLUSTM", "940GZZLULNB", "940GZZLUSTD"], entire=True)])
        result, _ = self.check(self.journey(), jubilee=fx.line("jubilee", whole))
        self.assertEqual(result["status"], "advisory")

        cache.clear()
        partial = fx.disruption_status("jubilee", 3, "Part Suspended", "No service", routes=[
            fx.route_section(["940GZZLULNB", "940GZZLUSWK", "940GZZLUWLO"])])
        result, _ = self.check(self.journey(), jubilee=fx.line("jubilee", partial))
        self.assertEqual(result["status"], "disrupted")
        self.assertEqual(result["legs"][1]["matches"][0]["scope"], "segment")

        cache.clear()
        # Shape seen live for the Waterloo & City line overnight closure.
        closed = fx.disruption_status("jubilee", 20, "Service Closed", "Service will resume at 06:00", routes=[
            fx.route_section(["940GZZLUSTM", "940GZZLULNB", "940GZZLUSTD"], entire=True)])
        result, _ = self.check(self.journey(), jubilee=fx.line("jubilee", closed))
        self.assertEqual(result["status"], "disrupted")
        self.assertEqual(result["legs"][1]["matches"][0]["scope"], "whole_line")

        cache.clear()
        far = fx.disruption_status("jubilee", 3, "Part Suspended", "No service", routes=[
            fx.route_section(["940GZZLUSTM", "940GZZLUCPK"])])
        result, _ = self.check(self.journey(), jubilee=fx.line("jubilee", far))
        self.assertEqual(result["status"], "no_relevant_disruption")

    def test_planned_future_work_is_reported_as_upcoming_only(self):
        planned = fx.disruption_status("jubilee", 5, "Part Closure", "Closed tonight after 22:45",
                                       is_now=False, category="PlannedWork")
        result, _ = self.check(self.journey(), jubilee=fx.line("jubilee", planned))
        self.assertEqual(result["status"], "no_relevant_disruption")
        self.assertEqual(len(result["legs"][1]["upcoming"]), 1)

    def test_walking_only_journey_needs_no_tfl_call(self):
        result, fake = self.check(self.journey(fx.JOURNEY_WALK_ONLY))
        self.assertEqual(fake.calls, [])
        self.assertEqual(result["status"], "no_relevant_disruption")
        self.assertEqual(result["legs"][0]["result"], "not_applicable")
        self.assertFalse(result["roads"]["checked"])

    def test_missing_line_identifier_is_unknown(self):
        journey = self.journey()
        JourneyLeg.objects.filter(journey=journey, mode="tube").update(line_id="")
        result, fake = self.check(journey)
        self.assertEqual(fake.calls, [])
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["legs"][1]["error"]["code"], "missing_identifier")

    def test_timeout_and_rate_limit_never_become_good_service(self):
        journey = self.journey()
        for exc, code in [(tfl.TfLTimeout("slow"), "provider_timeout"),
                          (tfl.TfLRateLimited("429", retry_after=20), "provider_rate_limited"),
                          (tfl.TfLBadResponse("junk"), "provider_bad_response")]:
            cache.clear()
            result = check_journey_status(journey, client=fx.FakeTfLClient(line_error=exc))
            self.assertEqual(result["status"], "unknown")
            self.assertFalse(result["is_complete"])
            self.assertEqual(result["legs"][1]["error"]["code"], code)
        self.assertEqual(result["lines_unverified"], ["jubilee"])

    def test_empty_provider_response_is_unknown(self):
        result, _ = self.check(self.journey())  # fake returns [] for unknown lines
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["legs"][1]["error"]["code"], "provider_bad_response")

    def test_partial_results_are_preserved(self):
        journey = self.journey(fx.JOURNEY_TWO_OPTIONS, index=1)  # central + waterloo-city
        result, fake = self.check(journey, central=fx.line("central", fx.CENTRAL_SUSPENSION),
                                  **{"waterloo-city": tfl.TfLNotFound("gone", status=404)})
        self.assertEqual(result["status"], "disrupted")  # central evidence kept
        self.assertFalse(result["is_complete"])
        self.assertEqual(result["lines_checked"], ["central"])
        self.assertEqual(result["lines_unverified"], ["waterloo-city"])
        self.assertEqual(fake.calls[0], ("lines", ("central", "waterloo-city")))

    def test_each_line_requested_once_and_cached(self):
        option = parse_itinerary(fx.JOURNEY_JUBILEE)[0]
        option["legs"].insert(2, dict(option["legs"][1], summary="Jubilee again"))
        journey = create_saved_journey(self.user, {"from": "A", "to": "B", "option": option})
        fake = fx.FakeTfLClient(lines={"jubilee": fx.line("jubilee")})
        check_journey_status(journey, client=fake)
        check_journey_status(journey, client=fake)
        self.assertEqual(fake.calls, [("lines", ("jubilee",))])

    def test_result_is_saved_as_latest_status(self):
        journey = self.journey()
        self.check(journey, jubilee=fx.line("jubilee", fx.JUBILEE_SEGMENT_DISRUPTION))
        journey.refresh_from_db()
        self.assertEqual(journey.last_status, "disrupted")
        self.assertIsNotNone(journey.last_checked_at)
        self.assertEqual(journey.last_status_detail["legs"][1]["matches"][0]["scope"], "segment")

    def test_disruption_key_is_stable(self):
        a = disruption_key("jubilee", fx.JUBILEE_SEGMENT_DISRUPTION)
        self.assertEqual(a, disruption_key("jubilee", dict(fx.JUBILEE_SEGMENT_DISRUPTION)))
        self.assertNotEqual(a, disruption_key("jubilee", fx.JUBILEE_LINE_DELAYS))
