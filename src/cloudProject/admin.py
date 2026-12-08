from django.contrib import admin

from .models import Alert, JourneyLeg, SavedJourney


class JourneyLegInline(admin.TabularInline):
    model = JourneyLeg
    extra = 0


@admin.register(SavedJourney)
class SavedJourneyAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "owner", "summary", "last_status", "last_checked_at", "created_at")
    list_filter = ("last_status",)
    inlines = [JourneyLegInline]


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ("id", "journey", "line_id", "severity", "confirmed", "created_at")
    list_filter = ("confirmed", "line_id")
