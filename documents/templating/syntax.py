"""The placeholder grammar of form templates (docs/DOCUMENTS.md §2).

    {{ name }}   {{ name:type }}

`name` is lower-case ASCII, `type` one of the TYPES below. Anything else that
looks like template code ({% %}, {# #}, expressions, unknown types) is an error
at import time, so the Jinja sandbox used for Word files is only a second line
of defence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

TAG = re.compile(r"\{\{(.*?)\}\}", re.S)
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ROW_RE = re.compile(r"^(.+)_(\d+)$")
STATEMENT_MARKS = ("{%", "%}", "{#", "#}")

SIMPLE_TYPES = ("text", "longtext", "number", "money", "date", "check")
INPUT_TYPES = SIMPLE_TYPES + ("select",)
ALL_TYPES = INPUT_TYPES + ("sum",)  # what a stored field's "type" can be
MAX_FIELDS = 200
MAX_OPTIONS = 30
MAX_OPTION_LENGTH = 100
MAX_STEPS = 9

SYSTEM_NAMES = frozenset(
    {"doc_number", "doc_date", "doc_date_long", "today", "title", "requester", "department", "requester_sign"}
    | {f"step{n}_{part}" for n in range(1, MAX_STEPS + 1) for part in ("name", "date", "sign")}
)
SIGN_NAMES = frozenset({"requester_sign"} | {f"step{n}_sign" for n in range(1, MAX_STEPS + 1)})


class TagError(Exception):
    """A placeholder that does not follow the grammar. `code` is the import error code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Tag:
    name: str
    type: str | None = None  # None = written without a type
    options: list[str] = field(default_factory=list)  # select choices / ["long"] for dates / [base] for sum

    @property
    def is_system(self) -> bool:
        return self.name in SYSTEM_NAMES


def parse_type(raw: str) -> tuple[str, list[str]]:
    """'money' -> ('money', []); 'select(a|b)' -> ('select', ['a', 'b']); 'date(long)' -> ('date', ['long'])."""
    raw = raw.strip()
    if raw in SIMPLE_TYPES:
        return raw, []
    if raw == "date(long)":
        return "date", ["long"]
    m = re.fullmatch(r"select\((.*)\)", raw, re.S)
    if m:
        options = [o.strip() for o in m.group(1).split("|")]
        if (
            not options
            or any(not o for o in options)
            or len(set(options)) != len(options)
            or len(options) > MAX_OPTIONS
            or any(len(o) > MAX_OPTION_LENGTH or re.search(r"[{}<>]", o) for o in options)
        ):
            raise TagError("unknown_type", f"Bad choices in '{raw}' (use select(a|b|c), each choice once)")
        return "select", options
    m = re.fullmatch(r"sum\(([a-z][a-z0-9_]{0,39})\)", raw)
    if m:
        return "sum", [m.group(1)]
    raise TagError("unknown_type", f"Unknown type '{raw[:40]}'")


def parse_tag(inner: str) -> Tag:
    """Parse what is between {{ and }}. Raises TagError."""
    inner = inner.strip()
    if not inner:
        raise TagError("bad_tag", "Empty placeholder {{ }}")
    name, sep, raw_type = inner.partition(":")
    name = name.strip()
    if not NAME_RE.match(name):
        shown = inner[:40]
        if _IDENT.match(name):
            raise TagError("bad_name", f"Bad name '{name[:40]}': use a-z, 0-9 and _ (start with a letter, max 40)")
        raise TagError("bad_tag", f"'{{{{ {shown} }}}}' is not a placeholder: write {{{{ name }}}} or {{{{ name:type }}}}")
    if not sep:
        return Tag(name)
    type_, options = parse_type(raw_type)
    return Tag(name, type_, options)


def scan_text(text: str) -> tuple[list[Tag], list[tuple[str, str]]]:
    """Check one piece of visible text (a Word paragraph, an Excel cell).
    Returns (tags in order, [(error code, message)])."""
    tags: list[Tag] = []
    errors: list[tuple[str, str]] = []
    if any(mark in text for mark in STATEMENT_MARKS):
        errors.append(("statement_not_allowed", "Template code ({% %} or {# #}) is not allowed"))
    for m in TAG.finditer(text):
        try:
            tags.append(parse_tag(m.group(1)))
        except TagError as exc:
            errors.append((exc.code, exc.message))
    leftover = TAG.sub("", text)
    if "{{" in leftover or "}}" in leftover:
        errors.append(("unclosed_tag", "A {{ or }} has no partner: close every placeholder on the same line"))
    return tags, errors
