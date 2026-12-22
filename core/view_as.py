"""
"Use as another user" (testing aid, docs/ARCHITECTURE.md section "View as").

A superuser who is logged in with a session may send "X-WorkHub-As: <user id>". For that one
request the API treats request.user as that user, keeps the administrator in request.real_user,
and core.services.audit() records the administrator next to the user. The session never changes.
Off unless settings.WORKHUB_ALLOW_VIEW_AS.
"""

from contextvars import ContextVar

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied

HEADER = "X-WorkHub-As"
ERROR_CODES = ("view_as_not_allowed", "view_as_target_not_allowed", "view_as_blocked")

# The administrator behind the current request. A context variable because most services call
# audit() without the request. ViewAsMiddleware clears it around every request.
_acting_admin: ContextVar = ContextVar("workhub_acting_admin", default=None)


def real_user(request):
    """The logged-in administrator when this request acts as someone else, else None."""
    return getattr(request, "real_user", None)


def acting_admin(request=None):
    return real_user(request) or _acting_admin.get()


def apply(request, user):
    """Session auth only: return the user this request acts as (`user` when there is no header)."""
    raw = request.headers.get(HEADER)
    if raw is None:
        return user
    if not (settings.WORKHUB_ALLOW_VIEW_AS and user.is_superuser):
        raise PermissionDenied("view_as_not_allowed")
    target = None
    if raw.isascii() and raw.isdigit() and len(raw) < 19:
        target = get_user_model().objects.filter(pk=int(raw), is_active=True, is_superuser=False).first()
    if target is None:
        raise PermissionDenied("view_as_target_not_allowed")
    request.real_user = user
    request.user = target
    _acting_admin.set(user)
    return target


def forbid(request) -> None:
    """For credentials (password, API tokens): they would outlive the test and escape the audit trail."""
    if real_user(request):
        raise PermissionDenied("view_as_blocked")


class ViewAsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _acting_admin.set(None)
        try:
            return self.get_response(request)
        finally:
            _acting_admin.reset(token)
