"""HTTP-level tests of the /cloud/api/ REST endpoints (TfL replaced by fixtures)."""

import json
import time
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase

from cloudProject import tfl
from cloudProject import tfl_fixtures as fx
from cloudProject.models import JourneyLeg, SavedJourney

User = get_user_model()
OPTIONS_URL = "/cloud/api/journey-options/"
JOURNEYS_URL = "/cloud/api/journeys/"


def patch_client(fake):
    return mock.patch("cloudProject.tfl.get_client", return_value=fake)


class ApiTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.alice = User.objects.create_user("alice", password="a-Strong-pass-123")
        self.bob = User.objects.create_user("bob", password="b-Strong-pass-456")
        self.client.force_login(self.alice)

    def search(self, client=None, fake=None, **params):
        fake = fake or fx.FakeTfLClient(journey=(200, fx.JOURNEY_TWO_OPTIONS))
        params = params or {"from": "E1 4NS", "to": "SE1 7PB"}
        with patch_client(fake):
            return (client or self.client).get(OPTIONS_URL, params)

    def save_option(self, index=0, name=None, client=None):
        options = self.search(client=client).json()["options"]
        body = {"selection": options[index]["selection"]}
        if name:
            body["name"] = name
        return (client or self.client).post(JOURNEYS_URL, json.dumps(body), content_type="application/json")

    def patch(self, url, body, client=None):
        return (client or self.client).patch(url, json.dumps(body), content_type="application/json")


