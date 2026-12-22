"""
The single NinjaAPI mounted at /api/. Every endpoint requires login (session
or token) unless it explicitly says auth=None. Errors always come back in the
shape described in docs/ARCHITECTURE.md §4.
"""

import logging

from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from ninja import NinjaAPI
from ninja.errors import AuthenticationError, HttpError
from ninja.errors import ValidationError as NinjaValidationError

from core import view_as
from core.api import router as core_router
from core.auth import API_AUTH
from core.errors import AppError, TooManyAttempts
from core.health import router as health_router
from core.user_api import router as admin_router
from documents.api import router as documents_router
from maintenance.api import router as maintenance_router
from reviews.api import router as reviews_router

log = logging.getLogger(__name__)

api = NinjaAPI(
    title="WorkHub API",
    version="1",
    auth=API_AUTH,
    urls_namespace="api",
    docs_decorator=staff_member_required,  # /api/docs only for staff
)


def _error(request, status: int, code: str, message: str = "", errors=None, headers=None):
    body = {"code": code, "message": message or code}
    if errors:
        body["errors"] = errors
    response = api.create_response(request, body, status=status)
    for k, v in (headers or {}).items():
        response[k] = v
    return response


@api.exception_handler(AuthenticationError)
def on_auth_error(request, exc):
    return _error(request, 401, "not_authenticated", "Login required")


@api.exception_handler(PermissionDenied)
def on_forbidden(request, exc):
    known = {"csrf_failed", "password_change_required", *view_as.ERROR_CODES}
    code = str(exc) if str(exc) in known else "forbidden"
    return _error(request, 403, code, "You don't have permission to do this")


@api.exception_handler(Http404)
def on_not_found(request, exc):
    return _error(request, 404, "not_found", "Not found")


@api.exception_handler(TooManyAttempts)
def on_too_many(request, exc):
    return _error(request, 429, exc.code, exc.message, headers={"Retry-After": str(exc.retry_after)})


@api.exception_handler(AppError)
def on_app_error(request, exc):
    errors = exc.errors or ([{"field": exc.field, "code": exc.code, "message": exc.message}] if exc.field else None)
    return _error(request, exc.status, exc.code, exc.message, errors)


@api.exception_handler(ValidationError)
def on_validation(request, exc):
    """Django ValidationError raised by services / password validators."""
    errors = []
    if hasattr(exc, "error_dict"):
        for field, field_errors in exc.error_dict.items():
            for e in field_errors:
                errors.append({"field": field, "code": e.code or "invalid", "message": " ".join(e.messages)})
    else:
        for e in exc.error_list:
            field = (e.params or {}).get("field") if isinstance(e.params, dict) else None
            errors.append({"field": field, "code": e.code or "invalid", "message": " ".join(e.messages)})
    # A single service error becomes the top-level code too (easy for the UI).
    code = errors[0]["code"] if len(errors) == 1 else "validation"
    return _error(request, 400, code, errors[0]["message"] if errors else "Invalid", errors)


@api.exception_handler(NinjaValidationError)
def on_schema_error(request, exc):
    errors = []
    for e in exc.errors:
        loc = [str(p) for p in e.get("loc", [])]
        # "body.payload.x", "form.x", "file.x" -> "x" (the frontend looks the input up by field name)
        while loc and loc[0] in ("body", "payload", "query", "path", "form", "file"):
            loc.pop(0)
        errors.append({"field": ".".join(loc) or None, "code": e.get("type", "invalid"), "message": e.get("msg", "")})
    return _error(request, 422, "invalid_input", "Invalid input", errors)


@api.exception_handler(HttpError)
def on_http_error(request, exc):
    message = str(exc)
    code = "csrf_failed" if "CSRF" in message else {401: "not_authenticated", 403: "forbidden", 404: "not_found"}.get(
        exc.status_code, "error"
    )
    return _error(request, exc.status_code, code, message)


@api.exception_handler(Exception)
def on_unexpected(request, exc):
    log.exception("Unhandled API error")
    return _error(request, 500, "server_error", "Something went wrong")


api.add_router("/", core_router)
api.add_router("/health", health_router)
api.add_router("/admin", admin_router)
api.add_router("/maintenance", maintenance_router)
api.add_router("/reviews", reviews_router)
api.add_router("/documents", documents_router)
