from django.conf import settings

from .permissions import visible_modules
from .services import unread_count


def workhub(request):
    user = getattr(request, "user", None)
    ctx = {
        "workhub_name": settings.WORKHUB_SITE_NAME,
        "bell_poll_seconds": settings.WORKHUB_BELL_POLL_SECONDS,
        "max_upload_mb": settings.WORKHUB_MAX_UPLOAD_MB,
        "technician_group": settings.WORKHUB_TECHNICIAN_GROUP,
    }
    if user is not None and user.is_authenticated:
        ctx["nav_modules"] = visible_modules(user)
        ctx["unread_notifications"] = unread_count(user)
    return ctx
