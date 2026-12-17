from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.dispatch import receiver

from .services import audit


@receiver(user_logged_in)
def log_login(sender, request, user, **kwargs):
    audit(user, "core", "login", f"{user.get_username()} เข้าสู่ระบบ", request=request)


@receiver(user_login_failed)
def log_login_failed(sender, credentials, request=None, **kwargs):
    username = (credentials or {}).get("username", "")
    audit(None, "core", "login_failed", f"เข้าสู่ระบบไม่สำเร็จ: {username}"[:500], request=request)
