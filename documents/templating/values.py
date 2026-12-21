"""Values of a form: checking what the user typed, calculating sums, and the
text / numbers / pictures that go into a Word or Excel file.

Stored values (Document.data) are JSON-safe and canonical:
  text/longtext/select  string        number/money  "1250.5" / "1250.50" (string, Decimal inside)
  date                  "YYYY-MM-DD"  check         true / false
Money is Decimal everywhere, never float.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .bahttext import bahttext
from .syntax import MAX_STEPS
from .thaidate import format_date

CENT = Decimal("0.01")
MICRO = Decimal("0.000001")
MAX_ABS = Decimal(10) ** 12
LIMITS = {"text": 200, "longtext": 2000}
CHECKED, UNCHECKED = "\u2611", "\u2610"  # ☑ ☐
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def to_decimal(value) -> Decimal:
    """Decimal from user input ("1,250.5", 12, 3.5). Raises InvalidOperation."""
    if isinstance(value, bool) or value is None:
        raise InvalidOperation
    d = value if isinstance(value, Decimal) else Decimal(str(value).strip().replace(",", ""))
    if not d.is_finite() or abs(d) >= MAX_ABS:
        raise InvalidOperation
    return d


def money(d: Decimal) -> Decimal:
    return d.quantize(CENT, rounding=ROUND_HALF_UP)


def canonical_number(d: Decimal) -> str:
    d = d.quantize(MICRO, rounding=ROUND_HALF_UP)
    if d == 0:
        return "0"
    return format(d.normalize(), "f")


def sanitize(text: str, multiline: bool) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if multiline:
        text = _CONTROL.sub("", text)
    else:
        text = re.sub(r"[\n\t]+", " ", _CONTROL.sub("", text))
    return text.strip()


def clean_value(spec: dict, raw):
    """One field. Returns (stored value, error code or None). Blank = "" (False for a check)."""
    kind = spec["type"]
    if kind == "check":
        if raw is None:
            return False, None
        if raw in (True, False):
            return bool(raw), None
        if isinstance(raw, str) and raw.strip().lower() in ("true", "false", "1", "0", "on", "off", ""):
            return raw.strip().lower() in ("true", "1", "on"), None
        return False, "invalid_value"
    if raw is None:
        raw = ""
    if kind in ("text", "longtext", "select"):
        if isinstance(raw, (int, Decimal)) and not isinstance(raw, bool):
            raw = str(raw)
        if not isinstance(raw, str):
            return "", "invalid_value"
        text = sanitize(raw, multiline=kind == "longtext")
        if kind == "select":
            if text and text not in spec["options"]:
                return "", "invalid_choice"
            return text, None
        if len(text) > LIMITS[kind]:
            return text, "too_long"
        return text, None
    if kind in ("number", "money"):
        if isinstance(raw, str) and not raw.strip():
            return "", None
        try:
            d = to_decimal(raw)
        except (InvalidOperation, ValueError):
            return "", "invalid_number"
        if kind == "money":
            if d < 0:
                return "", "invalid_number"
            return str(money(d)), None
        return canonical_number(d), None
    if kind == "date":
        if isinstance(raw, date):
            return raw.isoformat(), None
        if isinstance(raw, str) and not raw.strip():
            return "", None
        try:
            return date.fromisoformat(str(raw).strip()).isoformat(), None
        except ValueError:
            return "", "invalid_date"
    return "", None  # sum: calculated, never stored


def is_blank(spec: dict, value) -> bool:
    return value is False if spec["type"] == "check" else value in ("", None)


MESSAGES = {
    "required": "This field is required",
    "too_long": "This text is too long",
    "invalid_number": "Enter a number",
    "invalid_choice": "Choose one of the options",
    "invalid_date": "Enter a valid date",
    "invalid_value": "This value is not accepted",
    "too_large": "This number is too large",
    "negative_total": "The total must not be negative",
}


def clean_data(fields: list[dict], data: dict | None, *, enforce_required: bool = True):
    """Check and normalise every input field. Returns (clean dict, [(field name, code, message)])."""
    data = data if isinstance(data, dict) else {}
    clean: dict = {}
    errors: list[tuple[str, str, str]] = []
    for spec in fields:
        if spec["type"] == "sum":
            continue
        value, code = clean_value(spec, data.get(spec["name"]))
        if code is None and enforce_required and spec.get("required") and is_blank(spec, value):
            code = "required"
        if code:
            errors.append((spec["name"], code, MESSAGES[code]))
        clean[spec["name"]] = value
    return clean, errors


def compute_sums(fields: list[dict], clean: dict) -> dict[str, Decimal]:
    """sum(base) = base + base_1 + ... + base_N over number/money fields (blank counts as 0)."""
    sums = {}
    for spec in fields:
        if spec["type"] != "sum":
            continue
        base = spec["options"][0]
        total = Decimal(0)
        for other in fields:
            if other["type"] in ("number", "money") and (
                other["name"] == base or re.fullmatch(re.escape(base) + r"_\d+", other["name"])
            ):
                v = clean.get(other["name"])
                if v not in ("", None):
                    total += Decimal(v)
        sums[spec["name"]] = money(total)
    return sums


def check_totals(fields: list[dict], clean: dict) -> list[tuple[str, str, str]]:
    """Problems with the calculated sum fields: [(sum field name, code, message)].
    A total is written in words (baht text) and stored, so it must make sense."""
    problems = []
    for name, total in compute_sums(fields, clean).items():
        if total < 0:
            problems.append((name, "negative_total", MESSAGES["negative_total"]))
        elif total >= MAX_ABS:  # the amount column holds 12 integer digits (Decimal(14, 2))
            problems.append((name, "too_large", MESSAGES["too_large"]))
    return problems


def amount_of(fields: list[dict], amount_field: str, clean: dict) -> Decimal | None:
    """The document's total: the template's `amount_field` (a money or sum field)."""
    if not amount_field:
        return None
    spec = next((f for f in fields if f["name"] == amount_field), None)
    if spec is None:
        return None
    if spec["type"] == "sum":
        return compute_sums(fields, clean).get(amount_field)
    if spec["type"] == "money":
        v = clean.get(amount_field)
        return money(Decimal(v)) if v not in ("", None) else None
    return None


def default_amount_field(fields: list[dict]) -> str:
    """Pick the document total when there is exactly one obvious candidate."""
    for kind in ("sum", "money"):
        names = [f["name"] for f in fields if f["type"] == kind]
        if len(names) == 1:
            return names[0]
    return ""


def sample_value(spec: dict, today: date):
    """Example value for the manager's test file."""
    return {
        "text": "ข้อความตัวอย่าง",
        "longtext": "บรรทัดที่ 1\nบรรทัดที่ 2",
        "number": "12",
        "money": "1250.50",
        "date": today.isoformat(),
        "select": (spec["options"] or [""])[0],
        "check": True,
    }.get(spec["type"], "")


