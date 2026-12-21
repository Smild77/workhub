from datetime import date, datetime

from django import template
from django.utils import timezone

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
def display_name(user):
    if not user or not getattr(user, "is_authenticated", False):
        return "-"
    full = user.get_full_name().strip()
    return full or user.get_username()
