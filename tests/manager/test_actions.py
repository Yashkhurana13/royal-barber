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
    scheduled = now + timedelta(hours=1)
    return Booking.objects.create(
        user=customer, service=make_service(), date=scheduled.date(),
        slot=scheduled.time(), state="confirmed", price=Decimal("199.00"),
    )


@pytest.fixture
def paid_payment(booking):
    payment = Payment.objects.create(
        user=booking.user, order_id="order_manager_cancel", payment_id="pay_manager_cancel",
        status="paid", amount="199.00",
    )
    payment.bookings.add(booking)
    return payment


def test_manager_dashboard_actions_are_csrf_post_forms(client, manager_user, booking):
    client.force_login(manager_user)

    response = client.get(reverse("dashboard"))

    assert response.status_code == 200
    html = response.content.decode()
    for action in [
        "/add-service/", "/add-staff/",
        f"/dashboard/booking/{booking.pk}/complete/", f"/dashboard/booking/{booking.pk}/cancel/",
    ]:
        form = re.search(rf'<form\b[^>]*action="{re.escape(action)}"[^>]*>.*?</form>', html, re.S)
        assert form is not None, action
        assert 'method="post"' in form.group().lower()
        assert 'name="csrfmiddlewaretoken"' in form.group()
        assert not re.search(rf'<a\b[^>]*href="{re.escape(action)}"', html)
    assert "/dashboard/update/" not in html


def test_manager_can_cancel_within_24h(client, manager_user, booking, paid_payment, fake_gateway):
    client.force_login(manager_user)

    response = client.post(f"/dashboard/booking/{booking.pk}/cancel/", follow=True)

    assert response.status_code == 200
    booking.refresh_from_db()
    assert booking.state == "refunded"
    assert booking.refund_amount == Decimal("199.00")
    assert fake_gateway.calls == [("refund", "pay_manager_cancel", 19900)]


def test_manager_can_complete_confirmed_booking(client, manager_user, booking, paid_payment, fake_gateway):
    client.force_login(manager_user)

    response = client.post(f"/dashboard/booking/{booking.pk}/complete/", follow=True)

    assert response.status_code == 200
    assert b"Booking marked as completed." in response.content
    booking.refresh_from_db()
    assert booking.state == "completed"
    assert fake_gateway.calls == []


def test_manager_cannot_complete_until_unknown_refund_is_finished(
    client, manager_user, booking, paid_payment, fake_gateway,
):
    client.force_login(manager_user)
    fake_gateway.fail_refund = True
    client.post(f"/dashboard/booking/{booking.pk}/cancel/")

    response = client.post(f"/dashboard/booking/{booking.pk}/complete/", follow=True)

    assert response.status_code == 200
    assert b"A refund for this booking is in progress. Retry the cancellation to finish it." in response.content
    booking.refresh_from_db()
    assert booking.state == "confirmed"
    fake_gateway.fail_refund = False
    client.post(f"/dashboard/booking/{booking.pk}/cancel/")
    booking.refresh_from_db()
    assert booking.state == "refunded"


def test_manager_refund_failure_is_atomic_and_shows_generic_message(
    client, manager_user, booking, paid_payment, fake_gateway, caplog,
):
    fake_gateway.fail_refund = True
    client.force_login(manager_user)

    response = client.post(f"/dashboard/booking/{booking.pk}/cancel/", follow=True)

    assert response.status_code == 200
    assert b"Refund could not be started. Please try again or contact us." in response.content
    assert b"Could not refund payment." not in response.content
    assert "Could not refund payment." in caplog.text
    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert booking.refund_id is None
    assert booking.refund_amount is None


@pytest.mark.parametrize("state", ["held", "completed", "expired", "cancelled", "refund_pending", "refunded"])
@pytest.mark.parametrize("action", ["cancel", "complete"])
def test_manager_cannot_change_nonconfirmed_booking(
    client, manager_user, booking, fake_gateway, state, action,
):
    booking.state = state
    booking.save()
    client.force_login(manager_user)

    response = client.post(f"/dashboard/booking/{booking.pk}/{action}/")

    assert response.status_code == 302
    expected = (
        "This booking can no longer be cancelled online." if action == "cancel"
        else "This booking is already finalized and cannot be changed."
    )
    assert [str(m) for m in get_messages(response.wsgi_request)] == [expected]
    booking.refresh_from_db()
    assert booking.state == state
    assert fake_gateway.calls == []


@pytest.mark.parametrize("action", ["complete", "cancel"])
def test_manager_state_change_missing_booking_is_404(client, manager_user, fake_gateway, action):
    client.force_login(manager_user)

    assert client.post(f"/dashboard/booking/99999/{action}/").status_code == 404
    assert fake_gateway.calls == []


@pytest.mark.parametrize("action", ["complete", "cancel"])
def test_legacy_status_change_url_is_removed(client, manager_user, booking, fake_gateway, action):
    client.force_login(manager_user)
    status = "completed" if action == "complete" else "cancelled"

    assert client.get(f"/dashboard/update/{booking.pk}/{status}/").status_code == 404
    assert client.post(f"/dashboard/update/{booking.pk}/{status}/").status_code == 404
    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert fake_gateway.calls == []


@pytest.mark.parametrize("action", ["complete", "cancel"])
def test_manager_state_changes_require_csrf(manager_user, booking, paid_payment, fake_gateway, action):
    client = Client(enforce_csrf_checks=True)
    client.force_login(manager_user)

    assert client.post(f"/dashboard/booking/{booking.pk}/{action}/").status_code == 403
    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert fake_gateway.calls == []
