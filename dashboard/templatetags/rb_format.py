"""Shared display formats for Royal Barber pages and confirmation copy."""
from datetime import timedelta
from decimal import Decimal

from django import template
from django.utils.numberformat import format as number_format

register = template.Library()


@register.filter
def inr(value):
    amount = Decimal(str(value)).quantize(Decimal("0.01"))
    return number_format(
        amount, decimal_sep=".", decimal_pos=2, grouping=(3, 2),
        thousand_sep=",", force_grouping=True, use_l10n=False,
    ).removesuffix(".00")


@register.filter
def duration(value):
    minutes = int(value.total_seconds() // 60) if isinstance(value, timedelta) else int(value)
    hours, minutes = divmod(minutes, 60)
    if hours and minutes:
        return f"{hours} hr {minutes} min"
    if hours:
        return f"{hours} hour{'s' if hours != 1 else ''}"
    return f"{minutes} min"


@register.filter
def rb_time(value):
    return f"{value.hour % 12 or 12}:{value.minute:02d} {'am' if value.hour < 12 else 'pm'}"


@register.filter
def phone(value):
    digits = "".join(char for char in str(value) if char.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 10:
        return f"+91 {digits[:5]} {digits[5:]}"
    return value
