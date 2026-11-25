"""Route-specific disruption matching for saved journeys.

Public entry point: ``check_journey_status(journey, client=None, save=True)``.
The REST status endpoint and any monitoring/alerting job should both call it.

Algorithm
---------
1. Collect the distinct TfL line ids of the saved journey's legs. Walking and
   cycling legs have no line id and are ``not_applicable``; any other leg
   without a line id is ``unknown`` (missing identifier) - never "good".
2. Fetch ``/Line/{ids}/Status?detail=true`` once for all those lines (cached
   for TFL_STATUS_CACHE_SECONDS). If TfL rejects the batch with 404 (one id no
   longer exists), each line is fetched individually so the others still get
   checked. Timeouts, 429s, 5xx and malformed bodies make the affected legs
   ``unknown``; partial results from other legs are kept.
3. For each leg, each non-good line status of that leg's line is classified:
   * not current (validity periods exist and none is "now")  -> ``upcoming``
     (reported, but does not change the overall status);
   * ``affectedStops`` given: overlaps the leg's stops -> ``segment``
     (confirmed); no overlap -> ``elsewhere_on_line`` (ignored);
   * ``affectedRoutes`` given: no overlap with the leg's stops ->
     ``elsewhere_on_line``; overlap and every section is partial ->
     ``segment``; overlap but TfL lists whole routes -> ``whole_line``
     (confirmed) for closures/suspensions, otherwise ``line`` advisory;
   * no location detail: closures/suspensions of the whole line
     (Closed, Suspended, Not Running, Service Closed) -> ``whole_line``
     (confirmed); anything else -> ``line`` advisory.
   Disruptions on lines the journey does not use are never fetched, so a
   Central line suspension cannot affect a Jubilee-only journey.
4. Overall status: ``disrupted`` if any confirmed match, else ``advisory`` if
   any line-level advisory, else ``unknown`` if any leg could not be verified,
   else ``no_relevant_disruption``.

Road coverage: the Journey Planner legs we store do not carry TfL road ids, so
road disruptions are *not* matched; the result says so explicitly.
"""

import hashlib

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from . import tfl
from .models import SavedJourney

NON_TRANSIT_MODES = {"walking", "cycle", "cycle-hire"}
GOOD_SEVERITIES = {10, 18, 19}  # Good Service / No Issues / Information
WHOLE_LINE_SEVERITIES = {1, 2, 16, 20}  # Closed, Suspended, Not Running, Service Closed

ROAD_COVERAGE = {
    "checked": False,
    "reason": (
        "TfL Journey Planner legs do not include TfL road identifiers, so road "
        "disruptions cannot be matched to this route. Bus legs are checked via "
        "their bus line status instead."
    ),
}


def _status_cache_key(line_ids):
    return "tfl:line-status:" + ",".join(sorted(line_ids))


def _fetch_statuses(client, line_ids):
    """Return ({line_id: [lineStatus,...]}, {line_id: error_dict})."""
    statuses, errors = {}, {}
    if not line_ids:
        return statuses, errors

    def store(lines):
        for line in lines:
            if isinstance(line, dict) and line.get("id"):
                statuses[line["id"]] = [s for s in line.get("lineStatuses") or [] if isinstance(s, dict)]

    def error_for(exc):
        err = {"code": exc.code, "message": str(exc)}
        if exc.retry_after:
            err["retry_after"] = exc.retry_after
        return err

    cache_key = _status_cache_key(line_ids)
    cached = cache.get(cache_key)
    if cached is not None:
        store(cached)
    else:
        try:
            lines = client.line_statuses(line_ids)
            cache.set(cache_key, lines, settings.TFL_STATUS_CACHE_SECONDS)
            store(lines)
        except tfl.TfLNotFound:
            # One unknown id fails the whole batch; check lines one by one.
            for line_id in line_ids:
                try:
                    store(client.line_statuses([line_id]))
                except tfl.TfLError as exc:
                    errors[line_id] = error_for(exc)
                    if isinstance(exc, tfl.TfLRateLimited):
                        break
        except tfl.TfLError as exc:
            for line_id in line_ids:
                errors[line_id] = error_for(exc)

    for line_id in line_ids:
        if line_id not in statuses and line_id not in errors:
            errors[line_id] = {
                "code": "provider_bad_response",
                "message": "TfL did not return a status for this line.",
            }
    return statuses, errors


def _ids_of(stop):
    stop = stop or {}
    return {stop.get("id"), stop.get("naptanId"), stop.get("stationNaptan")} - {None, ""}


def _is_current(status):
    periods = status.get("validityPeriods") or []
    return not periods or any(p.get("isNow") for p in periods if isinstance(p, dict))


