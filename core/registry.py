"""
Module registry.

Every feature area of WorkHub (แจ้งซ่อม, รีวิวเอกสาร, ฟอร์มเอกสาร, ...) is a
"module". A module registers itself here once (in its AppConfig.ready) and the
core then knows how to:

  * show it in the navigation for people who can see it
  * offer it in the permission settings (ModuleAccess)
  * collect its items for the "งานของฉัน" home page

Adding a new module later = new Django app + one register() call. Nothing in
core has to change.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable


@dataclass
class WorkSection:
    """One box on the "งานของฉัน" page.

    `key` names the box for the frontend (i18n key "<module>.work.<key>").
    `title`/`help_text` are only a Thai fallback; the frontend renders its own
    text from the key.
    """

    title: str
    items: Iterable
    count: int = 0
    empty_text: str = "ไม่มีงานค้าง"
    more_url: str | None = None
    tone: str = "default"  # default | attention | danger | info
    help_text: str = ""
    key: str = ""


@dataclass
class ModuleSpec:
    key: str
    name: str
    description: str
    icon: str
    order: int = 100
    my_work: Callable | None = field(default=None, repr=False)
    # Turns one item of a WorkSection into a JSON-safe dict for /api/me/work.
    work_item: Callable | None = field(default=None, repr=False)
    # Where the module lives in the frontend, e.g. "/maintenance/".
    # None = not built yet ("เร็วๆ นี้").
    frontend_path: str | None = None
    # Per-object check for files: may `user` see this object (the thing an
    # attachment hangs on)? GET /api/files/{id} calls it after the module level
    # check. None = module level is enough.
    can_view_object: Callable | None = field(default=None, repr=False)

    @property
    def is_ready(self) -> bool:
        return self.frontend_path is not None


_REGISTRY: dict[str, ModuleSpec] = {}


def register(spec: ModuleSpec) -> ModuleSpec:
    _REGISTRY[spec.key] = spec
    return spec


def get(key: str) -> ModuleSpec | None:
    return _REGISTRY.get(key)


def all_modules() -> list[ModuleSpec]:
    return sorted(_REGISTRY.values(), key=lambda m: (m.order, m.name))


def module_choices() -> list[tuple[str, str]]:
    """Used as `choices` for ModuleAccess.module (Django accepts a callable)."""
    return [(m.key, m.name) for m in all_modules()]
