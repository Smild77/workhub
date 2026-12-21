"""Amounts in Thai words: 1250.50 -> "หนึ่งพันสองร้อยห้าสิบบาทห้าสิบสตางค์"."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

DIGITS = ["ศูนย์", "หนึ่ง", "สอง", "สาม", "สี่", "ห้า", "หก", "เจ็ด", "แปด", "เก้า"]
PLACES = ["", "สิบ", "ร้อย", "พัน", "หมื่น", "แสน"]  # units .. hundred-thousands (one group = 6 digits)
MILLION = "ล้าน"


def _group(n: int, has_higher: bool) -> str:
    """Words for 0 <= n < 1,000,000. `has_higher`: something comes before this
    group, so a lone 1 in the units place is "เอ็ด" (1,000,001 -> หนึ่งล้านเอ็ด)."""
    digits = str(n)
    out = []
    for i, ch in enumerate(digits):
        d = int(ch)
        place = len(digits) - i - 1
        if d == 0:
            continue
        if place == 0:
            out.append("เอ็ด" if d == 1 and (len(digits) > 1 or has_higher) else DIGITS[d])
        elif place == 1:
            out.append("สิบ" if d == 1 else ("ยี่สิบ" if d == 2 else DIGITS[d] + "สิบ"))
        else:
            out.append(DIGITS[d] + PLACES[place])
    return "".join(out)


def _integer_words(n: int) -> str:
    if n == 0:
        return DIGITS[0]
    groups = []
    while n:
        n, rest = divmod(n, 1_000_000)
        groups.append(rest)
    groups.reverse()
    parts = []
    for i, g in enumerate(groups):
        last = i == len(groups) - 1
        if g:
            parts.append(_group(g, has_higher=i > 0))
        if not last:
            parts.append(MILLION)
    return "".join(parts)


def bahttext(amount) -> str:
    """Thai words for a non-negative amount, rounded to satang (half up).
    Whole baht end with "บาทถ้วน"; 0.50 is just "ห้าสิบสตางค์"."""
    value = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if value < 0:
        raise ValueError("amount must not be negative")
    baht, satang = divmod(int(value * 100), 100)
    if satang == 0:
        return _integer_words(baht) + "บาทถ้วน"
    satang_words = _integer_words(satang) + "สตางค์"
    if baht == 0:
        return satang_words
    return _integer_words(baht) + "บาท" + satang_words
