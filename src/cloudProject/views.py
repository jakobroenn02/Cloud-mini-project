from django.shortcuts import render
from django.http import HttpResponse
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.shortcuts import redirect, render
# Create your views here.


def index(request):
    return HttpResponse("Hello world, Hello cloud")

def signup(request):
    """Create an account, log the user in, then go to the dashboard.
    Passwords are stored as salted hashes (PBKDF2), never plain text."""
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect("dashboard")
    else:
        form = UserCreationForm()

    return render(request, "cloudProject/signup.html", {"form": form})


@login_required
def dashboard(request):
    """Main page: route form and alerts (placeholder data for now)."""
    sample_alerts = [
        {"severity": "high", "title": "Central line: severe delays",
         "detail": "Signal failure at Liverpool Street.", "time": "16:42"},
        {"severity": "medium", "title": "A12 roadworks",
         "detail": "Lane closures near Bow Interchange.", "time": "15:10"},
    ]
    return render(request, "cloudProject/dashboard.html", {"alerts": sample_alerts})