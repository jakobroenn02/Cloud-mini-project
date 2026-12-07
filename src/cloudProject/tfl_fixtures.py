"""FIXTURE DATA - representative TfL Unified API payloads (not live data).

These payloads are trimmed copies of real TfL response shapes captured on
25 Nov 2026 (Journey Planner E1 4NS -> SE1 7PB, /Line/{ids}/Status?detail=true,
and a 300 disambiguation reply). Station ids are real TfL NaPTAN ids. The
disruption *scenarios* are invented so that tests and the fixture demo
(`manage.py demo_disruption_fixture`) can show every matching outcome without
depending on what TfL reports on the day.
"""

import copy

from . import tfl

# ------------------------------------------------------------ helpers ---


def _stop(naptan, name, individual=None):
    return {
        "naptanId": naptan,
        "individualStopId": individual or naptan,
        "commonName": name,
        "placeType": "StopPoint",
    }


def _place(name):
    return {"commonName": name, "placeType": "PointOfInterest"}


def _walk(dep, arr, summary, minutes, start, end):
    return {
        "duration": minutes,
        "instruction": {"summary": summary},
        "departureTime": start,
        "arrivalTime": end,
        "departurePoint": dep,
        "arrivalPoint": arr,
        "path": {"stopPoints": []},
        "routeOptions": [{"name": "", "directions": [""]}],
        "mode": {"id": "walking", "name": "walking"},
        "disruptions": [],
        "isDisrupted": False,
    }


def _ride(mode, line_id, line_name, dep, arr, path, summary, direction, minutes, start, end):
    return {
        "duration": minutes,
        "instruction": {"summary": summary},
        "departureTime": start,
        "arrivalTime": end,
        "departurePoint": dep,
        "arrivalPoint": arr,
        "path": {"stopPoints": [{"id": sid, "name": name, "type": "StopPoint"} for sid, name in path]},
        "routeOptions": [{
            "name": line_name,
            "directions": [direction],
            "lineIdentifier": {"id": line_id, "name": line_name, "type": "Line"},
        }],
        "mode": {"id": mode, "name": mode},
        "disruptions": [],
        "isDisrupted": False,
    }


# ----------------------------------------------------- stations used ---
STEPNEY_GREEN = _stop("940GZZLUSGN", "Stepney Green Underground Station")
EMBANKMENT = _stop("940GZZLUEMB", "Embankment Underground Station")
MILE_END = _stop("940GZZLUMED", "Mile End Underground Station")
BANK = _stop("940GZZLUBNK", "Bank Underground Station")
WATERLOO = _stop("940GZZLUWLO", "Waterloo Underground Station")
CANARY_WHARF = _stop("940GZZLUCYF", "Canary Wharf Underground Station")

