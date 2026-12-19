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


class MeOut(Schema):
    id: int
    username: str
    display_name: str
    first_name: str
    last_name: str
    email: str
    is_staff: bool
    language: str
    theme: str
    groups: list[str]
    has_signature: bool
    department: str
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
