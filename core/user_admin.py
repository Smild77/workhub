"""
User and group management for system administrators (the /api/admin endpoints).

All writes of this feature live here; core/user_api.py only parses input and calls these
functions. Errors are raised as ValidationError(code=...) / Conflict(code) / PermissionDenied
and become the standard error JSON (docs/ARCHITECTURE.md section 4). Passwords are never
written to the audit log.
"""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth import get_user_model, password_validation, update_session_auth_hash
from django.contrib.auth.models import Group
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.db.models.deletion import ProtectedError
from django.db.models.functions import Lower

from . import registry, view_as
from .errors import Conflict
from .models import ApiToken, Level, ModuleAccess, Profile
from .services import audit

User = get_user_model()

MAX_PASSWORD = 128
ADMIN_ACTIONS = ("edit", "reset_password", "deactivate", "activate")


def _err(message: str, code: str, field: str | None = None) -> ValidationError:
    return ValidationError(message, code=code, params={"field": field} if field else None)


# --- Reading --------------------------------------------------------------------------------


def _profile(user):
    try:
        return user.profile
    except ObjectDoesNotExist:
        return None


def is_admin_account(user) -> bool:
    return user.is_active and (user.is_staff or user.is_superuser)


def other_admins_exist(user) -> bool:
    """Is there an active staff/superuser account besides `user`?"""
    return (
        User.objects.filter(is_active=True)
        .filter(Q(is_staff=True) | Q(is_superuser=True))
        .exclude(pk=user.pk)
        .exists()
    )


def can_touch(actor, target) -> bool:
    """Only a superuser may change a superuser's account."""
    return actor.is_superuser or not target.is_superuser


def actions_for(actor, target) -> list[str]:
    if not can_touch(actor, target):
        return []
    actions = ["edit", "reset_password"]
    if not target.is_active:
        actions.append("activate")
    elif target.pk != actor.pk and (not is_admin_account(target) or other_admins_exist(target)):
        actions.append("deactivate")
    return actions


def user_out(user, actor) -> dict:
    profile = _profile(user)
    return {
        "id": user.pk,
        "username": user.get_username(),
        "first_name": user.first_name,
        "last_name": user.last_name,
        "full_name": (user.get_full_name() or "").strip(),
        "email": user.email,
        "department": profile.department if profile else "",
        "is_staff": user.is_staff,
        "is_superuser": user.is_superuser,
        "is_active": user.is_active,
        "groups": [{"id": g.pk, "name": g.name} for g in sorted(user.groups.all(), key=lambda g: g.name.lower())],
        "last_login": user.last_login,
        "date_joined": user.date_joined,
        "must_change_password": bool(profile and profile.must_change_password),
        "actions": actions_for(actor, user),
    }


def list_users(q: str = "", group_id: int | None = None, status: str = "all"):
    if status not in ("all", "active", "inactive"):
        raise _err("Unknown status", "invalid_choice", "status")
    qs = User.objects.select_related("profile").prefetch_related("groups")
    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "inactive":
        qs = qs.filter(is_active=False)
    if group_id:
        qs = qs.filter(groups__id=group_id)
    for token in (q or "").split():  # every word must match something: "somchai it" finds Somchai in IT
        qs = qs.filter(
            Q(username__icontains=token)
            | Q(first_name__icontains=token)
            | Q(last_name__icontains=token)
            | Q(email__icontains=token)
            | Q(profile__department__icontains=token)
        )
    return qs.order_by(Lower("username"), "pk")


def get_user(user_id: int):
    try:
        return User.objects.select_related("profile").prefetch_related("groups").get(pk=user_id)
    except User.DoesNotExist:
        from django.http import Http404

        raise Http404 from None


def group_out(group, member_count: int, levels: dict[str, int]) -> dict:
    full = {spec.key: 0 for spec in registry.all_modules()}
    full.update({k: v for k, v in levels.items() if k in full})
    return {"id": group.pk, "name": group.name, "member_count": member_count, "levels": full}


def list_groups() -> list[dict]:
    groups = list(Group.objects.annotate(members=Count("user", distinct=True)).order_by(Lower("name"), "pk"))
    levels: dict[int, dict[str, int]] = {}
    for row in ModuleAccess.objects.values("group_id", "module", "level"):
        levels.setdefault(row["group_id"], {})[row["module"]] = row["level"]
    return [group_out(g, g.members, levels.get(g.pk, {})) for g in groups]


def get_group_out(group_id: int) -> dict:
    return next(g for g in list_groups() if g["id"] == group_id)


