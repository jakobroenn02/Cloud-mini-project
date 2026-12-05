"""JSON REST API for Disruption Pal (mounted under /cloud/api/).

Authentication uses Django sessions (log in via /cloud/login/). Every endpoint
except /health/ and /csrf/ needs a logged-in user and answers 401 JSON - never
an HTML login redirect - when there is none. Unsafe methods (POST, PATCH,
DELETE) are CSRF-protected: send the ``csrftoken`` cookie value in an
``X-CSRFToken`` header. Saved journeys are always looked up with
``owner=request.user``, so another user's journey id answers 404.
"""

import json
import re
import socket
from functools import wraps

from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.urls import reverse
from django.views.csrf import csrf_failure as default_csrf_failure
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie

from . import tfl
from .disruptions import check_journey_status
from .journeys import (
    SelectionError,
    create_saved_journey,
    make_selection_token,
    parse_disambiguation,
    parse_itinerary,
    read_selection_token,
    replace_route,
    serialize_journey,
)
from .models import Alert, SavedJourney
from .monitoring import check_journey_and_alert, serialize_alert

MAX_LOCATION_LENGTH = 100
MAX_NAME_LENGTH = 100
PATCHABLE_FIELDS = {"name", "selection"}


# ---------------------------------------------------------------- helpers ---
def error(status, code, message, **extra):
    body = {"error": {"code": code, "message": message, **extra}}
    return JsonResponse(body, status=status)


def provider_error(exc):
    """Map a TfL failure to a client-facing response (never 'good service')."""
    if isinstance(exc, tfl.TfLRateLimited):
        resp = error(503, exc.code, "TfL rate limit reached; try again later.", retry_after=exc.retry_after)
        resp["Retry-After"] = str(exc.retry_after)
        return resp
    if isinstance(exc, tfl.TfLTimeout):
        return error(504, exc.code, "TfL did not respond in time.")
    return error(502, exc.code, "TfL could not be reached or returned an unexpected response.")


def api_view(methods, login_required=True):
    """Restrict methods (405 JSON + Allow header) and require a session user (401 JSON)."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.method not in methods:
                resp = error(405, "method_not_allowed", f"{request.method} is not allowed here.")
                resp["Allow"] = ", ".join(methods)
                return resp
            if login_required and not request.user.is_authenticated:
                resp = error(401, "not_authenticated", "Log in at /cloud/login/ to use this endpoint.")
                resp["WWW-Authenticate"] = 'Session realm="Disruption Pal", login="/cloud/login/"'
                return resp
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def read_json(request):
    if request.content_type != "application/json":
        raise ValueError("Send a JSON body with Content-Type: application/json.")
    try:
        data = json.loads(request.body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("Request body is not valid JSON.")
    if not isinstance(data, dict):
        raise ValueError("Request body must be a JSON object.")
    return data


def owned_journey(request, journey_id):
    return (
        SavedJourney.objects.filter(owner=request.user, pk=journey_id)
        .prefetch_related("legs")
        .first()
    )


def not_found():
    return error(404, "not_found", "No saved journey with that id belongs to you.")


def clean_name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("name must be a non-empty string.")
    if len(value.strip()) > MAX_NAME_LENGTH:
        raise ValueError(f"name must be at most {MAX_NAME_LENGTH} characters.")
    return value.strip()


# ------------------------------------------------------------- utilities ---
@api_view(["GET"], login_required=False)
def health(request):
    """Cheap endpoint for load balancers and load tests: no TfL call."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        db_ok = True
    except Exception:  # pragma: no cover - depends on the environment
        db_ok = False
    return JsonResponse(
        {"status": "ok" if db_ok else "degraded", "database": db_ok,
         "instance": socket.gethostname(), "time": timezone.now().isoformat()},
        status=200 if db_ok else 503,
    )


def csrf_failure(request, reason=""):
    """CSRF_FAILURE_VIEW: JSON 403 for API paths, Django's default page otherwise."""
    if request.path.startswith("/cloud/api/"):
        return error(403, "csrf_failed",
                     "CSRF check failed. GET /cloud/api/csrf/ and send the token in X-CSRFToken.",
                     reason=reason)
    return default_csrf_failure(request, reason=reason)


@ensure_csrf_cookie
@api_view(["GET"], login_required=False)
def csrf(request):
    """Sets the csrftoken cookie and returns the token for X-CSRFToken."""
    return JsonResponse({"csrfToken": get_token(request), "header": "X-CSRFToken"})


# ---------------------------------------------------------------- search ---
_DATE_RE = re.compile(r"^\d{8}$")
_TIME_RE = re.compile(r"^\d{4}$")


