from django.conf import settings
from django.db import models


# Create your models here.
# NOTE (Can): this model was added earlier by a teammate. It is not wired up as
# AUTH_USER_MODEL and stores `password` as a plain CharField, so the
# application uses django.contrib.auth's User (hashed passwords) instead.
# Saved journeys reference settings.AUTH_USER_MODEL, not this class.
class user(models.Model):
    username = models.CharField(max_length=100, unique=True)
    email = models.EmailField(max_length=100)
    password = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class SavedJourney(models.Model):
    """A journey option the user picked from a TfL search and wants monitored.

    The ordered legs of the *selected* option are stored in JourneyLeg, so a
    later status check examines exactly that option and never re-runs the
    search.
    """

    STATUS_UNCHECKED = "unchecked"
    STATUS_CLEAR = "no_relevant_disruption"
    STATUS_ADVISORY = "advisory"
    STATUS_DISRUPTED = "disrupted"
    STATUS_UNKNOWN = "unknown"
    STATUS_CHOICES = [
        (STATUS_UNCHECKED, "Not checked yet"),
        (STATUS_CLEAR, "No relevant disruption"),
        (STATUS_ADVISORY, "Line-level advisory"),
        (STATUS_DISRUPTED, "Relevant disruption"),
        (STATUS_UNKNOWN, "Unable to verify"),
    ]

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_journeys"
    )
    name = models.CharField(max_length=100)
    # What was sent to TfL (postcode, place name, or a refined TfL value).
    origin_query = models.CharField(max_length=200)
    destination_query = models.CharField(max_length=200)
    # Human-readable names TfL resolved those to.
    origin_name = models.CharField(max_length=200, blank=True)
    destination_name = models.CharField(max_length=200, blank=True)
    summary = models.CharField(max_length=500)
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)
    planned_departure = models.DateTimeField(null=True, blank=True)
    planned_arrival = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Latest known result of a status check (a snapshot, not alert history).
    last_status = models.CharField(max_length=32, choices=STATUS_CHOICES, default=STATUS_UNCHECKED)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_status_detail = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["owner", "-created_at"])]

    def __str__(self):
        return f"{self.name} ({self.owner})"


class JourneyLeg(models.Model):
    """One ordered leg of a SavedJourney, copied from the selected TfL option."""

    journey = models.ForeignKey(SavedJourney, on_delete=models.CASCADE, related_name="legs")
    order = models.PositiveSmallIntegerField()
    mode = models.CharField(max_length=40)  # TfL mode id: walking, bus, tube, ...
    summary = models.CharField(max_length=300)
    line_id = models.CharField(max_length=60, blank=True)  # TfL line id, "" for walking
    line_name = models.CharField(max_length=100, blank=True)
    direction = models.CharField(max_length=200, blank=True)
    departure_stop_id = models.CharField(max_length=40, blank=True)
    departure_stop_name = models.CharField(max_length=200, blank=True)
    arrival_stop_id = models.CharField(max_length=40, blank=True)
    arrival_stop_name = models.CharField(max_length=200, blank=True)
    # Ordered TfL stop ids/naptan ids covered by this leg (departure,
    # intermediate stops, arrival) plus alternative ids for the same stops.
    stop_ids = models.JSONField(default=list, blank=True)
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["journey", "order"]
        constraints = [
            models.UniqueConstraint(fields=["journey", "order"], name="unique_leg_order_per_journey")
        ]

    def __str__(self):
        return f"{self.order}: {self.summary}"
