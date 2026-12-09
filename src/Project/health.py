"""Answer Kubernetes and load balancer health probes before host validation.

Probes reach a pod by its IP address (Host: 10.x.x.x:8000). That host is not in
ALLOWED_HOSTS, so Django would answer 400 before any view runs and the pod
would never become ready. This middleware sits first in MIDDLEWARE and answers
/healthz itself. It only says the process is serving requests; the database
check stays in /cloud/api/health/, which is reached through the public host.
"""

from django.http import HttpResponse

HEALTH_PATH = "/healthz"


class HealthCheckMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # request.path does not validate the Host header; get_host() would.
        if request.path == HEALTH_PATH:
            return HttpResponse("ok", content_type="text/plain")
        return self.get_response(request)