# ----------------------------------------- Journey Planner (HTTP 200) ---
# E1 4NS -> SE1 7PB: option 0 uses the District line; option 1 uses the
# Central line then the Waterloo & City line.
JOURNEY_TWO_OPTIONS = {
    "$type": "Tfl.Api.Presentation.Entities.JourneyPlanner.ItineraryResult",
    "journeys": [
        {
            "startDateTime": "2026-11-25T09:01:00",
            "arrivalDateTime": "2026-11-25T09:44:00",
            "duration": 43,
            "legs": [
                _walk(_place("E1 4NS"), STEPNEY_GREEN, "Walk to Stepney Green Station", 6,
                      "2026-11-25T09:01:00", "2026-11-25T09:07:00"),
                _ride("tube", "district", "District", STEPNEY_GREEN, EMBANKMENT, [
                    ("940GZZLUWPL", "Whitechapel"), ("940GZZLUADE", "Aldgate East"),
                    ("940GZZLUTWH", "Tower Hill"), ("940GZZLUMMT", "Monument"),
                    ("940GZZLUCST", "Cannon Street"), ("940GZZLUMSH", "Mansion House"),
                    ("940GZZLUBKF", "Blackfriars"), ("940GZZLUTMP", "Temple"),
                    ("940GZZLUEMB", "Embankment"),
                ], "District line to Embankment", "Richmond", 22,
                    "2026-11-25T09:09:00", "2026-11-25T09:31:00"),
                _walk(EMBANKMENT, _place("SE1 7PB"), "Walk to SE1 7PB", 13,
                      "2026-11-25T09:31:00", "2026-11-25T09:44:00"),
            ],
        },
        {
            "startDateTime": "2026-11-25T09:02:00",
            "arrivalDateTime": "2026-11-25T09:46:00",
            "duration": 44,
            "legs": [
                _walk(_place("E1 4NS"), MILE_END, "Walk to Mile End", 9,
                      "2026-11-25T09:02:00", "2026-11-25T09:11:00"),
                _ride("tube", "central", "Central", MILE_END, BANK, [
                    ("940GZZLUBLG", "Bethnal Green"), ("940GZZLULVT", "Liverpool Street"),
                    ("940GZZLUBNK", "Bank"),
                ], "Central line to Bank", "West Ruislip", 9,
                    "2026-11-25T09:12:00", "2026-11-25T09:21:00"),
                _ride("tube", "waterloo-city", "Waterloo & City", BANK, WATERLOO, [
                    ("940GZZLUWLO", "Waterloo"),
                ], "Waterloo & City line to Waterloo", "Waterloo", 4,
                    "2026-11-25T09:26:00", "2026-11-25T09:30:00"),
                _walk(WATERLOO, _place("SE1 7PB"), "Walk to SE1 7PB", 16,
                      "2026-11-25T09:30:00", "2026-11-25T09:46:00"),
            ],
        },
    ],
}

# Canary Wharf -> Waterloo on the Jubilee line (used for matching scenarios).
JOURNEY_JUBILEE = {
    "journeys": [{
        "startDateTime": "2026-11-25T08:30:00",
        "arrivalDateTime": "2026-11-25T08:52:00",
        "duration": 22,
        "legs": [
            _walk(_place("E14 5AB"), CANARY_WHARF, "Walk to Canary Wharf Station", 4,
                  "2026-11-25T08:30:00", "2026-11-25T08:34:00"),
            _ride("tube", "jubilee", "Jubilee", CANARY_WHARF, WATERLOO, [
                ("940GZZLUCWR", "Canada Water"), ("940GZZLUBMY", "Bermondsey"),
                ("940GZZLULNB", "London Bridge"), ("940GZZLUSWK", "Southwark"),
                ("940GZZLUWLO", "Waterloo"),
            ], "Jubilee line to Waterloo", "Stanmore", 14,
                "2026-11-25T08:35:00", "2026-11-25T08:49:00"),
            _walk(WATERLOO, _place("SE1 7PB"), "Walk to SE1 7PB", 3,
                  "2026-11-25T08:49:00", "2026-11-25T08:52:00"),
        ],
    }],
}

JOURNEY_WALK_ONLY = {
    "journeys": [{
        "startDateTime": "2026-11-25T10:00:00",
        "arrivalDateTime": "2026-11-25T10:12:00",
        "duration": 12,
        "legs": [_walk(_place("E1 4NS"), _place("E1 4PA"), "Walk to E1 4PA", 12,
                       "2026-11-25T10:00:00", "2026-11-25T10:12:00")],
    }],
}

JOURNEY_EMPTY = {"journeys": []}

# ----------------------------------------- Disambiguation (HTTP 300) ---
DISAMBIGUATION_BANK = {
    "$type": "Tfl.Api.Presentation.Entities.JourneyPlanner.DisambiguationResult",
    "fromLocationDisambiguation": {"matchStatus": "identified"},
    "toLocationDisambiguation": {
        "matchStatus": "list",
        "disambiguationOptions": [
            {"parameterValue": "1000013", "matchQuality": 1000,
             "place": {"commonName": "City of London, Bank", "placeType": "StopPoint"}},
            {"parameterValue": "51.508173117253,-0.097661185688", "matchQuality": 964,
             "place": {"commonName": "Southwark, BANKSIDE", "placeType": "StopPoint"}},
        ],
    },
    "viaLocationDisambiguation": {"matchStatus": "empty"},
}

