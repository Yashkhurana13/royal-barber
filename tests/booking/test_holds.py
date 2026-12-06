from datetime import time, timedelta
from io import StringIO

import pytest
from django.core.management import call_command

from booking.models import Booking, CartItem
from booking.services import SlotUnavailable, expire_holds, hold_slots


def test_hold_creates_back_to_back_held_bookings(now, customer, make_staff, make_service):
    staff = make_staff()[0]
    haircut = make_service(minutes=25)
    beard = make_service(name="Beard", minutes=20)
    CartItem.objects.create(user=customer, service=haircut)
    CartItem.objects.create(user=customer, service=beard)
    bookings = hold_slots(customer, now.date(), time(11), now)
    assert [b.slot for b in bookings] == [time(11), time(11, 25)]
    assert [b.service for b in bookings] == [haircut, beard]
    assert all(b.state == "held" and b.staff == staff and b.price == b.service.price for b in bookings)


def test_hold_sets_expiry_10_minutes(now, customer, make_staff, cart):
    make_staff()
    booking = hold_slots(customer, now.date(), time(11), now)[0]
    booking.refresh_from_db()
    assert booking.hold_expires_at == now + timedelta(minutes=10)


def test_hold_uses_configured_expiry(now, customer, make_staff, cart, settings):
    make_staff()
    settings.BOOKING_HOLD_MINUTES = 3
    assert hold_slots(customer, now.date(), time(11))[0].hold_expires_at == now + timedelta(minutes=3)


def test_second_user_cannot_hold_last_seat(now, customer, other_customer, make_staff, cart):
    make_staff()
    CartItem.objects.create(user=other_customer, service=cart.service)
    hold_slots(customer, now.date(), time(11), now)
    with pytest.raises(SlotUnavailable):
        hold_slots(other_customer, now.date(), time(11), now)
    assert Booking.objects.count() == 1
    assert CartItem.objects.filter(user=other_customer).exists()


def test_hold_clears_cart(now, customer, other_customer, make_staff, cart):
    make_staff()
    CartItem.objects.create(user=other_customer, service=cart.service)
    hold_slots(customer, now.date(), time(11), now)
    assert not CartItem.objects.filter(user=customer).exists()
    assert CartItem.objects.filter(user=other_customer).exists()


def test_expire_holds_moves_only_past_due(now, make_booking):
    due = make_booking(state="held", hold_expires_at=now - timedelta(seconds=1))
    boundary = make_booking(state="held", hold_expires_at=now)
    future = make_booking(state="held", hold_expires_at=now + timedelta(seconds=1))
    confirmed = make_booking(state="confirmed", hold_expires_at=now - timedelta(seconds=1))
    assert expire_holds(now) == 2
    for booking, state in [(due, "expired"), (boundary, "expired"), (future, "held"), (confirmed, "confirmed")]:
        booking.refresh_from_db()
        assert booking.state == state
    assert expire_holds(now) == 0


def test_release_expired_holds_command(now, make_booking):
    booking = make_booking(state="held", hold_expires_at=now)
    output = StringIO()
    call_command("release_expired_holds", stdout=output)
    booking.refresh_from_db()
    assert booking.state == "expired"
    assert "1" in output.getvalue()


@pytest.mark.parametrize("offset,start", [(0, time(9, 30)), (0, time(11, 15)), (0, time(20, 30)), (-1, time(11)), (7, time(11))])
def test_hold_rejects_invalid_start_without_changing_cart(now, customer, make_staff, cart, offset, start):
    make_staff()
    cart.service.duration = timedelta(hours=1)
    cart.service.save()
    with pytest.raises(SlotUnavailable):
        hold_slots(customer, now.date() + timedelta(days=offset), start, now)
    assert Booking.objects.count() == 0
    assert CartItem.objects.filter(pk=cart.pk).exists()


def test_hold_rechecks_lead_time(now, customer, make_staff, cart):
    make_staff()
    with pytest.raises(SlotUnavailable):
        hold_slots(customer, now.date(), time(10), now.replace(hour=9, minute=50))
    assert CartItem.objects.filter(pk=cart.pk).exists()


def test_empty_cart_cannot_create_hold(now, customer, make_staff):
    make_staff()
    with pytest.raises(SlotUnavailable):
        hold_slots(customer, now.date(), time(11), now)


def test_unassigned_booking_uses_last_seat(now, customer, make_staff, cart, make_booking):
    make_staff()
    make_booking(slot=time(11), staff=None)
    with pytest.raises(SlotUnavailable):
        hold_slots(customer, now.date(), time(11), now)


def test_failed_staff_assignment_rolls_back_entire_hold(now, customer, make_staff, make_service, make_booking):
    first, second = make_staff(n=2)
    make_booking(staff=first, slot=time(11, 30))
    make_booking(staff=second, slot=time(12))
    CartItem.objects.create(user=customer, service=make_service(minutes=30))
    CartItem.objects.create(user=customer, service=make_service(minutes=60))
    with pytest.raises(SlotUnavailable):
        hold_slots(customer, now.date(), time(11), now)
    assert not Booking.objects.filter(state="held").exists()
    assert CartItem.objects.filter(user=customer).count() == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_sqlite_holds_return_slot_unavailable(
    tmp_path, monkeypatch, now, customer, other_customer, make_staff, make_service,
):
    import sqlite3
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connection, connections
    from booking import services

    make_staff()
    service = make_service(minutes=30)
    for user in [customer, other_customer]:
        CartItem.objects.create(user=user, service=service)

    # File-backed SQLite reproduces the deployed database's writer contention.
    # Keep the main pytest connection untouched; only worker threads open this copy.
    database_path = tmp_path / "competing-holds.sqlite3"
    with sqlite3.connect(database_path) as copy:
        connection.connection.backup(copy)
    barrier = Barrier(2)
    available = services._available_start_times

    def synchronize_checks(*args, **kwargs):
        result = available(*args, **kwargs)
        barrier.wait(timeout=10)
        return result

    def reserve(user):
        try:
            hold_slots(user, now.date(), time(11), now)
            return "created", user.pk
        except SlotUnavailable:
            return "unavailable", user.pk
        finally:
            connections.close_all()

    with monkeypatch.context() as patch:
        patch.setitem(connection.settings_dict, "NAME", str(database_path))
        patch.setattr(services, "_available_start_times", synchronize_checks)
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(reserve, [customer, other_customer]))

    assert sorted(result for result, _ in outcomes) == ["created", "unavailable"]
    loser = next(user_id for result, user_id in outcomes if result == "unavailable")
    with sqlite3.connect(database_path) as copy:
        assert copy.execute("SELECT COUNT(*) FROM booking_booking WHERE state = 'held'").fetchone()[0] == 1
        assert copy.execute("SELECT user_id FROM booking_cartitem").fetchall() == [(loser,)]


def test_hold_does_not_hide_unrelated_database_errors(now, customer, make_staff, cart, monkeypatch):
    from django.db import OperationalError, connection

    make_staff()

    def broken_insert(**kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM nonexistent_booking_table")

    monkeypatch.setattr(Booking.objects, "create", broken_insert)
    with pytest.raises(OperationalError, match="no such table"):
        hold_slots(customer, now.date(), time(11), now)
    assert not Booking.objects.exists()
    assert CartItem.objects.filter(pk=cart.pk).exists()
