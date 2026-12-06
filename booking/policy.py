"""Customer cancellation rules shared by the service and booking list."""
from datetime import datetime, timedelta

from django.utils import timezone

from .state import BookingState


CUSTOMER_CANCELLATION_HOURS = 24


def can_customer_cancel(booking, now: datetime | None = None) -> bool:
    now = now if now is not None else timezone.now()
    return (
        booking.state == BookingState.CONFIRMED
        and now < booking.scheduled_datetime() - timedelta(hours=CUSTOMER_CANCELLATION_HOURS)
    )
