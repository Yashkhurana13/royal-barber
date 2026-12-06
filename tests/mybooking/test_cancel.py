import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse

from booking.models import Booking
from payment.models import Payment


@pytest.fixture
def booking(customer, make_service, now):
    scheduled = now + timedelta(days=2)
    return Booking.objects.create(
        user=customer, service=make_service(), date=scheduled.date(),
        slot=scheduled.time(), state="confirmed", price=Decimal("199.00"),
    )


@pytest.fixture
def paid_payment(booking):
    payment = Payment.objects.create(
        user=booking.user, order_id="order_customer_cancel", payment_id="pay_customer_cancel",
        status="paid", amount="199.00",
    )
    payment.bookings.add(booking)
    return payment


@pytest.mark.parametrize("hours_before", [24, 23, 1, -1])
@pytest.mark.parametrize("paid", [False, True])
def test_customer_cannot_cancel_within_24h_via_direct_post(
    client, customer, booking, now, fake_gateway, hours_before, paid, request,
):
    if paid:
        request.getfixturevalue("paid_payment")
    scheduled = now + timedelta(hours=hours_before)
    booking.date, booking.slot = scheduled.date(), scheduled.time()
    booking.save()
    client.force_login(customer)

    response = client.post(reverse("cancel_booking", args=[booking.pk]))

    assert response.status_code == 302
    assert response.url == reverse("my_bookings")
    assert [str(m) for m in get_messages(response.wsgi_request)] == [
        "This booking can no longer be cancelled online.",
    ]
    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert fake_gateway.calls == []


def test_customer_cannot_cancel_other_users_booking(client, other_customer, booking, paid_payment, fake_gateway):
    client.force_login(other_customer)

    assert client.post(reverse("cancel_booking", args=[booking.pk])).status_code == 404

    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert fake_gateway.calls == []


def test_customer_cancel_requires_post(client, customer, booking, fake_gateway):
    client.force_login(customer)

    assert client.get(reverse("cancel_booking", args=[booking.pk])).status_code == 405

    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert fake_gateway.calls == []


def test_customer_cancel_is_csrf_protected(customer, booking, fake_gateway):
    client = Client(enforce_csrf_checks=True)
    client.force_login(customer)

    assert client.post(reverse("cancel_booking", args=[booking.pk])).status_code == 403

    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert fake_gateway.calls == []


def test_customer_can_cancel_eligible_booking(client, customer, booking, paid_payment, fake_gateway):
    client.force_login(customer)

    response = client.post(reverse("cancel_booking", args=[booking.pk]), follow=True)

    assert response.status_code == 200
    assert "Refund of ₹199.00 initiated." in response.content.decode()
    booking.refresh_from_db()
    assert booking.state == "refunded"
    assert booking.refund_amount == Decimal("199.00")
    assert fake_gateway.calls == [("refund", "pay_customer_cancel", 19900)]


def test_refund_failure_shows_generic_message_and_leaves_booking_confirmed(
    client, customer, booking, paid_payment, fake_gateway, caplog,
):
    fake_gateway.fail_refund = True
    client.force_login(customer)

    response = client.post(reverse("cancel_booking", args=[booking.pk]), follow=True)

    assert response.status_code == 200
    assert b"Refund could not be started. Please try again or contact us." in response.content
    assert b"Could not refund payment." not in response.content
    assert "Could not refund payment." in caplog.text
    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert booking.refund_id is None
    assert booking.refund_amount is None
    assert fake_gateway.calls == [("refund", "pay_customer_cancel", 19900)]


@pytest.mark.parametrize("state", ["held", "completed", "expired", "cancelled", "refund_pending", "refunded"])
def test_customer_cannot_cancel_nonconfirmed_booking(client, customer, booking, fake_gateway, state):
    booking.state = state
    booking.save()
    client.force_login(customer)

    response = client.post(reverse("cancel_booking", args=[booking.pk]))

    assert [str(m) for m in get_messages(response.wsgi_request)] == [
        "This booking can no longer be cancelled online.",
    ]
    booking.refresh_from_db()
    assert booking.state == state
    assert fake_gateway.calls == []


def test_anonymous_customer_cannot_cancel(client, booking, paid_payment, fake_gateway):
    response = client.post(reverse("cancel_booking", args=[booking.pk]))

    assert response.status_code == 302
    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert fake_gateway.calls == []


@pytest.mark.parametrize(
    "state,hours_before,can_cancel",
    [("confirmed", 25, True), ("confirmed", 24, False), ("confirmed", 23, False),
     ("held", 48, False), ("completed", 48, False), ("refunded", 48, False)],
)
def test_my_bookings_cancel_button_follows_policy(
    client, customer, booking, now, state, hours_before, can_cancel,
):
    scheduled = now + timedelta(hours=hours_before)
    booking.date, booking.slot = scheduled.date(), scheduled.time()
    booking.state = state
    booking.save()
    client.force_login(customer)

    response = client.get(reverse("my_bookings"))

    assert response.status_code == 200
    cancel_action = f'action="{reverse("cancel_booking", args=[booking.pk])}"'
    assert (cancel_action in response.content.decode()) is can_cancel


def test_my_bookings_shows_only_own_bookings(client, other_customer, booking):
    client.force_login(other_customer)

    response = client.get(reverse("my_bookings"))

    assert response.status_code == 200
    assert response.context["active_bookings"] == []
    assert response.context["past_bookings"] == []


def test_customer_cancel_form_submits_with_csrf(customer, booking, paid_payment, fake_gateway):
    client = Client(enforce_csrf_checks=True)
    client.force_login(customer)
    page = client.get(reverse("my_bookings"))
    action = reverse("cancel_booking", args=[booking.pk])
    form = re.search(rf'<form\b[^>]*action="{re.escape(action)}"[^>]*>.*?</form>', page.content.decode(), re.S)
    assert form is not None
    assert 'method="post"' in form.group()
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', form.group())
    assert token is not None

    response = client.post(action, {"csrfmiddlewaretoken": token.group(1)})

    assert response.status_code == 302
    booking.refresh_from_db()
    assert booking.state == "refunded"
    assert fake_gateway.calls == [("refund", "pay_customer_cancel", 19900)]
