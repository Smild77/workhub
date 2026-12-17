from datetime import date, datetime

from django import template
from django.utils import timezone
from django.utils.html import format_html

register = template.Library()

TH_MONTHS_SHORT = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
TH_MONTHS_LONG = [
    "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
    "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม",
]


def _local(value):
    if isinstance(value, datetime):
        return timezone.localtime(value) if timezone.is_aware(value) else value
    return value


@register.filter
def thdate(value, style="short"):
    """17 ธ.ค. 69  (style="long": 17 ธันวาคม 2569). Buddhist year, Thai months."""
    if not value:
        return ""
    value = _local(value)
    if not isinstance(value, (date, datetime)):
        return value
    be_year = value.year + 543
    if style == "long":
        return f"{value.day} {TH_MONTHS_LONG[value.month - 1]} {be_year}"
    return f"{value.day} {TH_MONTHS_SHORT[value.month - 1]} {str(be_year)[-2:]}"


@register.filter
def thdatetime(value):
    """17 ธ.ค. 69 14:05"""
    if not value:
        return ""
    value = _local(value)
    return f"{thdate(value)} {value:%H:%M}"


@register.filter
def ago(value):
    """Short Thai relative time: เมื่อสักครู่ / 5 นาทีที่แล้ว / 3 ชม.ที่แล้ว / 2 วันที่แล้ว"""
    if not value:
        return ""
    delta = timezone.now() - value
    seconds = int(delta.total_seconds())
    if seconds < 60:
        return "เมื่อสักครู่"
    if seconds < 3600:
        return f"{seconds // 60} นาทีที่แล้ว"
    if seconds < 86400:
        return f"{seconds // 3600} ชม.ที่แล้ว"
    days = seconds // 86400
    if days < 30:
        return f"{days} วันที่แล้ว"
    return thdate(value)


@register.filter
def display_name(user):
    if not user or not getattr(user, "is_authenticated", False):
        return "-"
    full = user.get_full_name().strip()
    return full or user.get_username()


@register.simple_tag
def help_tip(text, label="คำอธิบาย"):
    """A small (?) that opens a short explanation. Works with tap on phones."""
    return format_html(
        '<details class="tip"><summary aria-label="{}" title="{}">?</summary><div class="tip-body">{}</div></details>',
        label,
        label,
        text,
    )


@register.simple_tag(takes_context=True)
def url_replace(context, **kwargs):
    """Keep current query string but change some keys (for filters/pagination)."""
    query = context["request"].GET.copy()
    for key, value in kwargs.items():
        if value in (None, ""):
            query.pop(key, None)
        else:
            query[key] = value
    if "page" not in kwargs:
        query.pop("page", None)
    encoded = query.urlencode()
    return f"?{encoded}" if encoded else "?"
