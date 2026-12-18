"""
Exceptions services can raise; config/api.py turns them into the standard
error JSON (see docs/ARCHITECTURE.md §4).

Usual choices:
  * django.core.exceptions.ValidationError(msg, code="note_required", params={"field": "note"})  -> 400
  * django.core.exceptions.PermissionDenied                                                   -> 403
  * Conflict("already_taken")  (state changed under you)                                        -> 409
"""


class AppError(Exception):
    status = 400

    def __init__(
        self,
        code: str,
        message: str = "",
        field: str | None = None,
        status: int | None = None,
        errors: list[dict] | None = None,
    ):
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.field = field
        # Optional full list for the "errors" key ([{"field", "code", "message"}]),
        # e.g. every problem found in an uploaded template.
        self.errors = errors
        if status is not None:
            self.status = status


class Conflict(AppError):
    status = 409


class TooManyAttempts(AppError):
    status = 429

    def __init__(self, retry_after: int = 900):
        super().__init__("too_many_attempts", "Too many attempts, try again later")
        self.retry_after = retry_after