def modules_out() -> list[dict]:
    return [{"key": s.key, "name": s.name, "ready": s.is_ready} for s in registry.all_modules()]


# --- Validation helpers ------------------------------------------------------------------------


def _clean_text(value: str | None, field: str, max_length: int, required: bool = False) -> str:
    value = (value or "").strip()
    if required and not value:
        raise _err("This field is required", "required", field)
    if len(value) > max_length:
        raise _err(f"At most {max_length} characters", "too_long", field)
    return value


def _clean_email(value: str | None) -> str:
    email = _clean_text(value, "email", 254)
    if email:
        try:
            validate_email(email)
        except ValidationError:
            raise _err("Enter a valid email address", "invalid_email", "email") from None
    return email


def _clean_username(value: str, exclude_pk: int | None = None) -> str:
    username = _clean_text(value, "username", 150, required=True)
    try:
        UnicodeUsernameValidator()(username)
    except ValidationError:
        raise _err("Only letters, digits and @ . + - _ are allowed", "invalid_username", "username") from None
    taken = User.objects.filter(username__iexact=username)
    if exclude_pk:
        taken = taken.exclude(pk=exclude_pk)
    if taken.exists():
        raise _err("This username is already taken", "username_taken", "username")
    return username


def _check_password(password: str, user) -> str:
    if not password:
        raise _err("This field is required", "required", "password")
    if len(password) > MAX_PASSWORD:
        raise _err(f"At most {MAX_PASSWORD} characters", "too_long", "password")
    try:
        password_validation.validate_password(password, user)
    except ValidationError as exc:
        raise ValidationError(
            [ValidationError(" ".join(e.messages), code=e.code, params={"field": "password"}) for e in exc.error_list]
        ) from None
    return password


def _groups(ids: list[int], field: str) -> list[Group]:
    wanted = set(ids)
    groups = list(Group.objects.filter(pk__in=wanted))
    if len(groups) != len(wanted):
        raise _err("A group was not found", "group_not_found", field)
    return groups


def _group_names(groups) -> str:
    return ", ".join(sorted(g.name for g in groups)) or "-"


# --- Users -----------------------------------------------------------------------------------


def create_user(actor, data: dict, request=None):
    username = _clean_username(data["username"])
    first_name = _clean_text(data.get("first_name"), "first_name", 150)
    last_name = _clean_text(data.get("last_name"), "last_name", 150)
    email = _clean_email(data.get("email"))
    department = _clean_text(data.get("department"), "department", Profile._meta.get_field("department").max_length)
    groups = _groups(data.get("group_ids") or [], "group_ids")
    is_staff = bool(data.get("is_staff"))
    if is_staff and not actor.is_superuser:
        raise PermissionDenied("forbidden")
    candidate = User(username=username, first_name=first_name, last_name=last_name, email=email)
    password = _check_password(data.get("password") or "", candidate)
    try:
        with transaction.atomic():
            user = User.objects.create_user(
                username, email=email, password=password, first_name=first_name, last_name=last_name, is_staff=is_staff
            )
            Profile.objects.create(
                user=user, department=department, must_change_password=bool(data.get("must_change_password", True))
            )
            user.groups.set(groups)
    except IntegrityError:
        raise _err("This username is already taken", "username_taken", "username") from None
    audit(
        actor,
        "core",
        "user_create",
        f"created user {username} (groups: {_group_names(groups)}; staff: {is_staff}; "
        f"must change password: {bool(data.get('must_change_password', True))})",
        obj=user,
        request=request,
    )
    return get_user(user.pk)


def _would_lose_admin(user, is_staff: bool | None = None, is_active: bool | None = None) -> bool:
    """Would the change take `user` out of the set of active staff/superusers?"""
    staff = user.is_staff if is_staff is None else is_staff
    active = user.is_active if is_active is None else is_active
    return is_admin_account(user) and not (active and (staff or user.is_superuser))


