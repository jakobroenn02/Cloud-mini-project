from django.urls import include, path
from django.contrib.auth import admin, views as auth_views
from . import views

urlpatterns = [
        path("", views.index, name="index"),

        # Main page (dashboard draft) and login/logout
        path("dashboard/", views.dashboard, name="dashboard"),
        path("signup/", views.signup, name="signup"),
        path("login/", auth_views.LoginView.as_view (template_name="cloudProject/login.html",
        redirect_authenticated_user=True, ), name="login"),        
        path("logout/", auth_views.LogoutView.as_view(), name="logout"),
]
