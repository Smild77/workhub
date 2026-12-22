"""
How API callers prove who they are. Used by config/api.py for every endpoint.

* Browser: Django session cookie (set by POST /api/auth/login). Unsafe methods
  must send the X-CSRFToken header — ninja's SessionAuth checks it.
* Scripts / other systems: "Authorization: Bearer wh_..." (core.models.ApiToken).

X-WorkHub-As (core/view_as.py) works with the session only; token requests ignore it.
"""

from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.security import HttpBearer, SessionAuth

from . import view_as
from .models import ApiToken, Profile

# While Profile.must_change_password is set, only these endpoints work (exact paths).
PASSWORD_CHANGE_ALLOWED = frozenset(
    {"/api/me", "/api/config", "/api/auth/csrf", "/api/auth/logout", "/api/auth/password"}
)


def enforce_password_change(request, user) -> None:
    """Raise PermissionDenied("password_change_required") (-> 403 with that code) when the user
    must choose a new password first and this request is not one of the few allowed calls."""
    if request.path_info.rstrip("/") in PASSWORD_CHANGE_ALLOWED:
        return
    if Profile.objects.filter(user=user, must_change_password=True).exists():
        raise PermissionDenied("password_change_required")


class TokenAuth(HttpBearer):
    def authenticate(self, request, token):
        if not token or not token.startswith("wh_"):
            return None
        try:
            api_token = ApiToken.objects.select_related("user").get(token_hash=ApiToken.hash(token))
        except ApiToken.DoesNotExist:
            return None
        user = api_token.user
        if not api_token.is_valid or not user.is_active:
            return None
        # Touch at most once a minute to avoid a write on every request.
        now = timezone.now()
        if not api_token.last_used_at or (now - api_token.last_used_at).total_seconds() > 60:
            ApiToken.objects.filter(pk=api_token.pk).update(last_used_at=now)
        request.user = user  # so permission helpers work the same for both kinds of auth
        enforce_password_change(request, user)
        return user


class ActiveSessionAuth(SessionAuth):
    """Session auth (with CSRF check on unsafe methods) that also rejects
    users deactivated after they logged in."""

    def authenticate(self, request, key):
        user = super().authenticate(request, key)
        if user is not None and not user.is_active:
            return None
        if user is not None:
            # The logged-in person's own flag. It is not enforced for a user they act as.
            enforce_password_change(request, user)
            user = view_as.apply(request, user)
        return user


session_auth = ActiveSessionAuth()
token_auth = TokenAuth()

# Order matters: a request with a Bearer header is checked as a token first.
API_AUTH = [token_auth, session_auth]
