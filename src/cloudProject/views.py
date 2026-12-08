from django.shortcuts import render
from django.http import HttpResponse
from django.contrib.auth.views import redirect_to_login
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
# Create your views here.


def index(request):
    return HttpResponse("Hello world, Hello cloud")

def signup(request):
    """Create an account, log the user in, then go to the dashboard.
    Passwords are stored as salted hashes (PBKDF2), never plain text."""
    if request.user.is_authenticated:
        return redirect("dashboard")
    next_url = request.POST.get("next", request.GET.get("next", ""))
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        next_url = ""
        
    if request.method == "POST":
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect(next_url or "dashboard")
    else:
        form = UserCreationForm()

    return render(request, "cloudProject/signup.html", {"form": form, "next": next_url})

def dashboard(request):
    """Main page (draft). Anyone can view it.

    Pressing "Monitor route" sends ?origin=...&destination=... here.
    - If either box is empty, show an error message.
    - If the visitor isn't logged in, send them to login first
      (they come back here with the same From/To filled in).
    """
    origin = request.GET.get("origin", "").strip()
    destination = request.GET.get("destination", "").strip()
    submitted = "origin" in request.GET or "destination" in request.GET
    error = ""

    if submitted:
        if not origin or not destination:
            error = "Please enter Postcode and your destination."
        elif not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())

    context = {
        "origin": origin,
        "destination": destination,
        "submitted": submitted,
        "error": error,
    }
    return render(request, "cloudProject/dashboard.html", context)