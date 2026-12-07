"""Journey search parsing, selection tokens and saved-journey persistence.

How the selected option is remembered
-------------------------------------
``GET /cloud/api/journey-options/`` turns each TfL itinerary into a normalised
option (ordered legs, modes, line ids, stop ids, times) and attaches a
``selection`` token: the option itself, signed with Django's SECRET_KEY via
``django.core.signing``. The dashboard sends the token of the option the user
picked back in ``POST /cloud/api/journeys/``. The server verifies the
signature (so the client cannot alter legs or line ids), checks it was issued
to the same user and is not older than JOURNEY_SELECTION_MAX_AGE_SECONDS, and
stores exactly those legs. Nothing is re-searched at save time, so choosing
the second option saves the second option. The token is stateless, so any
deployed instance sharing the same SECRET_KEY can validate it.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.urls import reverse

from .models import JourneyLeg, SavedJourney

LONDON = ZoneInfo("Europe/London")
SELECTION_SALT = "cloudProject.journey-selection.v1"
NON_TRANSIT_MODES = {"walking", "cycle", "cycle-hire"}


class SelectionError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------- parsing ---
def _london_iso(value):
    """TfL Journey Planner times are London local time without an offset."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=LONDON)
    return dt.isoformat()


def _unique(values):
    seen, out = set(), []
    for v in values:
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def _point_ids(point):
    point = point or {}
    return [point.get("naptanId"), point.get("individualStopId"), point.get("stationNaptan")]


def _parse_leg(order, leg):
    mode = ((leg.get("mode") or {}).get("id") or "unknown")[:40]
    instruction = leg.get("instruction") or {}
    route = next(
        (r for r in leg.get("routeOptions") or [] if (r.get("lineIdentifier") or {}).get("id")),
        None,
    )
    line = (route or {}).get("lineIdentifier") or {}
    dep = leg.get("departurePoint") or {}
    arr = leg.get("arrivalPoint") or {}
    path_ids = [sp.get("id") for sp in (leg.get("path") or {}).get("stopPoints") or []]
    directions = (route or {}).get("directions") or []
    return {
        "order": order,
        "mode": mode,
        "summary": (instruction.get("summary") or mode)[:300],
        "line_id": (line.get("id") or "")[:60],
        "line_name": (line.get("name") or (route or {}).get("name") or "")[:100],
        "direction": (directions[0] if directions else "")[:200],
        "departure_stop_id": (dep.get("naptanId") or "")[:40],
        "departure_stop_name": (dep.get("commonName") or "")[:200],
        "arrival_stop_id": (arr.get("naptanId") or "")[:40],
        "arrival_stop_name": (arr.get("commonName") or "")[:200],
        "stop_ids": _unique(_point_ids(dep) + path_ids + _point_ids(arr)),
        "duration_minutes": leg.get("duration"),
        "departure_time": _london_iso(leg.get("departureTime")),
        "arrival_time": _london_iso(leg.get("arrivalTime")),
    }


def parse_journey(index, journey):
    legs = [_parse_leg(i, leg) for i, leg in enumerate(journey.get("legs") or [])]
    if not legs:
        return None
    transit = [l for l in legs if l["mode"] not in NON_TRANSIT_MODES]
    summary = " → ".join(l["summary"] for l in transit) if transit else legs[0]["summary"]
    return {
        "index": index,
        "summary": summary[:500],
        "duration_minutes": journey.get("duration"),
        "departure_time": _london_iso(journey.get("startDateTime")),
        "arrival_time": _london_iso(journey.get("arrivalDateTime")),
        "origin_name": legs[0]["departure_stop_name"],
        "destination_name": legs[-1]["arrival_stop_name"],
        "modes": _unique(l["mode"] for l in legs),
        "line_ids": _unique(l["line_id"] for l in legs),
        "legs": legs,
    }


def parse_itinerary(data):
    """Return normalised options from a TfL ItineraryResult (HTTP 200)."""
    journeys = data.get("journeys") if isinstance(data, dict) else None
    if not isinstance(journeys, list):
        return None
    options = []
    for journey in journeys:
        if isinstance(journey, dict):
            option = parse_journey(len(options), journey)
            if option:
                options.append(option)
    return options


def parse_disambiguation(data):
    """Return {"from": {...}, "to": {...}} from a TfL DisambiguationResult (HTTP 300).

    Each side has ``match_status`` ("identified", "list", "notidentified",
    "empty") and ``options`` the user can pick; the option's ``value`` is
    passed back as the new ``from`` / ``to`` query parameter.
    """
    result = {}
    for side, key in (("from", "fromLocationDisambiguation"), ("to", "toLocationDisambiguation")):
        block = data.get(key) or {}
        options = []
        for opt in block.get("disambiguationOptions") or []:
            place = opt.get("place") or {}
            name = (place.get("commonName") or "").strip(" ,")
            value = (opt.get("parameterValue") or "").strip()
            if not name or not value or value.startswith(","):
                continue  # TfL sometimes returns blank placeholder matches
            options.append({
                "value": value,
                "name": name,
                "place_type": place.get("placeType"),
                "match_quality": opt.get("matchQuality"),
            })
        status = block.get("matchStatus") or "unknown"
        if status == "list" and not options:
            status = "notidentified"
        result[side] = {"match_status": status, "options": options[:10]}
    return result


