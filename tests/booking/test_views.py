from datetime import time

import pytest
from django.test import Client
from django.urls import reverse

from booking.models import Booking
from payment.models import Payment


def test_confirm_booking_requires_post_and_login(client, customer):
    url = reverse("confirm_booking")
    assert client.post(url, HTTP_X_REQUESTED_WITH="XMLHttpRequest").status_code == 401
    client.force_login(customer)
    assert client.get(url).status_code == 405


def test_confirm_booking_is_csrf_protected(customer):
    client = Client(enforce_csrf_checks=True)
    client.force_login(customer)
    assert client.post(reverse("confirm_booking")).status_code == 403


def test_confirm_booking_returns_hold_ids_and_expiry(client, customer, now, cart, make_staff):
    make_staff()
    client.force_login(customer)
    response = client.post(reverse("confirm_booking"), {"date": now.date().isoformat(), "slot": "11:00"})
    assert response.status_code == 200
    result = response.json()
    assert result["success"] is True
    booking = Booking.objects.get(pk=result["booking_ids"][0])
    assert booking.state == "held"
    assert result["hold_expires_at"] == booking.hold_expires_at.isoformat()


@pytest.mark.parametrize("data", [{}, {"date": "bad", "slot": "10:00"}, {"date": "2026-12-07", "slot": "25:00"}])
def test_confirm_booking_rejects_bad_input(client, customer, data):
    client.force_login(customer)
    response = client.post(reverse("confirm_booking"), data)
    assert response.status_code == 400
    assert response.json()["success"] is False
    assert not Booking.objects.exists()


def test_confirm_booking_returns_conflict_when_full(client, customer, now, cart):
    client.force_login(customer)
    response = client.post(reverse("confirm_booking"), {"date": now.date().isoformat(), "slot": "11:00"})
    assert response.status_code == 409
    assert response.json()["success"] is False


@pytest.mark.parametrize("status", ["created", "paid", "failed", "refund_pending", "refunded"])
def test_payment_save_does_not_touch_bookings(make_booking, customer, status):
    booking = make_booking(state="held")
    payment = Payment.objects.create(order_id="order_test", amount="199.00", user=customer)
    payment.bookings.add(booking)
    payment.status = status
    payment.save()
    booking.refresh_from_db()
    assert booking.state == "held"


def test_cart_and_slots_api_use_same_availability(client, customer, now, cart, make_staff, make_booking):
    make_staff()
    make_booking()
    client.force_login(customer)
    params = {"date": now.date().isoformat()}
    page = client.get(reverse("view_cart"), params)
    api = client.get(reverse("slots_api"), params)
    assert page.status_code == api.status_code == 200
    page_times = [s["time"].strftime("%H:%M") for s in page.context["slot_status"]]
    assert page_times == [s["time"] for s in api.json()["slots"]]
    assert "10:00" not in page_times
    assert "10:30" in page_times


def test_slots_api_rejects_bad_date(client, customer):
    client.force_login(customer)
    response = client.get(reverse("slots_api"), {"date": "bad"})
    assert response.status_code == 400


def test_customer_and_manager_show_derived_status_without_mutation(client, customer, manager_user, make_booking):
    booking = make_booking(slot=time(8))
    client.force_login(customer)
    assert b"Awaiting completion" in client.get(reverse("my_bookings")).content
    client.force_login(manager_user)
    assert b"Awaiting completion" in client.get(reverse("dashboard")).content
    booking.refresh_from_db()
    assert booking.state == "confirmed"


def test_manager_renders_booking_with_staff_without_user(client, manager_user, make_staff, make_booking):
    staff = make_staff()[0]
    make_booking(staff=staff)
    client.force_login(manager_user)
    response = client.get(reverse("dashboard"))
    assert response.status_code == 200
    assert staff.name in response.content.decode()
