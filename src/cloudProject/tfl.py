"""Small server-side client for the TfL Unified API (https://api.tfl.gov.uk).

This module is the only place that makes outbound HTTP requests to TfL.
Django views and the disruption matcher call it through ``get_client()`` so
tests can substitute a fake client and never depend on live TfL availability.

Design rules:
* every request has a bounded timeout (settings.TFL_TIMEOUT_SECONDS);
* there are no automatic retries; a 429 raises ``TfLRateLimited`` carrying the
  provider's ``Retry-After`` value, and the client then refuses to call TfL from
  this instance until that time has passed;
* the optional ``TFL_APP_KEY`` is appended as the ``app_key`` query parameter
  (TfL's documented name) and is never included in log lines, exceptions or
  API responses.
"""

import json
import logging
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

PROVIDER = "tfl"
_COOLDOWN_CACHE_KEY = "tfl:rate-limited-until"
_DEFAULT_RETRY_AFTER = 60


class TfLError(Exception):
    """Base class for every failure talking to TfL."""

    code = "provider_error"

    def __init__(self, message, *, status=None, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class TfLTimeout(TfLError):
    code = "provider_timeout"


class TfLRateLimited(TfLError):
    code = "provider_rate_limited"


class TfLUpstreamError(TfLError):
    """TfL answered with an unexpected HTTP status (5xx, 401/403, ...)."""

    code = "provider_unavailable"


class TfLBadResponse(TfLError):
    """TfL answered, but the body was not the JSON shape we expected."""

    code = "provider_bad_response"


class TfLNotFound(TfLError):
    """TfL returned 404 (unknown line id, or no journey found)."""

    code = "provider_not_found"


class TfLResponse:
    """Status code plus decoded JSON body of a TfL reply."""

    def __init__(self, status, data):
        self.status = status
        self.data = data


def _parse_retry_after(value):
    try:
        seconds = int(str(value).strip())
    except (TypeError, ValueError):
        return _DEFAULT_RETRY_AFTER
    return max(1, min(seconds, 3600))


class TfLClient:
    def __init__(self, base_url=None, app_key=None, timeout=None):
        self.base_url = (base_url or settings.TFL_BASE_URL).rstrip("/")
        self.app_key = app_key if app_key is not None else settings.TFL_APP_KEY
        self.timeout = timeout if timeout is not None else settings.TFL_TIMEOUT_SECONDS

    # -- low level -------------------------------------------------------
    def _get(self, path, params=None, accept=(200,)):
        """GET ``path`` and return a TfLResponse.

        ``accept`` lists the HTTP statuses whose JSON body is returned to the
        caller (the Journey Planner uses 300 for "please disambiguate").
        """
        cooldown_until = cache.get(_COOLDOWN_CACHE_KEY)
        if cooldown_until and cooldown_until > time.time():
            raise TfLRateLimited(
                "TfL rate limit cooldown in effect",
                status=429,
                retry_after=int(cooldown_until - time.time()) + 1,
            )

        query = dict(params or {})
        if self.app_key:
            query["app_key"] = self.app_key
        url = f"{self.base_url}{path}"
        if query:
            url = f"{url}?{urllib.parse.urlencode(query)}"
        request = urllib.request.Request(
            url,
            headers={"Accept": "application/json", "User-Agent": "DisruptionPal/1.0"},
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            if status == 429:
                retry_after = _parse_retry_after(exc.headers.get("Retry-After"))
                cache.set(_COOLDOWN_CACHE_KEY, time.time() + retry_after, retry_after)
                logger.warning("TfL rate limited GET %s; retry after %ss", path, retry_after)
                raise TfLRateLimited("TfL rate limit reached", status=429, retry_after=retry_after)
            raw = exc.read()
            if status not in accept:
                logger.warning("TfL GET %s returned HTTP %s", path, status)
                if status == 404:
                    raise TfLNotFound("TfL returned 404", status=404)
                raise TfLUpstreamError(f"TfL returned HTTP {status}", status=status)
        except (TimeoutError, socket.timeout):
            logger.warning("TfL GET %s timed out after %ss", path, self.timeout)
            raise TfLTimeout(f"TfL did not answer within {self.timeout}s")
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                logger.warning("TfL GET %s timed out after %ss", path, self.timeout)
                raise TfLTimeout(f"TfL did not answer within {self.timeout}s")
            logger.warning("TfL GET %s failed: %s", path, type(exc.reason).__name__)
            raise TfLUpstreamError("Could not connect to TfL")

        if status not in accept:
            raise TfLUpstreamError(f"TfL returned HTTP {status}", status=status)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise TfLBadResponse("TfL returned a body that is not JSON", status=status)
        logger.info("TfL GET %s -> %s in %.0fms", path, status, (time.monotonic() - started) * 1000)
        return TfLResponse(status, data)

    # -- endpoints used by Disruption Pal --------------------------------
    def journey_results(self, origin, destination, extra_params=None):
        """Journey Planner: /Journey/JourneyResults/{from}/to/{to}.

        Returns a TfLResponse whose status is 200 (ItineraryResult) or 300
        (DisambiguationResult).
        """
        path = "/Journey/JourneyResults/{}/to/{}".format(
            urllib.parse.quote(origin, safe=""), urllib.parse.quote(destination, safe="")
        )
        return self._get(path, extra_params, accept=(200, 300))

    def line_statuses(self, line_ids):
        """Line status with disruption detail: /Line/{ids}/Status?detail=true.

        One request covers every line id, so a status check never asks for the
        same line twice. Returns the decoded list of Line objects.
        """
        ids = ",".join(urllib.parse.quote(i, safe="") for i in line_ids)
        response = self._get(f"/Line/{ids}/Status", {"detail": "true"})
        if not isinstance(response.data, list):
            raise TfLBadResponse("Line status response was not a list")
        return response.data


def get_client():
    """Factory used by views and services; tests patch this."""
    return TfLClient()
