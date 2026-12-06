from datetime import time, timedelta
from decimal import Decimal

import pytest

from dashboard.templatetags.rb_format import duration, inr, phone, rb_time


@pytest.mark.parametrize("value,expected", [
    (0, "0"), (199, "199"), (9999, "9,999"), (100000, "1,00,000"),
    (Decimal("100000.50"), "1,00,000.50"), (Decimal("249.05"), "249.05"),
    (Decimal("199.00"), "199"),
])
def test_inr(value, expected):
    assert inr(value) == expected


@pytest.mark.parametrize("minutes,expected", [
    (20, "20 min"), (60, "1 hour"), (90, "1 hr 30 min"), (120, "2 hours"),
])
def test_duration(minutes, expected):
    assert duration(minutes) == expected
    assert duration(timedelta(minutes=minutes)) == expected


@pytest.mark.parametrize("value,expected", [
    (time(0), "12:00 am"), (time(11), "11:00 am"), (time(12), "12:00 pm"),
    (time(18, 30), "6:30 pm"), (time(21), "9:00 pm"),
])
def test_time(value, expected):
    assert rb_time(value) == expected


@pytest.mark.parametrize("value,expected", [
    ("+919000000003", "+91 90000 00003"), ("9000000003", "+91 90000 00003"),
    ("+91 90000 00003", "+91 90000 00003"), ("", ""), ("123", "123"),
])
def test_phone(value, expected):
    assert phone(value) == expected
