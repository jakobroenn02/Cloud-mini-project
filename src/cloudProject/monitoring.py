"""Monitoring: check saved journeys and create alerts for new disruptions.

Used by the `check_journeys` management command (for a schedule) and by the
"check my journeys" API endpoint (for a button on the dashboard).
"""

from .disruptions import check_journey_status
from .models import Alert


def check_journey_and_alert(journey, client=None):
    """Check one journey with TfL and return the alerts that are new this time.

    A disruption that was already alerted on is skipped, because each one has a
    stable `key` and the Alert table allows only one row per journey and key.
    If TfL could not be reached, there are no matches, so no alert is made
    (the journey's status is saved as "unknown" instead).
    """
    result = check_journey_status(journey, client=client)

    new_alerts = []
    for leg in result["legs"]:
        for match in leg["matches"]:
            alert, created = Alert.objects.get_or_create(
                journey=journey,
                key=match["key"],
                defaults={
                    "line_id": match["line_id"],
                    "severity": match["severity_description"] or "",
                    "reason": match["reason"] or "",
                    "confirmed": match["confirmed"],
                },
            )
            if created:
                new_alerts.append(alert)
    return new_alerts


def serialize_alert(alert):
    """Turn an Alert into a dict for the JSON API."""
    return {
        "id": alert.id,
        "journey_id": alert.journey_id,
        "journey_name": alert.journey.name,
        "line_id": alert.line_id,
        "severity": alert.severity,
        "reason": alert.reason,
        "confirmed": alert.confirmed,
        "created_at": alert.created_at.isoformat(),
    }