# What TfL returned live for an invalid postcode (ZZ99ZZZ): a blank match.
DISAMBIGUATION_INVALID = {
    "fromLocationDisambiguation": {
        "matchStatus": "list",
        "disambiguationOptions": [
            {"parameterValue": ",%20", "matchQuality": 197,
             "place": {"commonName": ",  ", "placeType": "StopPoint"}},
        ],
    },
    "toLocationDisambiguation": {"matchStatus": "identified"},
}

# --------------------------------------- Line status building blocks ---


def line(line_id, *statuses):
    return {"id": line_id, "name": line_id.title(), "lineStatuses": list(statuses) or [good_service(line_id)]}


def good_service(line_id):
    return {"lineId": line_id, "statusSeverity": 10, "statusSeverityDescription": "Good Service",
            "validityPeriods": []}


def disruption_status(line_id, severity, description, reason, *, stops=None, routes=None,
                      is_now=True, category="RealTime"):
    return {
        "lineId": line_id,
        "statusSeverity": severity,
        "statusSeverityDescription": description,
        "reason": reason,
        "validityPeriods": [{"fromDate": "2026-11-25T06:00:00Z", "toDate": "2026-11-26T01:29:00Z",
                             "isNow": is_now}],
        "disruption": {
            "category": category,
            "description": reason,
            "affectedStops": [
                {"id": sid, "naptanId": sid, "stationNaptan": sid, "commonName": name}
                for sid, name in (stops or [])
            ],
            "affectedRoutes": routes or [],
        },
    }


def route_section(stop_ids, entire=False, name="Section"):
    return {
        "name": name,
        "isEntireRouteSection": entire,
        "routeSectionNaptanEntrySequence": [
            {"ordinal": i, "stopPoint": {"id": sid, "naptanId": sid, "stationNaptan": sid, "commonName": sid}}
            for i, sid in enumerate(stop_ids)
        ],
    }


JUBILEE_SEGMENT_DISRUPTION = disruption_status(
    "jubilee", 3, "Part Suspended",
    "Jubilee Line: No service between Canada Water and Waterloo due to a signal failure at London Bridge.",
    stops=[("940GZZLUCWR", "Canada Water Underground Station"),
           ("940GZZLUBMY", "Bermondsey Underground Station"),
           ("940GZZLULNB", "London Bridge Underground Station"),
           ("940GZZLUSWK", "Southwark Underground Station")],
)
JUBILEE_ELSEWHERE_DISRUPTION = disruption_status(
    "jubilee", 5, "Part Closure",
    "Jubilee Line: No service between Wembley Park and Stanmore.",
    stops=[("940GZZLUSTM", "Stanmore Underground Station"),
           ("940GZZLUCPK", "Canons Park Underground Station")],
    category="PlannedWork",
)
JUBILEE_LINE_DELAYS = disruption_status(
    "jubilee", 9, "Minor Delays", "Jubilee Line: Minor delays due to an earlier customer incident.",
)
CENTRAL_SUSPENSION = disruption_status(
    "central", 2, "Suspended", "Central Line: Suspended due to a power failure.",
)


class FakeTfLClient:
    """Stand-in for tfl.TfLClient used by tests and the fixture demo.

    ``journey`` is (status, data) or an exception; ``lines`` maps line id to a
    TfL Line dict (or an exception to raise when that line is requested).
    """

    def __init__(self, journey=None, lines=None, line_error=None):
        self.journey = journey
        self.lines = lines or {}
        self.line_error = line_error
        self.calls = []

    def journey_results(self, origin, destination, extra_params=None):
        self.calls.append(("journey", origin, destination, dict(extra_params or {})))
        if isinstance(self.journey, Exception):
            raise self.journey
        status, data = self.journey
        return tfl.TfLResponse(status, copy.deepcopy(data))

    def line_statuses(self, line_ids):
        self.calls.append(("lines", tuple(line_ids)))
        if self.line_error:
            raise self.line_error
        out = []
        for line_id in line_ids:
            value = self.lines.get(line_id)
            if isinstance(value, Exception):
                if len(line_ids) > 1:
                    raise tfl.TfLNotFound("one id unknown in batch", status=404)
                raise value
            if value is not None:
                out.append(copy.deepcopy(value))
        return out
