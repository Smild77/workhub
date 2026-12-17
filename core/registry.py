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

from django.urls import NoReverseMatch, reverse


@dataclass
class WorkSection:
    """One box on the "งานของฉัน" page."""

    title: str
    items: Iterable
    template: str
    count: int = 0
    empty_text: str = "ไม่มีงานค้าง"
    more_url: str | None = None
    tone: str = "default"  # default | attention | danger
    help_text: str = ""


@dataclass
class ModuleSpec:
    key: str
    name: str
    description: str
    icon: str
    url_name: str | None = None  # None = not built yet ("เร็วๆ นี้")
    order: int = 100
    my_work: Callable | None = field(default=None, repr=False)

    @property
    def is_ready(self) -> bool:
        return self.url_name is not None

    @property
    def url(self) -> str | None:
        if not self.url_name:
            return None
        try:
            return reverse(self.url_name)
        except NoReverseMatch:
            return None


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
