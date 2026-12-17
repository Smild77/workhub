"""
Permission helpers.

A user's level in a module = the highest level among all groups they belong
to. Superusers are always MANAGE. Inactive / anonymous users are NONE.
"""

from functools import wraps

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Max

from . import registry
from .models import Level, ModuleAccess

_CACHE_ATTR = "_workhub_levels"


def _levels_for(user) -> dict[str, int]:
    cached = getattr(user, _CACHE_ATTR, None)
    if cached is not None:
        return cached
    rows = (
        ModuleAccess.objects.filter(group__user=user)
        .values("module")
        .annotate(level=Max("level"))
    )
    levels = {row["module"]: row["level"] for row in rows}
    setattr(user, _CACHE_ATTR, levels)
    return levels


def clear_cache(user) -> None:
    if hasattr(user, _CACHE_ATTR):
        delattr(user, _CACHE_ATTR)


def get_level(user, module: str) -> int:
    if user is None or not user.is_authenticated or not user.is_active:
        return Level.NONE
    if user.is_superuser:
        return Level.MANAGE
    return _levels_for(user).get(module, Level.NONE)


def has_level(user, module: str, level: int) -> bool:
    return get_level(user, module) >= level


def require_level(user, module: str, level: int) -> None:
    if not has_level(user, module, level):
        raise PermissionDenied("ไม่มีสิทธิ์ใช้งานส่วนนี้")


def module_required(module: str, level: int = Level.VIEW):
    """View decorator: login + at least `level` in `module`, else 403."""

    def decorator(view):
        @login_required
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            require_level(request.user, module, level)
            request.module_level = get_level(request.user, module)
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


def visible_modules(user) -> list[tuple[registry.ModuleSpec, int]]:
    """Modules to show in the menu: ready ones the user can at least VIEW,
    plus not-yet-built ones (shown greyed out as "เร็วๆ นี้")."""
    result = []
    for spec in registry.all_modules():
        level = get_level(user, spec.key)
        if spec.is_ready and level >= Level.VIEW:
            result.append((spec, level))
        elif not spec.is_ready:
            result.append((spec, level))
    return result


def user_ids_with_level(module: str, level: int) -> set[int]:
    """IDs of active users whose level in `module` is at least `level`."""
    User = get_user_model()
    group_ids = ModuleAccess.objects.filter(module=module, level__gte=level).values("group_id")
    ids = set(User.objects.filter(is_active=True, groups__id__in=group_ids).values_list("id", flat=True))
    ids |= set(User.objects.filter(is_active=True, is_superuser=True).values_list("id", flat=True))
    return ids
