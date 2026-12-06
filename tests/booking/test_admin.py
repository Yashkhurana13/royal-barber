import pytest
from django.contrib import admin
from django.contrib.messages import get_messages

from booking.models import Booking
from payment.models import Payment


@pytest.fixture
def admin_client(client, manager_user):
    manager_user.is_superuser = True
    manager_user.save(update_fields=["is_superuser"])
    client.force_login(manager_user)
    return client


@pytest.fixture
def paid_booking(customer, make_booking):
    booking = make_booking()
    payment = Payment.objects.create(
        user=customer, order_id="order_admin", payment_id="pay_admin", amount="199.00", status="paid",
    )
    payment.bookings.add(booking)
    return booking


def test_admin_cancel_paid_booking_issues_refund(admin_client, paid_booking, fake_gateway):
    response = admin_client.post("/admin/booking/booking/", {
        "action": "mark_canceled", "_selected_action": [paid_booking.pk],
    }, follow=True)

    assert response.status_code == 200
    paid_booking.refresh_from_db()
    assert paid_booking.state == "refunded"
    assert str(paid_booking.refund_amount) == "199.00"
    assert fake_gateway.calls == [("refund", "pay_admin", 19900)]


def test_admin_cancel_reports_failure_and_continues(
    admin_client, paid_booking, make_booking, fake_gateway,
):
    unpaid = make_booking()
    fake_gateway.fail_refund = True
    response = admin_client.post("/admin/booking/booking/", {
        "action": "mark_canceled", "_selected_action": [paid_booking.pk, unpaid.pk],
    }, follow=True)

    paid_booking.refresh_from_db()
    unpaid.refresh_from_db()
    assert paid_booking.state == "confirmed"
    assert unpaid.state == "cancelled"
    assert any(
        str(paid_booking.pk) in str(message) and "refund" in str(message).lower()
        for message in get_messages(response.wsgi_request) if message.level_tag == "error"
    )


def test_admin_complete_refuses_unknown_refund(admin_client, paid_booking, fake_gateway):
    paid_booking.refund_idempotency_key = "refund-outcome-unknown"
    paid_booking.save(update_fields=["refund_idempotency_key"])

    response = admin_client.post("/admin/booking/booking/", {
        "action": "mark_completed", "_selected_action": [paid_booking.pk],
    }, follow=True)

    paid_booking.refresh_from_db()
    assert paid_booking.state == "confirmed"
    assert any("refund" in str(message).lower() for message in get_messages(response.wsgi_request))
    assert fake_gateway.calls == []


def test_admin_form_cannot_edit_state_or_refund_details(rf, manager_user, paid_booking):
    request = rf.get("/admin/booking/booking/")
    request.user = manager_user
    form = admin.site._registry[Booking].get_form(request, paid_booking)

    assert not {"state", "refund_id", "refund_amount", "refund_idempotency_key"} & form.base_fields.keys()
