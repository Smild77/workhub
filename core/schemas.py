from datetime import datetime
from typing import Any

from ninja import Field, Schema


class LoginIn(Schema):
    username: str
    password: str


class PasswordChangeIn(Schema):
    old_password: str
    new_password: str


class LanguageIn(Schema):
    language: str


class ThemeIn(Schema):
    theme: str


class ConfigOut(Schema):
    site_name: str
    accent: str


class DepartmentIn(Schema):
    department: str = ""


class ModuleOut(Schema):
    key: str
    ready: bool
    level: int
    order: int
    path: str | None  # where to link from the menu (frontend page of the module)


class RealUserOut(Schema):
    id: int
    name: str


class ActingAsOut(Schema):
    real_user: RealUserOut


class MeOut(Schema):
    id: int
    username: str
    display_name: str
    first_name: str
    last_name: str
    email: str
    is_staff: bool
    is_superuser: bool
    language: str
    theme: str
    groups: list[str]
    has_signature: bool
    department: str
    must_change_password: bool
    view_as_enabled: bool
    acting_as: ActingAsOut | None
    modules: list[ModuleOut]
    unread: int


class WorkSectionOut(Schema):
    module: str
    key: str
    count: int
    tone: str
    items: list[dict[str, Any]]
    more_url: str | None


class NotificationOut(Schema):
    id: int
    module: str
    code: str
    params: dict[str, Any]
    message: str
    url: str
    is_read: bool
    created_at: datetime
    actor: str | None


class NotificationPage(Schema):
    items: list[NotificationOut]
    count: int
    page: int
    pages: int


class CountOut(Schema):
    unread: int


class OkOut(Schema):
    ok: bool = True


class GoOut(Schema):
    url: str


class TokenIn(Schema):
    name: str
    days: int | None = Field(None, ge=1, le=3650)  # None = never expires


class TokenOut(Schema):
    id: int
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked: bool


class TokenCreatedOut(TokenOut):
    token: str  # shown once


class ErrorDetail(Schema):
    field: str | None = None
    code: str
    message: str


class ErrorOut(Schema):
    code: str
    message: str
    errors: list[ErrorDetail] = []


class AuditOut(Schema):
    id: int
    created_at: datetime
    actor: str | None
    actor_username: str | None
    acting_admin: str | None
    module: str
    action: str
    message: str
    object_repr: str
    ip_address: str | None


class AuditPage(Schema):
    items: list[AuditOut]
    count: int
    page: int
    pages: int


# --- User and group management (/api/admin, staff only) -------------------------------------


class GroupRefOut(Schema):
    id: int
    name: str


class AdminUserOut(Schema):
    id: int
    username: str
    first_name: str
    last_name: str
    full_name: str
    email: str
    department: str
    is_staff: bool
    is_superuser: bool
    is_active: bool
    groups: list[GroupRefOut]
    last_login: datetime | None
    date_joined: datetime
    must_change_password: bool
    actions: list[str]


class AdminUserPage(Schema):
    items: list[AdminUserOut]
    count: int
    page: int
    pages: int


class AdminUserCreateIn(Schema):
    username: str
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    department: str = ""
    group_ids: list[int] = []
    password: str
    must_change_password: bool = True
    is_staff: bool = False


class AdminUserPatchIn(Schema):
    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    department: str | None = None
    group_ids: list[int] | None = None
    must_change_password: bool | None = None
    is_staff: bool | None = None


class AdminPasswordResetIn(Schema):
    password: str
    must_change_password: bool = True


class AdminBatchGroupsIn(Schema):
    user_ids: list[int] = Field(..., max_length=500)
    add_group_ids: list[int] = []
    remove_group_ids: list[int] = []


class AdminBatchOut(Schema):
    updated: int


class AdminGroupOut(Schema):
    id: int
    name: str
    member_count: int
    levels: dict[str, int]  # module key -> Level (0 = no access)


class AdminGroupIn(Schema):
    name: str
    levels: dict[str, int] = {}


class AdminGroupPatchIn(Schema):
    name: str | None = None
    levels: dict[str, int] | None = None  # only the modules named here change


class AdminModuleOut(Schema):
    key: str
    name: str
    ready: bool
