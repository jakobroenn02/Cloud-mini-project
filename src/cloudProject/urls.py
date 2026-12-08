from django.urls import include, path
from django.contrib.auth import admin, views as auth_views
from . import api_views, views

# JSON REST API (Can). Full paths are /cloud/api/... because this file is
# mounted at "cloud/" in Project/urls.py.
api_urlpatterns = [
        path("health/", api_views.health, name="api-health"),
        path("csrf/", api_views.csrf, name="api-csrf"),
        path("journey-options/", api_views.journey_options, name="api-journey-options"),
        path("journeys/", api_views.journeys_collection, name="api-journeys"),
        path("journeys/<int:journey_id>/", api_views.journey_detail, name="api-journey-detail"),
        path("journeys/<int:journey_id>/status/", api_views.journey_status, name="api-journey-status"),
        path("alerts/", api_views.alerts_list, name="api-alerts"),
        path("alerts/check/", api_views.alerts_check, name="api-alerts-check"),
]

urlpatterns = [
        path("", views.index, name="index"),

        # Main page (dashboard draft) and login/logout
        path("dashboard/", views.dashboard, name="dashboard"),
        path("signup/", views.signup, name="signup"),
        path("login/", auth_views.LoginView.as_view (template_name="cloudProject/login.html",
        redirect_authenticated_user=True, ), name="login"),
        path("logout/", auth_views.LogoutView.as_view(), name="logout"),

        path("api/", include(api_urlpatterns)),
]
