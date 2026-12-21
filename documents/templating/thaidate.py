"""Dates the way Thai forms print them: 18 ธ.ค. 2569 / 18 ธันวาคม 2569.
The year follows WORKHUB_DOC_YEAR (be / ce) like document numbers do."""

from __future__ import annotations

from datetime import date, datetime

from core.services import document_year
from core.templatetags.workhub import TH_MONTHS_LONG, TH_MONTHS_SHORT


def format_date(value, long: bool = False) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        value = value.date()
    if not isinstance(value, date):
        value = date.fromisoformat(str(value))
    month = (TH_MONTHS_LONG if long else TH_MONTHS_SHORT)[value.month - 1]
    return f"{value.day} {month} {document_year(value)}"
