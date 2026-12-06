from datetime import timedelta

import pytest

from booking.policy import can_customer_cancel
from booking.state import BookingState


def test_customer_can_cancel_more_than_24h_before(make_booking, now):
    booking = make_booking(date=(now + timedelta(days=2)).date())

    assert can_customer_cancel(booking, now=now) is True
    assert can_customer_cancel(booking) is True


@pytest.mark.parametrize(
    "offset,allowed",
    [(-timedelta(microseconds=1), True), (timedelta(), False), (timedelta(seconds=1), False)],
)
def test_cancellation_cutoff_is_strict(make_booking, offset, allowed):
    booking = make_booking()
    cutoff = booking.scheduled_datetime() - timedelta(hours=24)

    assert can_customer_cancel(booking, now=cutoff + offset) is allowed


@pytest.mark.parametrize("state", [s for s in BookingState.values if s != "confirmed"])
def test_customer_cannot_cancel_nonconfirmed_booking(make_booking, now, state):
    booking = make_booking(state=state, date=(now + timedelta(days=2)).date())

    assert can_customer_cancel(booking, now=now) is False