def update_user(actor, user, data: dict, request=None):
    """`data` holds only the fields the caller sent."""
    if not can_touch(actor, user):
        raise PermissionDenied("forbidden")
    changes = []
    update_fields = []
    if "first_name" in data:
        user.first_name = _clean_text(data["first_name"], "first_name", 150)
        update_fields.append("first_name")
    if "last_name" in data:
        user.last_name = _clean_text(data["last_name"], "last_name", 150)
        update_fields.append("last_name")
    if "email" in data:
        user.email = _clean_email(data["email"])
        update_fields.append("email")
    new_groups = _groups(data["group_ids"], "group_ids") if data.get("group_ids") is not None else None
    if data.get("is_staff") is not None and bool(data["is_staff"]) != user.is_staff:
        if not actor.is_superuser:
            raise PermissionDenied("forbidden")
        if _would_lose_admin(user, is_staff=bool(data["is_staff"])) and not other_admins_exist(user):
            raise Conflict("last_admin", "This is the last administrator")
        user.is_staff = bool(data["is_staff"])
        update_fields.append("is_staff")
        changes.append(f"staff: {user.is_staff}")
    profile = Profile.for_user(user)
    profile_fields = []
    if data.get("department") is not None:
        profile.department = _clean_text(data["department"], "department", Profile._meta.get_field("department").max_length)
        profile_fields.append("department")
    if data.get("must_change_password") is not None:
        profile.must_change_password = bool(data["must_change_password"])
        profile_fields.append("must_change_password")
        changes.append(f"must change password: {profile.must_change_password}")
    with transaction.atomic():
        if update_fields:
            user.save(update_fields=update_fields)
        if profile_fields:
            profile.save(update_fields=profile_fields)
        if new_groups is not None:
            before = set(user.groups.all())
            user.groups.set(new_groups)
            if before != set(new_groups):
                changes.append(f"groups: {_group_names(before)} -> {_group_names(new_groups)}")
    touched = [f for f in update_fields if f in ("first_name", "last_name", "email")] + [
        f for f in profile_fields if f == "department"
    ]
    if touched:
        changes.insert(0, "fields: " + ", ".join(touched))
    audit(actor, "core", "user_update", f"updated user {user.get_username()} ({'; '.join(changes) or 'no changes'})", obj=user, request=request)
    return get_user(user.pk)


def reset_password(actor, user, password: str, must_change_password: bool = True, request=None):
    if not can_touch(actor, user):
        raise PermissionDenied("forbidden")
    password = _check_password(password, user)
    user.set_password(password)  # changes the session hash: every open session of this user ends
    user.save(update_fields=["password"])
    Profile.objects.update_or_create(user=user, defaults={"must_change_password": bool(must_change_password)})
    # (Acting as that person: the session belongs to the administrator, leave it alone.)
    if user.pk == actor.pk and request is not None and not view_as.real_user(request):
        update_session_auth_hash(request, user)  # do not log the administrator out of their own session
    # The account may be compromised: every API token of the person stops working too.
    revoked = ApiToken.objects.filter(user=user, revoked=False).update(revoked=True)
    audit(
        actor,
        "core",
        "user_password_reset",
        f"reset the password of {user.get_username()} (must change: {bool(must_change_password)}; "
        f"revoked {revoked} API token(s))",
        obj=user,
        request=request,
    )
    return get_user(user.pk)


def set_active(actor, user, active: bool, request=None):
    if not can_touch(actor, user):
        raise PermissionDenied("forbidden")
    if not active:
        if user.pk == actor.pk:
            raise Conflict("cannot_deactivate_self", "You cannot deactivate your own account")
        if _would_lose_admin(user, is_active=False) and not other_admins_exist(user):
            raise Conflict("last_admin", "This is the last administrator")
    if user.is_active != active:
        user.is_active = active
        user.save(update_fields=["is_active"])
        audit(
            actor,
            "core",
            "user_activate" if active else "user_deactivate",
            f"{'activated' if active else 'deactivated'} user {user.get_username()}",
            obj=user,
            request=request,
        )
    return get_user(user.pk)


def batch_groups(actor, user_ids: list[int], add_ids: list[int], remove_ids: list[int], request=None) -> int:
    ids = set(user_ids)
    if not ids:
        raise _err("Pick at least one user", "required", "user_ids")
    if not add_ids and not remove_ids:
        raise _err("Pick at least one group", "required", "add_group_ids")
    if set(add_ids) & set(remove_ids):
        raise _err("A group cannot be both added and removed", "groups_overlap", "add_group_ids")
    add = _groups(add_ids, "add_group_ids")
    remove = _groups(remove_ids, "remove_group_ids")
    users = list(User.objects.filter(pk__in=ids))
    if len(users) != len(ids):
        raise _err("A user was not found", "user_not_found", "user_ids")
    if any(not can_touch(actor, u) for u in users):
        raise PermissionDenied("forbidden")
    with transaction.atomic():
        for u in users:
            if add:
                u.groups.add(*add)
            if remove:
                u.groups.remove(*remove)
    names = ", ".join(sorted(u.get_username() for u in users))
    audit(
        actor,
        "core",
        "user_batch_groups",
        f"batch groups for {len(users)} user(s) [{names}]: add [{_group_names(add)}], remove [{_group_names(remove)}]",
        request=request,
    )
    return len(users)


