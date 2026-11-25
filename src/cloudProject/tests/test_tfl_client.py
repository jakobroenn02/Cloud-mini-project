"""Tests of the outbound TfL client with urllib mocked (no network)."""

import io
import json
import socket
import urllib.error
from email.message import Message
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from cloudProject import tfl


class FakeHTTPResponse:
    def __init__(self, status, body):
        self.status = status
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_error(code, body=b"{}", headers=None):
    msg = Message()
    for k, v in (headers or {}).items():
        msg[k] = v
    return urllib.error.HTTPError("https://api.tfl.gov.uk/x", code, "err", msg, io.BytesIO(body))


@override_settings(TFL_APP_KEY="secret-test-key", TFL_BASE_URL="https://api.tfl.gov.uk",
                   TFL_TIMEOUT_SECONDS=3)
class TfLClientTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_success_appends_app_key_without_logging_it(self):
        body = json.dumps([{"id": "jubilee", "lineStatuses": []}]).encode()
        with mock.patch("urllib.request.urlopen", return_value=FakeHTTPResponse(200, body)) as urlopen, \
                self.assertLogs("cloudProject.tfl", level="INFO") as logs:
            data = tfl.TfLClient().line_statuses(["jubilee", "central"])
        self.assertEqual(data[0]["id"], "jubilee")
        request, = urlopen.call_args.args
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 3)
        self.assertIn("/Line/jubilee,central/Status?detail=true&app_key=secret-test-key", request.full_url)
        self.assertNotIn("secret-test-key", "\n".join(logs.output))

    def test_journey_path_is_encoded_and_300_is_returned(self):
        err = http_error(300, json.dumps({"toLocationDisambiguation": {}}).encode())
        with mock.patch("urllib.request.urlopen", side_effect=err) as urlopen:
            resp = tfl.TfLClient().journey_results("E1 4NS", "Bank", {"time": "0900"})
        self.assertEqual(resp.status, 300)
        self.assertIn("/Journey/JourneyResults/E1%204NS/to/Bank?time=0900", urlopen.call_args.args[0].full_url)

    def test_rate_limit_respects_retry_after_and_cools_down(self):
        with mock.patch("urllib.request.urlopen", side_effect=http_error(429, headers={"Retry-After": "17"})):
            with self.assertRaises(tfl.TfLRateLimited) as ctx:
                tfl.TfLClient().line_statuses(["jubilee"])
        self.assertEqual(ctx.exception.retry_after, 17)
        with mock.patch("urllib.request.urlopen") as urlopen:
            with self.assertRaises(tfl.TfLRateLimited):
                tfl.TfLClient().line_statuses(["jubilee"])
        urlopen.assert_not_called()

    def test_error_statuses(self):
        with mock.patch("urllib.request.urlopen", side_effect=http_error(404)):
            with self.assertRaises(tfl.TfLNotFound):
                tfl.TfLClient().line_statuses(["nope"])
        with mock.patch("urllib.request.urlopen", side_effect=http_error(503)):
            with self.assertRaises(tfl.TfLUpstreamError):
                tfl.TfLClient().line_statuses(["jubilee"])

    def test_timeouts(self):
        for exc in (socket.timeout("timed out"), TimeoutError(),
                    urllib.error.URLError(socket.timeout("timed out"))):
            with mock.patch("urllib.request.urlopen", side_effect=exc):
                with self.assertRaises(tfl.TfLTimeout):
                    tfl.TfLClient().line_statuses(["jubilee"])

    def test_connection_failure_and_malformed_body(self):
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError(OSError("dns"))):
            with self.assertRaises(tfl.TfLUpstreamError):
                tfl.TfLClient().line_statuses(["jubilee"])
        with mock.patch("urllib.request.urlopen", return_value=FakeHTTPResponse(200, b"<html>")):
            with self.assertRaises(tfl.TfLBadResponse):
                tfl.TfLClient().line_statuses(["jubilee"])
        with mock.patch("urllib.request.urlopen", return_value=FakeHTTPResponse(200, b"{}")):
            with self.assertRaises(tfl.TfLBadResponse):
                tfl.TfLClient().line_statuses(["jubilee"])
