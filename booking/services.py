"""Slot capacity and short-lived reservations for a single salon."""
from datetime import date, datetime, time, timedelta
from sqlite3 import SQLITE_BUSY, SQLITE_LOCKED

from django.conf import settings
from django.db import OperationalError, connection, transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from .models import Booking, CartItem, Staff
from .state import BookingState


SLOT_START_HOUR = 10
SLOT_END_HOUR = 21
SLOT_MINUTES_STEP = 30
BOOKING_LEAD_MINUTES = 15
DAYS_TO_SHOW = 7
DEFAULT_DURATION = timedelta(minutes=60)


class SlotUnavailable(Exception):
    pass


def active_bookings(now: datetime | None = None) -> QuerySet[Booking]:
    now = now if now is not None else timezone.now()
    return Booking.objects.filter(
        Q(state__in=[BookingState.CONFIRMED, BookingState.COMPLETED])
        | Q(state=BookingState.HELD, hold_expires_at__gt=now)
    )


def _active_staff():
    return Staff.objects.filter(is_active=True).filter(Q(user__isnull=True) | Q(user__is_active=True))


def capacity() -> int:
    return _active_staff().count()


def cart_combined_duration(cart_items):
    return sum(((item.service.duration or DEFAULT_DURATION) * item.quantity for item in cart_items), timedelta())


def iter_slot_times():
    cursor = datetime.combine(date.min, time(SLOT_START_HOUR))
    closing = cursor.replace(hour=SLOT_END_HOUR)
    while cursor < closing:
        yield cursor.time()
        cursor += timedelta(minutes=SLOT_MINUTES_STEP)


def _overlaps(a_start, a_end, b_start, b_end):
    return a_start < b_end and b_start < a_end


def _intervals(bookings):
    return [
        (b.staff_id, datetime.combine(b.date, b.slot), datetime.combine(b.date, b.slot) + (b.service.duration or DEFAULT_DURATION))
        for b in bookings
    ]


def _available_start_times(day, duration, now, seats, intervals):
    local_now = timezone.localtime(now)
    if not (local_now.date() <= day < local_now.date() + timedelta(days=DAYS_TO_SHOW)) or duration <= timedelta() or seats <= 0:
        return []
    cutoff = (local_now + timedelta(minutes=BOOKING_LEAD_MINUTES)).replace(tzinfo=None)
    closing = datetime.combine(day, time(SLOT_END_HOUR))
    slots = []
    for start in iter_slot_times():
        cursor = datetime.combine(day, start)
        end = cursor + duration
        if cursor < cutoff or end > closing:
            continue
        remaining = seats
        while cursor < end:
            cell_end = min(cursor + timedelta(minutes=SLOT_MINUTES_STEP), end)
            used = sum(_overlaps(cursor, cell_end, bs, be) for _, bs, be in intervals)
            remaining = min(remaining, seats - used)
            cursor = cell_end
        if remaining > 0:
            slots.append({"time": start, "remaining": remaining})
    return slots


def available_start_times(day: date, duration: timedelta, now: datetime | None = None) -> list[dict]:
    now = now if now is not None else timezone.now()
    bookings = active_bookings(now).filter(date=day).select_related("service")
    return _available_start_times(day, duration, now, capacity(), _intervals(bookings))


def hold_slots(user, day: date, start: time, now: datetime | None = None) -> list[Booking]:
    now = now if now is not None else timezone.now()
    try:
        with transaction.atomic():
            # Lock staff even on an empty day so competing holds share a lock.
            # ponytail: salon-wide locks; use per-day allocation locks if throughput grows.
            staff_ids = list(_active_staff().order_by("pk").select_for_update(of=("self",)).values_list("pk", flat=True))
            items = list(CartItem.objects.filter(user=user).order_by("pk").select_for_update(of=("self",)).select_related("service"))
            if not items or any(item.quantity < 1 or (item.service.duration or DEFAULT_DURATION) <= timedelta() for item in items):
                raise SlotUnavailable("Cart has no timed services.")
            existing = active_bookings(now).filter(date=day).select_for_update(of=("self",)).select_related("service")
            intervals = _intervals(existing)
            slots = _available_start_times(day, cart_combined_duration(items), now, len(staff_ids), intervals)
            if not any(slot["time"] == start for slot in slots):
                raise SlotUnavailable("Selected time is unavailable. Please choose another slot.")

            cursor = datetime.combine(day, start)
            expires = now + timedelta(minutes=settings.BOOKING_HOLD_MINUTES)
            bookings = []
            for item in items:
                duration = item.service.duration or DEFAULT_DURATION
                for _ in range(item.quantity):
                    end = cursor + duration
                    staff_id = next((sid for sid in staff_ids if not any(
                        sid == assigned and _overlaps(cursor, end, bs, be)
                        for assigned, bs, be in intervals
                    )), None)
                    if staff_id is None:
                        raise SlotUnavailable("No staff available for the selected time.")
                    bookings.append(Booking.objects.create(
                        user=user, service=item.service, date=day, slot=cursor.time(),
                        staff_id=staff_id, price=item.service.price, state=BookingState.HELD,
                        hold_expires_at=expires,
                    ))
                    intervals.append((staff_id, cursor, end))
                    cursor = end
            CartItem.objects.filter(pk__in=[item.pk for item in items]).delete()
            return bookings
    except OperationalError as exc:
        code = getattr(exc.__cause__, "sqlite_errorcode", 0)
        if connection.vendor != "sqlite" or (code & 0xFF) not in (SQLITE_BUSY, SQLITE_LOCKED):
            raise
        # SQLite has no row locks; a competing writer can reject the hold.
        # Translate only contention, after atomic has rolled back all changes.
        raise SlotUnavailable("Selected time is busy. Please choose another slot or try again.") from exc


def expire_holds(now: datetime | None = None) -> int:
    now = now if now is not None else timezone.now()
    return Booking.objects.filter(state=BookingState.HELD, hold_expires_at__lte=now).update(state=BookingState.EXPIRED)
