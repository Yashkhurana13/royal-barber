from datetime import time

import pytest

from booking.models import Booking
from booking.state import ALLOWED, BookingState, IllegalTransition, transition


EDGES = {
    "held": {"confirmed", "expired"},
    "confirmed": {"completed", "cancelled"},
    "completed": set(),
    "expired": set(),
    "cancelled": {"refund_pending"},
    "refund_pending": {"refunded"},
    "refunded": set(),
}


@pytest.mark.parametrize("source,target", [(s, t) for s, targets in EDGES.items() for t in targets])
def test_every_allowed_transition_succeeds(make_booking, source, target):
    booking = make_booking(state=source)
    assert transition(booking, target) is booking
    booking.refresh_from_db()
    assert booking.state == target


@pytest.mark.parametrize("source,target", [(s, t) for s in EDGES for t in EDGES if t not in EDGES[s]])
def test_illegal_transition_raises(source, target):
    booking = Booking(state=source)
    with pytest.raises(IllegalTransition):
        transition(booking, target, save=False)
    assert booking.state == source


def test_state_contract():
    assert set(BookingState.values) == set(EDGES)
    assert ALLOWED == EDGES
    with pytest.raises(IllegalTransition):
        transition(Booking(state="held"), "unknown", save=False)


def test_transition_without_save_leaves_database_unchanged(make_booking):
    booking = make_booking(state="held")
    transition(booking, "confirmed", save=False)
    assert booking.state == "confirmed"
    booking.refresh_from_db()
    assert booking.state == "held"


def test_past_confirmed_booking_has_derived_display_status(make_booking, now):
    booking = make_booking(slot=time(8))
    assert booking.display_status == "Awaiting completion"
    booking.save()
    booking.refresh_from_db()
    assert booking.state == "confirmed"
    booking.slot = time(10)
    assert booking.display_status == "Confirmed"
    booking.state = "refund_pending"
    assert booking.display_status == "Refund pending"