def classify(status, leg_stop_ids):
    """Return (scope, matched_stop_names) for one TfL lineStatus and one leg."""
    severity = status.get("statusSeverity")
    disruption = status.get("disruption") or {}
    leg_stops = set(leg_stop_ids)

    affected_stops = [s for s in disruption.get("affectedStops") or [] if isinstance(s, dict)]
    if affected_stops:
        hits = [s.get("commonName") or s.get("id") for s in affected_stops if _ids_of(s) & leg_stops]
        return ("segment", hits) if hits else ("elsewhere_on_line", [])

    routes = [r for r in disruption.get("affectedRoutes") or [] if isinstance(r, dict)]
    if routes:
        section_ids, names = set(), {}
        for route in routes:
            for entry in route.get("routeSectionNaptanEntrySequence") or []:
                stop = (entry or {}).get("stopPoint") or {}
                for i in _ids_of(stop):
                    section_ids.add(i)
                    names[i] = stop.get("commonName") or i
        overlap = section_ids & leg_stops
        if not overlap:
            return "elsewhere_on_line", []
        if any(r.get("isEntireRouteSection") for r in routes):
            # Whole routes listed: a closure/suspension of the entire route
            # certainly covers this leg; delays do not tell us where they are.
            return ("whole_line", []) if severity in WHOLE_LINE_SEVERITIES else ("line", [])
        return "segment", sorted({names[i] for i in overlap})

    if severity in WHOLE_LINE_SEVERITIES:
        return "whole_line", []
    return "line", []


def disruption_key(line_id, status):
    """Stable id for 'the same continuing disruption' across checks."""
    disruption = status.get("disruption") or {}
    basis = "|".join([
        line_id,
        str(status.get("statusSeverity")),
        disruption.get("category") or "",
        (status.get("reason") or disruption.get("description") or "").strip(),
    ])
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]


def _evaluate_leg(leg, statuses, errors):
    base = {
        "order": leg.order,
        "mode": leg.mode,
        "summary": leg.summary,
        "line_id": leg.line_id or None,
        "line_name": leg.line_name or None,
        "matches": [],
        "upcoming": [],
        "ignored": [],
    }
    if leg.mode in NON_TRANSIT_MODES:
        return {**base, "result": "not_applicable", "note": "Walking/cycling leg: no TfL line to check."}
    if not leg.line_id:
        return {**base, "result": "unknown", "error": {
            "code": "missing_identifier", "message": "TfL gave no line id for this leg, so it cannot be checked."}}
    if leg.line_id in errors:
        return {**base, "result": "unknown", "error": errors[leg.line_id]}

    for status in statuses.get(leg.line_id, []):
        if status.get("statusSeverity") in GOOD_SEVERITIES:
            continue
        scope, stops = classify(status, leg.stop_ids or [])
        disruption = status.get("disruption") or {}
        item = {
            "key": disruption_key(leg.line_id, status),
            "line_id": leg.line_id,
            "severity": status.get("statusSeverity"),
            "severity_description": status.get("statusSeverityDescription"),
            "category": disruption.get("category"),
            "reason": status.get("reason") or disruption.get("description"),
            "scope": scope,
            "confirmed": scope in ("segment", "whole_line"),
            "matched_stops": stops,
            "validity_periods": [
                {"from": p.get("fromDate"), "to": p.get("toDate"), "is_now": p.get("isNow")}
                for p in status.get("validityPeriods") or [] if isinstance(p, dict)
            ],
        }
        if not _is_current(status):
            base["upcoming"].append(item)
        elif scope == "elsewhere_on_line":
            base["ignored"].append(item)
        else:
            base["matches"].append(item)

    if any(m["confirmed"] for m in base["matches"]):
        result = "disrupted"
    elif base["matches"]:
        result = "advisory"
    else:
        result = "no_relevant_disruption"
    return {**base, "result": result}


def check_journey_status(journey, client=None, save=True):
    """Check one saved journey against live TfL line status.

    Returns a JSON-serialisable dict. When ``save`` is true the result is
    stored on the journey as its latest known status.
    """
    client = client or tfl.get_client()
    legs = list(journey.legs.all())
    line_ids = []
    for leg in legs:
        if leg.line_id and leg.mode not in NON_TRANSIT_MODES and leg.line_id not in line_ids:
            line_ids.append(leg.line_id)

    statuses, errors = _fetch_statuses(client, line_ids)
    leg_results = [_evaluate_leg(leg, statuses, errors) for leg in legs]
    results = {r["result"] for r in leg_results}
    checkable = [r for r in leg_results if r["result"] != "not_applicable"]
    verified = [r for r in checkable if r["result"] != "unknown"]

    if "disrupted" in results:
        overall = SavedJourney.STATUS_DISRUPTED
    elif "advisory" in results:
        overall = SavedJourney.STATUS_ADVISORY
    elif "unknown" in results:
        overall = SavedJourney.STATUS_UNKNOWN
    else:
        overall = SavedJourney.STATUS_CLEAR

    retry_after = max((e.get("retry_after") or 0 for e in errors.values()), default=0) or None
    checked_at = timezone.now()
    result = {
        "journey_id": journey.pk,
        "status": overall,
        "is_complete": len(verified) == len(checkable),
        "checked_at": checked_at.isoformat(),
        "provider": tfl.PROVIDER,
        "source": "TfL Unified API /Line/{ids}/Status?detail=true",
        "lines_checked": [l for l in line_ids if l not in errors],
        "lines_unverified": [l for l in line_ids if l in errors],
        "legs": leg_results,
        "roads": ROAD_COVERAGE,
        "retry_after": retry_after,
    }
    if save:
        journey.last_status = overall
        journey.last_checked_at = checked_at
        journey.last_status_detail = result
        journey.save(update_fields=["last_status", "last_checked_at", "last_status_detail"])
    return result