class SearchTests(ApiTestCase):
    def test_valid_search_returns_selectable_options(self):
        fake = fx.FakeTfLClient(journey=(200, fx.JOURNEY_TWO_OPTIONS))
        resp = self.search(fake=fake, **{"from": "E1 4NS", "to": "SE1 7PB"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["provider"], "tfl")
        self.assertEqual(len(data["options"]), 2)
        first, second = data["options"]
        self.assertEqual(first["line_ids"], ["district"])
        self.assertEqual(second["line_ids"], ["central", "waterloo-city"])
        self.assertEqual(second["modes"], ["walking", "tube"])
        self.assertEqual(second["summary"], "Central line to Bank → Waterloo & City line to Waterloo")
        self.assertEqual(second["duration_minutes"], 44)
        self.assertEqual(second["departure_time"], "2026-11-25T09:02:00+00:00")
        leg = second["legs"][1]
        self.assertEqual(leg["departure_stop_id"], "940GZZLUMED")
        self.assertIn("940GZZLULVT", leg["stop_ids"])
        self.assertTrue(first["selection"] and second["selection"])
        self.assertEqual(fake.calls, [("journey", "E1 4NS", "SE1 7PB", {})])

    def test_time_parameters_are_validated_and_forwarded(self):
        fake = fx.FakeTfLClient(journey=(200, fx.JOURNEY_TWO_OPTIONS))
        resp = self.search(fake=fake, **{"from": "E1 4NS", "to": "SE1 7PB", "date": "20261126",
                                         "time": "0900", "timeIs": "Departing"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(fake.calls[0][3], {"date": "20261126", "time": "0900", "timeIs": "departing"})
        resp = self.search(**{"from": "E1 4NS", "to": "SE1 7PB", "date": "26/11/2026"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("date", resp.json()["error"]["fields"])

    def test_missing_fields_are_rejected(self):
        resp = self.search(**{"from": "", "to": "Bank"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["error"]["code"], "invalid_input")
        self.assertIn("from", resp.json()["error"]["fields"])

    def test_ambiguous_destination_asks_for_refinement(self):
        fake = fx.FakeTfLClient(journey=(300, fx.DISAMBIGUATION_BANK))
        resp = self.search(fake=fake, **{"from": "E1 4NS", "to": "Bank"})
        self.assertEqual(resp.status_code, 300)
        data = resp.json()
        self.assertEqual(data["status"], "needs_refinement")
        self.assertEqual(data["from"]["match_status"], "identified")
        self.assertEqual(data["to"]["match_status"], "list")
        self.assertEqual(data["to"]["options"][0], {
            "value": "1000013", "name": "City of London, Bank",
            "place_type": "StopPoint", "match_quality": 1000})

    def test_invalid_location_is_reported(self):
        fake = fx.FakeTfLClient(journey=(300, fx.DISAMBIGUATION_INVALID))
        resp = self.search(fake=fake, **{"from": "ZZ99ZZZ", "to": "SE1 7PB"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["error"]["code"], "location_not_found")
        self.assertEqual(list(resp.json()["error"]["fields"]), ["from"])

    def test_no_journey_found(self):
        resp = self.search(fake=fx.FakeTfLClient(journey=(200, fx.JOURNEY_EMPTY)))
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.json()["error"]["code"], "no_journey_found")
        resp = self.search(fake=fx.FakeTfLClient(journey=tfl.TfLNotFound("x", status=404)))
        self.assertEqual(resp.status_code, 404)

    def test_provider_failures_map_to_gateway_errors(self):
        resp = self.search(fake=fx.FakeTfLClient(journey=tfl.TfLTimeout("slow")))
        self.assertEqual((resp.status_code, resp.json()["error"]["code"]), (504, "provider_timeout"))
        resp = self.search(fake=fx.FakeTfLClient(journey=tfl.TfLRateLimited("429", retry_after=42)))
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp["Retry-After"], "42")
        resp = self.search(fake=fx.FakeTfLClient(journey=tfl.TfLUpstreamError("500", status=500)))
        self.assertEqual(resp.status_code, 502)
        resp = self.search(fake=fx.FakeTfLClient(journey=(200, {"unexpected": True})))
        self.assertEqual(resp.status_code, 502)


class CrudTests(ApiTestCase):
    def test_selecting_second_option_saves_its_legs(self):
        resp = self.save_option(index=1)
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(resp["Location"], f"/cloud/api/journeys/{data['id']}/")
        self.assertEqual(data["line_ids"], ["central", "waterloo-city"])
        self.assertEqual(data["summary"], "Central line to Bank → Waterloo & City line to Waterloo")
        journey = SavedJourney.objects.get(pk=data["id"])
        self.assertEqual(journey.owner, self.alice)
        self.assertEqual(
            list(journey.legs.values_list("mode", "line_id")),
            [("walking", ""), ("tube", "central"), ("tube", "waterloo-city"), ("walking", "")],
        )
        self.assertEqual(journey.origin_query, "E1 4NS")
        self.assertEqual(journey.last_status, "unchecked")

    def test_full_crud_cycle(self):
        created = self.save_option(index=0, name="Morning commute").json()
        url = created["url"].replace("http://testserver", "")
        self.assertEqual(created["name"], "Morning commute")

        listing = self.client.get(JOURNEYS_URL)
        self.assertEqual(listing.status_code, 200)
        self.assertEqual([j["id"] for j in listing.json()["results"]], [created["id"]])

        # A fresh client/session for the same user still sees it (persisted).
        other_session = Client()
        other_session.force_login(self.alice)
        detail = other_session.get(url)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["legs"][1]["line_id"], "district")

        updated = self.patch(url, {"name": "To Waterloo"})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["name"], "To Waterloo")
        self.assertEqual(SavedJourney.objects.get(pk=created["id"]).name, "To Waterloo")

        deleted = self.client.delete(url)
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(deleted.content, b"")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(JourneyLeg.objects.filter(journey_id=created["id"]).exists())

    def test_patch_selection_replaces_route(self):
        created = self.save_option(index=0).json()
        url = f"{JOURNEYS_URL}{created['id']}/"
        new_option = self.search().json()["options"][1]
        resp = self.patch(url, {"selection": new_option["selection"]})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["line_ids"], ["central", "waterloo-city"])
        self.assertEqual(JourneyLeg.objects.filter(journey_id=created["id"]).count(), 4)
        self.assertEqual(resp.json()["name"], created["name"])  # name kept

    def test_invalid_input(self):
        url = JOURNEYS_URL
        self.assertEqual(self.client.post(url, "nope", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post(url, {"selection": "x"}).status_code, 400)  # form-encoded
        resp = self.client.post(url, json.dumps({"selection": "tampered"}), content_type="application/json")
        self.assertEqual(resp.json()["error"]["code"], "invalid_selection")
        token = self.search().json()["options"][0]["selection"]
        resp = self.client.post(url, json.dumps({"selection": token, "owner": self.bob.pk}),
                                content_type="application/json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(SavedJourney.objects.count(), 0)

        created = self.save_option().json()
        detail = f"{JOURNEYS_URL}{created['id']}/"
        self.assertEqual(self.patch(detail, {"owner": self.bob.pk}).status_code, 400)
        self.assertEqual(self.patch(detail, {"name": ""}).status_code, 400)
        self.assertEqual(self.patch(detail, {}).status_code, 400)
        self.assertEqual(SavedJourney.objects.get(pk=created["id"]).owner, self.alice)

    def test_tampered_or_foreign_or_expired_selection_rejected(self):
        token = self.search().json()["options"][1]["selection"]
        tampered = token[:-3] + ("AAA" if not token.endswith("AAA") else "BBB")
        resp = self.client.post(JOURNEYS_URL, json.dumps({"selection": tampered}), content_type="application/json")
        self.assertEqual(resp.json()["error"]["code"], "invalid_selection")

        bob = Client()
        bob.force_login(self.bob)
        resp = bob.post(JOURNEYS_URL, json.dumps({"selection": token}), content_type="application/json")
        self.assertEqual(resp.status_code, 400)

        with mock.patch("django.core.signing.time.time", return_value=time.time() + 7200):
            resp = self.client.post(JOURNEYS_URL, json.dumps({"selection": token}), content_type="application/json")
        self.assertEqual(resp.json()["error"]["code"], "selection_expired")

    def test_unsupported_methods(self):
        resp = self.client.put(JOURNEYS_URL)
        self.assertEqual(resp.status_code, 405)
        self.assertEqual(resp["Allow"], "GET, POST")
        self.assertEqual(self.client.post(OPTIONS_URL).status_code, 405)


class AuthAndOwnershipTests(ApiTestCase):
    def test_unauthenticated_requests_get_json_401(self):
        anon = Client()
        for method, url in [("get", OPTIONS_URL + "?from=a&to=b"), ("get", JOURNEYS_URL),
                            ("post", JOURNEYS_URL), ("get", JOURNEYS_URL + "1/"),
                            ("delete", JOURNEYS_URL + "1/"), ("get", JOURNEYS_URL + "1/status/")]:
            resp = getattr(anon, method)(url)
            self.assertEqual(resp.status_code, 401, url)
            self.assertEqual(resp["Content-Type"], "application/json")
            self.assertEqual(resp.json()["error"]["code"], "not_authenticated")

    def test_other_user_cannot_see_or_change_journey(self):
        created = self.save_option(index=1, name="Alice route").json()
        url = f"{JOURNEYS_URL}{created['id']}/"
        bob = Client()
        bob.force_login(self.bob)

        self.assertEqual(bob.get(JOURNEYS_URL).json(), {"count": 0, "results": []})
        self.assertEqual(bob.get(url).status_code, 404)
        self.assertEqual(self.patch(url, {"name": "hacked"}, client=bob).status_code, 404)
        self.assertEqual(bob.delete(url).status_code, 404)
        fake = fx.FakeTfLClient(lines={"central": fx.line("central")})
        with patch_client(fake):
            self.assertEqual(bob.get(url + "status/").status_code, 404)
        self.assertEqual(fake.calls, [])  # no TfL call made for a foreign journey

        journey = SavedJourney.objects.get(pk=created["id"])
        self.assertEqual((journey.name, journey.owner), ("Alice route", self.alice))
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_csrf_is_enforced_with_json_error(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.alice)
        token = self.search(client=csrf_client).json()["options"][0]["selection"]
        body = json.dumps({"selection": token})

        resp = csrf_client.post(JOURNEYS_URL, body, content_type="application/json")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["error"]["code"], "csrf_failed")

        csrf_token = csrf_client.get("/cloud/api/csrf/").json()["csrfToken"]
        resp = csrf_client.post(JOURNEYS_URL, body, content_type="application/json",
                                headers={"X-CSRFToken": csrf_token})
        self.assertEqual(resp.status_code, 201)


class StatusEndpointTests(ApiTestCase):
    def test_status_check_returns_and_stores_result(self):
        journey_id = self.save_option(index=1).json()["id"]
        fake = fx.FakeTfLClient(lines={
            "central": fx.line("central", fx.CENTRAL_SUSPENSION),
            "waterloo-city": fx.line("waterloo-city"),
        })
        with patch_client(fake):
            resp = self.client.get(f"{JOURNEYS_URL}{journey_id}/status/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "disrupted")
        self.assertTrue(data["is_complete"])
        self.assertEqual(data["provider"], "tfl")
        self.assertEqual(data["legs"][1]["matches"][0]["scope"], "whole_line")
        self.assertEqual(fake.calls, [("lines", ("central", "waterloo-city"))])

        detail = self.client.get(f"{JOURNEYS_URL}{journey_id}/").json()
        self.assertEqual(detail["latest_status"]["status"], "disrupted")
        self.assertEqual(detail["latest_status"]["checked_at"], data["checked_at"])

    def test_status_when_tfl_unavailable_is_503_unknown(self):
        journey_id = self.save_option(index=0).json()["id"]
        fake = fx.FakeTfLClient(line_error=tfl.TfLRateLimited("429", status=429, retry_after=30))
        with patch_client(fake):
            resp = self.client.get(f"{JOURNEYS_URL}{journey_id}/status/")
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp["Retry-After"], "30")
        self.assertEqual(resp.json()["status"], "unknown")
        self.assertEqual(SavedJourney.objects.get(pk=journey_id).last_status, "unknown")

    def test_health_needs_no_login_and_no_tfl(self):
        with patch_client(fx.FakeTfLClient()) as factory:
            resp = Client().get("/cloud/api/health/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "ok")
        factory.assert_not_called()
