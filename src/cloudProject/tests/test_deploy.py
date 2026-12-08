"""Behaviour the GKE deployment relies on."""

from django.test import TestCase, override_settings


class HealthCheckTests(TestCase):
    @override_settings(ALLOWED_HOSTS=["disruptionpal.example.com"])
    def test_healthz_answers_probe_by_pod_ip(self):
        # Kubernetes and load balancer probes use the pod IP as Host.
        resp = self.client.get("/healthz", HTTP_HOST="10.12.0.7:8000")
        self.assertEqual((resp.status_code, resp.content), (200, b"ok"))

    @override_settings(ALLOWED_HOSTS=["disruptionpal.example.com"])
    def test_other_paths_still_reject_unknown_hosts(self):
        resp = self.client.get("/cloud/api/health/", HTTP_HOST="10.12.0.7:8000")
        self.assertEqual(resp.status_code, 400)
