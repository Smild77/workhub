"""
/api/admin/* - user and group management for system administrators (is_staff / superuser).
Thin: parse input, call core.user_admin, return schemas. Every endpoint answers 403 to anyone else.
"""

from django.contrib.auth.models import Group
from django.http import Http404
from ninja import Router

from . import user_admin as svc
from .api_utils import paginate
from .permissions import require_admin
from .schemas import (
    AdminBatchGroupsIn,
    AdminBatchOut,
    AdminGroupIn,
    AdminGroupOut,
    AdminGroupPatchIn,
    AdminModuleOut,
    AdminPasswordResetIn,
    AdminUserCreateIn,
    AdminUserOut,
    AdminUserPage,
    AdminUserPatchIn,
    OkOut,
)

router = Router(tags=["admin"])


@router.get("/users", response=AdminUserPage)
@require_admin
def list_users(request, q: str = "", group_id: int | None = None, status: str = "all", page: int = 1, size: int = 25):
    qs = svc.list_users(q, group_id, status)
    return paginate(qs, page, size, lambda u: svc.user_out(u, request.user))


@router.post("/users", response={201: AdminUserOut})
@require_admin
def create_user(request, payload: AdminUserCreateIn):
    user = svc.create_user(request.user, payload.model_dump(), request=request)
    return 201, svc.user_out(user, request.user)


# Fixed paths first: "/users/batch-groups" must not be read as a user id.
@router.post("/users/batch-groups", response=AdminBatchOut)
@require_admin
def batch_groups(request, payload: AdminBatchGroupsIn):
    n = svc.batch_groups(request.user, payload.user_ids, payload.add_group_ids, payload.remove_group_ids, request=request)
    return {"updated": n}


@router.get("/users/{user_id}", response=AdminUserOut)
@require_admin
def get_user(request, user_id: int):
    return svc.user_out(svc.get_user(user_id), request.user)


@router.patch("/users/{user_id}", response=AdminUserOut)
@require_admin
def patch_user(request, user_id: int, payload: AdminUserPatchIn):
    user = svc.update_user(request.user, svc.get_user(user_id), payload.model_dump(exclude_unset=True), request=request)
    return svc.user_out(user, request.user)


@router.post("/users/{user_id}/reset-password", response=AdminUserOut)
@require_admin
def reset_password(request, user_id: int, payload: AdminPasswordResetIn):
    user = svc.reset_password(
        request.user, svc.get_user(user_id), payload.password, payload.must_change_password, request=request
    )
    return svc.user_out(user, request.user)


@router.post("/users/{user_id}/deactivate", response=AdminUserOut)
@require_admin
def deactivate(request, user_id: int):
    return svc.user_out(svc.set_active(request.user, svc.get_user(user_id), False, request=request), request.user)


@router.post("/users/{user_id}/activate", response=AdminUserOut)
@require_admin
def activate(request, user_id: int):
    return svc.user_out(svc.set_active(request.user, svc.get_user(user_id), True, request=request), request.user)


@router.get("/groups", response=list[AdminGroupOut])
@require_admin
def list_groups(request):
    return svc.list_groups()


@router.post("/groups", response={201: AdminGroupOut})
@require_admin
def create_group(request, payload: AdminGroupIn):
    group = svc.create_group(request.user, payload.name, payload.levels, request=request)
    return 201, svc.get_group_out(group.pk)


def _group(group_id: int) -> Group:
    try:
        return Group.objects.get(pk=group_id)
    except Group.DoesNotExist:
        raise Http404 from None


@router.patch("/groups/{group_id}", response=AdminGroupOut)
@require_admin
def patch_group(request, group_id: int, payload: AdminGroupPatchIn):
    group = svc.update_group(request.user, _group(group_id), payload.name, payload.levels, request=request)
    return svc.get_group_out(group.pk)


@router.delete("/groups/{group_id}", response=OkOut)
@require_admin
def delete_group(request, group_id: int):
    svc.delete_group(request.user, _group(group_id), request=request)
    return {"ok": True}


@router.get("/modules", response=list[AdminModuleOut])
@require_admin
def list_modules(request):
    return svc.modules_out()
