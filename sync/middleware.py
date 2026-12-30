"""
Answers the health check (/api/ping) first, before host checks and the HTTPS redirect.
Hosting health checkers (Render, Railway) call the app directly over plain HTTP, sometimes
with a host name Django doesn't know; this keeps that from failing a deploy.
"""

from django.http import JsonResponse


class HealthCheckMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/api/ping" and request.method in {"GET", "HEAD"}:
            return JsonResponse({"ok": True})
        return self.get_response(request)
