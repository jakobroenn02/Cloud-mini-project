from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView



urlpatterns = [
    path("", RedirectView.as_view(pattern_name="dashboard")),
    path('admin/', admin.site.urls),
    path('cloud/', include('cloudProject.urls')) ,
]
