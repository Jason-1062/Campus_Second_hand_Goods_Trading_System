from __future__ import annotations

from django.http import HttpRequest
from django.shortcuts import redirect


class StaffAdminOnlyMiddleware:
    """Ensure staff users only access custom admin pages.

    Requirement: admins should not have normal user capabilities.
    Policy:
    - If a user is authenticated and is_staff, they are redirected to /admin/stats/
      whenever they try to access non-admin app pages.
    - Allows access to:
      - /admin/stats (and trailing slash)
      - /admin/items/... and /admin/transactions/...
      - auth endpoints: /login/, /logout/
      - static/media files
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest):
        path = request.path or '/'

        if getattr(request, 'user', None) is not None and request.user.is_authenticated and request.user.is_staff:
            allowed_prefixes = (
                '/admin/stats',
                '/admin/items/',
                '/admin/transactions/',
                '/static/',
                '/media/',
            )
            allowed_exact = (
                '/login/',
                '/logout/',
            )

            if not (path in allowed_exact or path.startswith(allowed_prefixes)):
                return redirect('/admin/stats/')

        return self.get_response(request)
