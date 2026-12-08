"""Tests for monitoring and alerts (TfL replaced by fixtures)."""

from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase

from cloudProject import tfl
from cloudProject import tfl_fixtures as fx
from cloudProject.journeys import create_saved_journey, parse_itinerary
from cloudProject.models import Alert, SavedJourney
from cloudProject.monitoring import check_journey_and_alert

User = get_user_model()

JUBILEE_PART_SUSPENDED = fx.FakeTfLClient(lines={"jubilee": fx.line("jubilee", fx.JUBILEE_SEGMENT_DISRUPTION)})


def save_jubilee_journey(user):
    """Save a journey that uses the Jubilee line (Canary Wharf -> Waterloo)."""
    option = parse_itinerary(fx.JOURNEY_JUBILEE)[0]
    return create_saved_journey(user, {"from": "E14 5AB", "to": "SE1 7PB", "option": option})


class MonitoringTests(TestCase):
    def setUp(self):
        cache.clear()  # line statuses are cached, so start every test fresh
        self.alice = User.objects.create_user("alice", password="a-Strong-pass-123")
        self.journey = save_jubilee_journey(self.alice)

    def test_disruption_on_route_creates_one_alert(self):
        new = check_journey_and_alert(self.journey, client=JUBILEE_PART_SUSPENDED)
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0].line_id, "jubilee")
        self.assertEqual(new[0].severity, "Part Suspended")
        self.assertTrue(new[0].confirmed)

    def test_same_disruption_is_not_alerted_twice(self):
        check_journey_and_alert(self.journey, client=JUBILEE_PART_SUSPENDED)
        cache.clear()
        new = check_journey_and_alert(self.journey, client=JUBILEE_PART_SUSPENDED)
        self.assertEqual(new, [])
        self.assertEqual(Alert.objects.count(), 1)

    def test_disruption_on_other_line_gives_no_alert(self):
        fake = fx.FakeTfLClient(lines={"jubilee": fx.line("jubilee"), "central": fx.line("central", fx.CENTRAL_SUSPENSION)})
        self.assertEqual(check_journey_and_alert(self.journey, client=fake), [])

    def test_tfl_down_gives_no_alert_and_unknown_status(self):
        fake = fx.FakeTfLClient(line_error=tfl.TfLTimeout("slow"))
        self.assertEqual(check_journey_and_alert(self.journey, client=fake), [])
        self.journey.refresh_from_db()
        self.assertEqual(self.journey.last_status, SavedJourney.STATUS_UNKNOWN)

    def test_command_checks_all_journeys(self):
        bob = User.objects.create_user("bob", password="b-Strong-pass-456")
        save_jubilee_journey(bob)
        out = StringIO()
        with mock.patch("cloudProject.tfl.get_client", return_value=JUBILEE_PART_SUSPENDED):
            call_command("check_journeys", stdout=out)
        self.assertEqual(Alert.objects.count(), 2)  # one for Alice's journey, one for Bob's
        self.assertIn("Checked 2 journeys, 2 new alerts.", out.getvalue())


class AlertApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.alice = User.objects.create_user("alice", password="a-Strong-pass-123")
        self.bob = User.objects.create_user("bob", password="b-Strong-pass-456")
        save_jubilee_journey(self.alice)
        save_jubilee_journey(self.bob)
        self.client.force_login(self.alice)

    def check_now(self):
        with mock.patch("cloudProject.tfl.get_client", return_value=JUBILEE_PART_SUSPENDED):
            return self.client.post("/cloud/api/alerts/check/")

    def test_check_button_only_checks_my_journeys(self):
        resp = self.check_now()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["count"], 1)
        self.assertEqual(Alert.objects.filter(journey__owner=self.bob).count(), 0)

    def test_list_shows_only_my_alerts(self):
        self.check_now()
        bobs_journey = SavedJourney.objects.get(owner=self.bob)
        Alert.objects.create(journey=bobs_journey, key="bob-only", line_id="jubilee")

        resp = self.client.get("/cloud/api/alerts/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["severity"], "Part Suspended")

    def test_logged_out_user_gets_401(self):
        self.client.logout()
        self.assertEqual(self.client.get("/cloud/api/alerts/").status_code, 401)
        self.assertEqual(self.client.post("/cloud/api/alerts/check/").status_code, 401)

    def test_wrong_method_gets_405(self):
        self.assertEqual(self.client.get("/cloud/api/alerts/check/").status_code, 405)
