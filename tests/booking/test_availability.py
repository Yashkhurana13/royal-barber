from datetime import time, timedelta

import pytest

from booking.models import CartItem
from booking.services import active_bookings, available_start_times, capacity, hold_slots


DURATION = timedelta(minutes=30)


def times(now, duration=DURATION):
    return {slot["time"] for slot in available_start_times(now.date(), duration, now)}


def test_slot_full_when_all_staff_busy(now, make_staff, make_booking):
    staff = make_staff()[0]
    make_booking(staff=staff)
    assert time(10) not in times(now)
    assert time(10, 30) in times(now)


def test_expired_hold_frees_slot(now, make_staff, make_booking):
    make_staff()
    make_booking(state="held", hold_expires_at=now - timedelta(seconds=1))
    assert time(10) in times(now)


def test_unexpired_hold_blocks_slot(now, make_staff, make_booking):
    make_staff()
    make_booking(state="held", hold_expires_at=now + timedelta(minutes=10))
    assert time(10) not in times(now)


@pytest.mark.parametrize("state", ["cancelled", "refund_pending", "refunded", "expired"])
def test_cancelled_and_refunded_do_not_block(now, make_staff, make_booking, state):
    make_staff()
    make_booking(state=state)
    assert time(10) in times(now)


def test_active_bookings_counts_completed_and_only_live_holds(now, make_booking):
    confirmed = make_booking()
    completed = make_booking(state="completed")
    live = make_booking(state="held", hold_expires_at=now + timedelta(seconds=1))
    make_booking(state="held", hold_expires_at=now)
    make_booking(state="held", hold_expires_at=None)
    make_booking(state="refunded")
    assert set(active_bookings(now).values_list("id", flat=True)) == {confirmed.id, completed.id, live.id}
    assert set(active_bookings().values_list("id", flat=True)) == {confirmed.id, completed.id, live.id}


def test_staff_without_user_counts_toward_capacity(now, make_staff, cart, customer):
    staff = make_staff()[0]
    assert capacity() == 1
    assert str(staff) == staff.name
    assert time(11) in times(now)
    assert hold_slots(customer, now.date(), time(11), now)[0].staff == staff


def test_inactive_staff_not_counted_nor_assigned(now, make_staff, cart, customer):
    inactive = make_staff()[0]
    inactive.is_active = False
    inactive.save()
    inactive_user_staff = make_staff(with_user=True)[0]
    inactive_user_staff.user.is_active = False
    inactive_user_staff.user.save()
    active = make_staff(with_user=True)[0]
    assert capacity() == 1
    assert hold_slots(customer, now.date(), time(11), now)[0].staff == active


def test_no_active_staff_means_no_slots(now, make_staff):
    staff = make_staff()[0]
    staff.is_active = False
    staff.save()
    assert capacity() == 0
    assert available_start_times(now.date(), DURATION, now) == []


def test_session_must_end_by_closing(now, make_staff):
    make_staff()
    starts = times(now, timedelta(minutes=120))
    assert time(19) in starts
    assert all(start <= time(19) for start in starts)


def test_today_respects_15_min_lead(now, make_staff):
    make_staff()
    at_0950 = now.replace(hour=9, minute=50)
    assert time(10) not in times(at_0950)
    assert time(10, 30) in times(at_0950)
    assert time(10) in times(now.replace(hour=9, minute=45))


@pytest.mark.parametrize("offset", [-1, 7])
def test_only_seven_bookable_days(now, make_staff, offset):
    make_staff()
    assert available_start_times(now.date() + timedelta(days=offset), DURATION, now) == []


@pytest.mark.parametrize("duration", [timedelta(), timedelta(minutes=-1)])
def test_nonpositive_duration_offers_no_slots(now, make_staff, duration):
    make_staff()
    assert available_start_times(now.date(), duration, now) == []


def test_remaining_counts_worst_cell_and_unassigned_bookings(now, make_staff, make_booking):
    make_staff(n=2)
    make_booking(slot=time(10, 30), staff=None)
    slots = {slot["time"]: slot["remaining"] for slot in available_start_times(now.date(), timedelta(hours=1), now)}
    assert slots[time(10)] == 1
    assert slots[time(11)] == 2


def test_sequential_services_may_use_different_free_staff(now, make_staff, make_booking, customer, make_service):
    first, second = make_staff(n=2)
    make_booking(staff=first, slot=time(10, 30))
    make_booking(staff=second, slot=time(10))
    CartItem.objects.create(user=customer, service=make_service(minutes=30), quantity=2)
    bookings = hold_slots(customer, now.date(), time(10), now)
    assert [b.staff_id for b in bookings] == [first.id, second.id]
