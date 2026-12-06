"""The only legal moves in a booking's lifecycle."""
from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import models

if TYPE_CHECKING:
    from booking.models import Booking


class BookingState(models.TextChoices):
    HELD = "held", "Held"
    CONFIRMED = "confirmed", "Confirmed"
    COMPLETED = "completed", "Completed"
    EXPIRED = "expired", "Expired"
    CANCELLED = "cancelled", "Cancelled"
    REFUND_PENDING = "refund_pending", "Refund pending"
    REFUNDED = "refunded", "Refunded"


ALLOWED: dict[str, set[str]] = {
    BookingState.HELD: {BookingState.CONFIRMED, BookingState.EXPIRED},
    BookingState.CONFIRMED: {BookingState.COMPLETED, BookingState.CANCELLED},
    BookingState.COMPLETED: set(),
    BookingState.EXPIRED: set(),
    BookingState.CANCELLED: {BookingState.REFUND_PENDING},
    BookingState.REFUND_PENDING: {BookingState.REFUNDED},
    BookingState.REFUNDED: set(),
}


class IllegalTransition(Exception):
    pass


def transition(booking: Booking, to: str, *, save: bool = True) -> Booking:
    if to not in ALLOWED.get(booking.state, set()):
        raise IllegalTransition(f"Cannot move booking from {booking.state} to {to}")
    booking.state = to
    if save:
        booking.save(update_fields=["state"])
    return booking