# --- Groups ----------------------------------------------------------------------------------


def _clean_levels(levels: dict[str, int]) -> dict[str, int]:
    known = {s.key for s in registry.all_modules()}
    for key, level in levels.items():
        if key not in known:
            raise _err(f"Unknown module {key}", "unknown_module", "levels")
        if level not in Level.values:
            raise _err("Invalid level", "invalid_choice", "levels")
    return dict(levels)


def _clean_group_name(name: str, exclude_pk: int | None = None) -> str:
    name = _clean_text(name, "name", Group._meta.get_field("name").max_length, required=True)
    taken = Group.objects.filter(name__iexact=name)
    if exclude_pk:
        taken = taken.exclude(pk=exclude_pk)
    if taken.exists():
        raise _err("This name is already in use", "name_taken", "name")
    return name


def _apply_levels(group, levels: dict[str, int]) -> None:
    for key, level in levels.items():
        if level == Level.NONE:
            ModuleAccess.objects.filter(group=group, module=key).delete()
        else:
            ModuleAccess.objects.update_or_create(group=group, module=key, defaults={"level": level})


def _levels_text(levels: dict[str, int]) -> str:
    return ", ".join(f"{k}={Level(v).name.lower()}" for k, v in sorted(levels.items())) or "-"


def create_group(actor, name: str, levels: dict[str, int], request=None) -> Group:
    name = _clean_group_name(name)
    levels = _clean_levels(levels)
    try:
        with transaction.atomic():
            group = Group.objects.create(name=name)
            _apply_levels(group, levels)
    except IntegrityError:
        raise _err("This name is already in use", "name_taken", "name") from None
    audit(actor, "core", "group_create", f"created group {name} (levels: {_levels_text(levels)})", obj=group, request=request)
    return group


def update_group(actor, group, name: str | None, levels: dict[str, int] | None, request=None) -> Group:
    old_name = group.name
    changes = []
    if name is not None and name.strip() != old_name:
        if old_name == settings.WORKHUB_TECHNICIAN_GROUP:
            raise Conflict("group_in_use", "This group name is set in the server configuration")
        group.name = _clean_group_name(name, exclude_pk=group.pk)
        changes.append(f"renamed from {old_name}")
    elif name is not None:
        _clean_group_name(name, exclude_pk=group.pk)  # still validates length / emptiness
    cleaned = _clean_levels(levels) if levels is not None else {}
    with transaction.atomic():
        if changes:
            group.save(update_fields=["name"])
        if cleaned:
            before = {a.module: a.level for a in ModuleAccess.objects.filter(group=group)}
            _apply_levels(group, cleaned)
            diff = {k: v for k, v in cleaned.items() if before.get(k, 0) != v}
            if diff:
                changes.append(f"levels: {_levels_text(diff)}")
    audit(actor, "core", "group_update", f"updated group {group.name} ({'; '.join(changes) or 'no changes'})", obj=group, request=request)
    return group


def _used_elsewhere(group) -> bool:
    """Does another module point at this group (a review step, a document category, ...)?
    Checked generically through Django's reverse relations (hidden ones too, and the hidden join
    tables of many-to-many fields) so core needs no imports of modules."""
    ignore = {ModuleAccess, User.groups.through, Group.permissions.through}
    for rel in Group._meta.get_fields(include_hidden=True):
        if not (rel.auto_created and not rel.concrete and (rel.one_to_many or rel.one_to_one)):
            continue
        if rel.related_model in ignore:
            continue
        if rel.related_model._default_manager.filter(**{rel.field.name: group.pk}).exists():
            return True
    return False


def delete_group(actor, group, request=None) -> None:
    if group.name == settings.WORKHUB_TECHNICIAN_GROUP:
        raise Conflict("group_in_use", "This group is used by the server configuration")
    if group.user_set.exists():
        raise Conflict("group_has_members", "Move the members out of this group first")
    if _used_elsewhere(group):
        raise Conflict("group_in_use", "This group is used by another part of the system")
    name, pk = group.name, group.pk
    try:
        with transaction.atomic():
            group.delete()
    except ProtectedError:
        raise Conflict("group_in_use", "This group is used by another part of the system") from None
    audit(actor, "core", "group_delete", f"deleted group {name} (id {pk})", request=request)