@api_view(["GET"])
def journey_options(request):
    """GET /cloud/api/journey-options/?from=<postcode or place>&to=<place>"""
    origin = request.GET.get("from", "").strip()
    destination = request.GET.get("to", "").strip()
    errors = {}
    for field, value in (("from", origin), ("to", destination)):
        if not value:
            errors[field] = "This field is required."
        elif len(value) > MAX_LOCATION_LENGTH:
            errors[field] = f"Must be at most {MAX_LOCATION_LENGTH} characters."
    extra = {}
    date, time_, time_is = (request.GET.get(k, "").strip() for k in ("date", "time", "timeIs"))
    if date:
        if not _DATE_RE.match(date):
            errors["date"] = "Use YYYYMMDD."
        extra["date"] = date
    if time_:
        if not _TIME_RE.match(time_):
            errors["time"] = "Use HHMM (24h)."
        extra["time"] = time_
    if time_is:
        if time_is.lower() not in ("departing", "arriving"):
            errors["timeIs"] = "Use departing or arriving."
        extra["timeIs"] = time_is.lower()
    if errors:
        return error(400, "invalid_input", "Check the highlighted fields.", fields=errors)

    try:
        response = tfl.get_client().journey_results(origin, destination, extra)
    except tfl.TfLNotFound:
        return error(404, "no_journey_found", "TfL found no journey between these locations.")
    except tfl.TfLError as exc:
        return provider_error(exc)

    if response.status == 300:
        sides = parse_disambiguation(response.data if isinstance(response.data, dict) else {})
        bad = {s: v for s, v in sides.items() if v["match_status"] in ("notidentified", "empty", "unknown")}
        if bad:
            return error(400, "location_not_found", "TfL could not find one of the locations.",
                         fields={s: "Location not recognised. Try a full postcode or station name." for s in bad})
        return JsonResponse({
            "status": "needs_refinement",
            "message": "Choose one of the suggested locations and search again.",
            "from": {"query": origin, **sides["from"]},
            "to": {"query": destination, **sides["to"]},
        }, status=300)

    options = parse_itinerary(response.data)
    if options is None:
        return provider_error(tfl.TfLBadResponse("Journey response had no journeys list"))
    if not options:
        return error(404, "no_journey_found", "TfL found no journey between these locations.")

    for option in options:
        option["selection"] = make_selection_token(request.user, origin, destination, option)
    return JsonResponse({
        "status": "ok",
        "provider": tfl.PROVIDER,
        "fetched_at": timezone.now().isoformat(),
        "from": origin,
        "to": destination,
        "options": options,
    })


# -------------------------------------------------------- saved journeys ---
@api_view(["GET", "POST"])
def journeys_collection(request):
    if request.method == "GET":
        journeys = SavedJourney.objects.filter(owner=request.user).prefetch_related("legs")
        items = [serialize_journey(j, request) for j in journeys]
        return JsonResponse({"count": len(items), "results": items})

    try:
        data = read_json(request)
        unknown = set(data) - {"name", "selection"}
        if unknown:
            raise ValueError(f"Unsupported field(s): {', '.join(sorted(unknown))}.")
        name = clean_name(data["name"]) if data.get("name") is not None else None
    except ValueError as exc:
        return error(400, "invalid_input", str(exc))
    try:
        payload = read_selection_token(request.user, data.get("selection"))
    except SelectionError as exc:
        return error(400, exc.code, exc.message)

    journey = create_saved_journey(request.user, payload, name)
    journey = owned_journey(request, journey.pk)
    resp = JsonResponse(serialize_journey(journey, request), status=201)
    resp["Location"] = reverse("api-journey-detail", args=[journey.pk])
    return resp


@api_view(["GET", "PATCH", "DELETE"])
def journey_detail(request, journey_id):
    journey = owned_journey(request, journey_id)
    if journey is None:
        return not_found()

    if request.method == "GET":
        return JsonResponse(serialize_journey(journey, request))

    if request.method == "DELETE":
        journey.delete()  # legs are removed by ON DELETE CASCADE
        return HttpResponse(status=204)

    try:
        data = read_json(request)
        unknown = set(data) - PATCHABLE_FIELDS
        if unknown:
            raise ValueError(
                f"Unsupported field(s): {', '.join(sorted(unknown))}. "
                f"PATCH accepts: {', '.join(sorted(PATCHABLE_FIELDS))}."
            )
        if not data:
            raise ValueError("Send at least one of: name, selection.")
        name = clean_name(data["name"]) if "name" in data else None
    except ValueError as exc:
        return error(400, "invalid_input", str(exc))

    payload = None
    if "selection" in data:
        try:
            payload = read_selection_token(request.user, data["selection"])
        except SelectionError as exc:
            return error(400, exc.code, exc.message)

    if payload is not None:
        replace_route(journey, payload)
    if name is not None:
        journey.name = name
        journey.save(update_fields=["name", "updated_at"])
    return JsonResponse(serialize_journey(owned_journey(request, journey.pk), request))


@api_view(["GET"])
def journey_status(request, journey_id):
    """Live TfL check of an owned journey; also stored as its latest status."""
    journey = owned_journey(request, journey_id)
    if journey is None:
        return not_found()
    result = check_journey_status(journey)
    nothing_verified = not result["is_complete"] and not result["lines_checked"] and result["lines_unverified"]
    if nothing_verified and result["status"] == SavedJourney.STATUS_UNKNOWN:
        resp = JsonResponse(result, status=503)
        if result.get("retry_after"):
            resp["Retry-After"] = str(result["retry_after"])
        return resp
    return JsonResponse(result)


# ---------------------------------------------------------------- alerts ---
@api_view(["GET"])
def alerts_list(request):
    """GET /cloud/api/alerts/ - the logged-in user's alerts, newest first."""
    alerts = Alert.objects.filter(journey__owner=request.user).select_related("journey")
    items = [serialize_alert(a) for a in alerts]
    return JsonResponse({"count": len(items), "results": items})


@api_view(["POST"])
def alerts_check(request):
    """POST /cloud/api/alerts/check/ - check my journeys now ("check my journeys" button).

    Returns only the alerts that are new from this check.
    """
    client = tfl.get_client()
    new_alerts = []
    for journey in SavedJourney.objects.filter(owner=request.user):
        new_alerts += check_journey_and_alert(journey, client=client)
    items = [serialize_alert(a) for a in new_alerts]
    return JsonResponse({"count": len(items), "new_alerts": items})
