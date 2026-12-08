"""Baseline behaviour of the existing HTML pages after the backend was added."""

from django.contrib.auth import get_user_model
from django.test import TestCase


class ExistingPagesTests(TestCase):
    def test_root_redirects_to_dashboard(self):
        resp = self.client.get("/")
        self.assertEqual((resp.status_code, resp["Location"]), (302, "/cloud/dashboard/"))

    def test_hello_page(self):
        self.assertEqual(self.client.get("/cloud/").content, b"Hello world, Hello cloud")

    def test_dashboard_renders_existing_design(self):
        resp = self.client.get("/cloud/dashboard/")
        self.assertEqual(resp.status_code, 200)
        for text in ("Disruption Pal", "Know about disruptions before you leave",
                     'placeholder="Postcode or station"', "Where are you going?", "Find routes"):
            self.assertContains(resp, text)

    def test_anonymous_monitor_request_redirects_to_login(self):
        resp = self.client.get("/cloud/dashboard/", {"origin": "E1 4NS", "destination": "Bank"})
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp["Location"].startswith("/cloud/login/?next="))

    def test_login_and_signup_urls_respond(self):
        self.assertEqual(self.client.get("/cloud/login/").status_code, 200)
        self.assertEqual(self.client.get("/cloud/signup/").status_code, 200)

    def test_signup_creates_hashed_user_and_logs_in(self):
        resp = self.client.post("/cloud/signup/", {
            "username": "dave", "password1": "Very-long-pass-2026", "password2": "Very-long-pass-2026"})
        self.assertEqual((resp.status_code, resp["Location"]), (302, "/cloud/dashboard/"))
        user = get_user_model().objects.get(username="dave")
        self.assertTrue(user.password.startswith("pbkdf2_sha256$"))
        self.assertEqual(self.client.get("/cloud/api/journeys/").status_code, 200)