# -------------------------------------------------------------- selection ---
def make_selection_token(user, origin_query, destination_query, option):
    payload = {"v": 1, "uid": user.pk, "from": origin_query, "to": destination_query, "option": option}
    return signing.dumps(payload, salt=SELECTION_SALT, compress=True)


def read_selection_token(user, token):
    if not isinstance(token, str) or not token:
        raise SelectionError("invalid_selection", "selection must be the token from a journey option.")
    try:
        payload = signing.loads(
            token, salt=SELECTION_SALT, max_age=settings.JOURNEY_SELECTION_MAX_AGE_SECONDS
        )
    except signing.SignatureExpired:
        raise SelectionError("selection_expired", "This journey option has expired. Search again.")
    except signing.BadSignature:
        raise SelectionError("invalid_selection", "The selection token is not valid.")
    option = payload.get("option") if isinstance(payload, dict) else None
    if payload.get("uid") != user.pk or not isinstance(option, dict):
        raise SelectionError("invalid_selection", "The selection token is not valid for this user.")
    if not isinstance(option.get("legs"), list) or not option["legs"]:
        raise SelectionError("invalid_selection", "The selected option has no legs.")
    return payload


# ------------------------------------------------------------ persistence ---
def _dt(value):
    return datetime.fromisoformat(value) if value else None


def _apply_selection(journey, payload):
    option = payload["option"]
    journey.origin_query = str(payload.get("from", ""))[:200]
    journey.destination_query = str(payload.get("to", ""))[:200]
    journey.origin_name = (option.get("origin_name") or "")[:200]
    journey.destination_name = (option.get("destination_name") or "")[:200]
    journey.summary = (option.get("summary") or "")[:500]
    journey.duration_minutes = option.get("duration_minutes")
    journey.planned_departure = _dt(option.get("departure_time"))
    journey.planned_arrival = _dt(option.get("arrival_time"))
    # A changed route invalidates the previous status snapshot.
    journey.last_status = SavedJourney.STATUS_UNCHECKED
    journey.last_checked_at = None
    journey.last_status_detail = None


def _create_legs(journey, option):
    JourneyLeg.objects.bulk_create([
        JourneyLeg(
            journey=journey,
            order=i,
            mode=leg.get("mode", "")[:40],
            summary=(leg.get("summary") or "")[:300],
            line_id=(leg.get("line_id") or "")[:60],
            line_name=(leg.get("line_name") or "")[:100],
            direction=(leg.get("direction") or "")[:200],
            departure_stop_id=(leg.get("departure_stop_id") or "")[:40],
            departure_stop_name=(leg.get("departure_stop_name") or "")[:200],
            arrival_stop_id=(leg.get("arrival_stop_id") or "")[:40],
            arrival_stop_name=(leg.get("arrival_stop_name") or "")[:200],
            stop_ids=[s for s in leg.get("stop_ids") or [] if isinstance(s, str)][:200],
            duration_minutes=leg.get("duration_minutes"),
        )
        for i, leg in enumerate(option["legs"])
    ])


@transaction.atomic
def create_saved_journey(user, payload, name=None):
    journey = SavedJourney(owner=user)
    _apply_selection(journey, payload)
    journey.name = (name or payload["option"].get("summary") or "My journey")[:100]
    journey.save()
    _create_legs(journey, payload["option"])
    return journey


@transaction.atomic
def replace_route(journey, payload):
    """Swap a saved journey's route for a newly selected option, atomically."""
    _apply_selection(journey, payload)
    journey.save()
    journey.legs.all().delete()
    _create_legs(journey, payload["option"])
    return journey


# --------------------------------------------------------- serialisation ---
def serialize_leg(leg):
    return {
        "order": leg.order,
        "mode": leg.mode,
        "summary": leg.summary,
        "line_id": leg.line_id or None,
        "line_name": leg.line_name or None,
        "direction": leg.direction or None,
        "departure_stop": {"id": leg.departure_stop_id or None, "name": leg.departure_stop_name or None},
        "arrival_stop": {"id": leg.arrival_stop_id or None, "name": leg.arrival_stop_name or None},
        "stop_ids": leg.stop_ids,
        "duration_minutes": leg.duration_minutes,
    }


def serialize_journey(journey, request=None):
    legs = list(journey.legs.all())
    url = reverse("api-journey-detail", args=[journey.pk])
    status_url = reverse("api-journey-status", args=[journey.pk])
    return {
        "id": journey.pk,
        "url": request.build_absolute_uri(url) if request else url,
        "status_url": request.build_absolute_uri(status_url) if request else status_url,
        "name": journey.name,
        "origin": {"query": journey.origin_query, "name": journey.origin_name or None},
        "destination": {"query": journey.destination_query, "name": journey.destination_name or None},
        "summary": journey.summary,
        "duration_minutes": journey.duration_minutes,
        "planned_departure": journey.planned_departure.astimezone(LONDON).isoformat() if journey.planned_departure else None,
        "planned_arrival": journey.planned_arrival.astimezone(LONDON).isoformat() if journey.planned_arrival else None,
        "modes": _unique(l.mode for l in legs),
        "line_ids": _unique(l.line_id for l in legs),
        "legs": [serialize_leg(l) for l in legs],
        "latest_status": {
            "status": journey.last_status,
            "checked_at": journey.last_checked_at.isoformat() if journey.last_checked_at else None,
            "detail": journey.last_status_detail,
            "note": "Stored result of the most recent status check; call status_url for a live check.",
        },
        "created_at": journey.created_at.isoformat(),
        "updated_at": journey.updated_at.isoformat(),
    }