# --- What goes into the file ---------------------------------------------------------------------


@dataclass
class Resolved:
    """Everything a renderer needs, by placeholder name."""

    display: dict[str, str] = field(default_factory=dict)  # text for every name (system + derived included)
    numbers: dict[str, Decimal | None] = field(default_factory=dict)  # number / money / sum fields
    formats: dict[str, str] = field(default_factory=dict)  # Excel number format of those
    multiline: set[str] = field(default_factory=set)  # longtext names
    signs: dict[str, bytes | None] = field(default_factory=dict)  # every *_sign name -> PNG bytes or None


def resolve(fields: list[dict], clean: dict, system: dict) -> Resolved:
    """`system`: doc_number, doc_date (date), title, requester, department, today (date),
    requester_sign (PNG bytes | None), steps {n: {"name", "date", "sign"}}."""
    out = Resolved()
    sums = compute_sums(fields, clean)
    for spec in fields:
        name, kind = spec["name"], spec["type"]
        value = sums.get(name) if kind == "sum" else clean.get(name, "")
        if kind in ("number", "money", "sum"):
            number = Decimal(value) if value not in ("", None) else None
            out.numbers[name] = number
            if kind == "number":
                out.display[name] = "" if number is None else f"{number:,f}"
            else:
                out.display[name] = "" if number is None else f"{money(number):,.2f}"
                out.formats[name] = "#,##0.00"
                out.display[f"{name}_text"] = "" if number is None else bahttext(number)
        elif kind == "date":
            out.display[name] = format_date(value, long=spec["options"] == ["long"]) if value else ""
        elif kind == "check":
            out.display[name] = CHECKED if value else UNCHECKED
        else:
            out.display[name] = value or ""
            if kind == "longtext":
                out.multiline.add(name)

    doc_date = system.get("doc_date")
    out.display.update(
        doc_number=system.get("doc_number", ""),
        doc_date=format_date(doc_date),
        doc_date_long=format_date(doc_date, long=True),
        today=format_date(system.get("today")),
        title=system.get("title", ""),
        requester=system.get("requester", ""),
        department=system.get("department", ""),
    )
    out.signs["requester_sign"] = system.get("requester_sign")
    steps = system.get("steps", {})
    for n in range(1, MAX_STEPS + 1):
        step = steps.get(n) or {}
        out.display[f"step{n}_name"] = step.get("name", "")
        out.display[f"step{n}_date"] = format_date(step.get("date"))
        out.signs[f"step{n}_sign"] = step.get("sign")
    return out
