import json

import pytest
from django.test import Client

from payment.models import Payment
from payment.gateway import GatewayError
from payment.refunds import RefundFailed, cancel_booking
from payment.services import PaymentError, confirm_payment, create_order, handle_webhook_event


def captured_event(order_id, payment_id="pay_test"):
    return {
        "event": "payment.captured",
        "payload": {"payment": {"entity": {
            "id": payment_id, "order_id": order_id, "status": "captured", "amount": 19900, "currency": "INR",
        }}},
    }


def refund_event(refund_id):
    return {"event": "refund.processed", "payload": {"refund": {"entity": {"id": refund_id}}}}


def test_captured_event_confirms_without_browser(customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    event = captured_event(payment.order_id)
    handle_webhook_event(event)
    handle_webhook_event(event)
    booking.refresh_from_db()
    payment.refresh_from_db()
    assert booking.state == "confirmed"
    assert payment.status == "paid"
    assert payment.payment_id == "pay_test"
    assert [call[0] for call in fake_gateway.calls] == ["create_order"]


def test_captured_event_after_expiry_refunds_once(customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    booking.state = "expired"
    booking.save(update_fields=["state"])
    handle_webhook_event(captured_event(payment.order_id))
    handle_webhook_event(captured_event(payment.order_id))
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "refunded"
    assert booking.state == "expired"
    assert [call for call in fake_gateway.calls if call[0] == "refund"] == [("refund", "pay_test", 19900)]


def test_refund_processed_updates_only_matching_pending_bookings(customer, make_booking, fake_gateway):
    first = make_booking(state="refund_pending", refund_id="rfnd_first")
    second = make_booking(state="refund_pending", refund_id="rfnd_second")
    unrelated = make_booking(state="confirmed", refund_id="rfnd_first")
    payment = Payment.objects.create(user=customer, order_id="order_refund", amount="398.00", status="paid")
    payment.bookings.set([first, second])

    handle_webhook_event(refund_event("rfnd_first"))
    first.refresh_from_db()
    second.refresh_from_db()
    unrelated.refresh_from_db()
    payment.refresh_from_db()
    assert first.state == "refunded"
    assert second.state == "refund_pending"
    assert unrelated.state == "confirmed"
    assert payment.status == "paid"

    handle_webhook_event(refund_event("rfnd_second"))
    handle_webhook_event(refund_event("rfnd_second"))
    payment.refresh_from_db()
    assert payment.status == "refunded"
    assert fake_gateway.calls == []


@pytest.mark.parametrize("event", [{}, {"event": "order.paid"}, {"event": "payment.failed"}, refund_event("unknown")])
def test_other_webhook_events_are_ignored(customer, make_booking, fake_gateway, event):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    handle_webhook_event(event)
    booking.refresh_from_db()
    payment.refresh_from_db()
    assert booking.state == "held"
    assert payment.status == "created"
    assert len(fake_gateway.calls) == 1


def test_webhook_bad_signature_400(client, customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    fake_gateway.bad_signature = True
    response = client.post(
        "/payments/webhook/", captured_event(payment.order_id), content_type="application/json",
        HTTP_X_RAZORPAY_SIGNATURE="bad",
    )
    assert response.status_code == 400
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "created"
    assert booking.state == "held"


def test_webhook_requires_signature_header(client, fake_gateway):
    response = client.post("/payments/webhook/", {"event": "ignored"}, content_type="application/json")
    assert response.status_code == 400
    assert fake_gateway.calls == []


def test_webhook_checks_exact_body_and_needs_no_csrf_or_login(customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    body = json.dumps(captured_event(payment.order_id), indent=2).encode() + b"\n"
    response = Client(enforce_csrf_checks=True).post(
        "/payments/webhook/", body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE="signed",
    )
    assert response.status_code == 200
    assert ("verify_webhook_signature", body, "signed") in fake_gateway.calls
    booking.refresh_from_db()
    assert booking.state == "confirmed"


@pytest.mark.parametrize("first", ["webhook", "browser"])
def test_webhook_then_browser_verify_both_succeed(client, customer, make_booking, fake_gateway, first):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    client.force_login(customer)

    def browser():
        return client.post(
            f"/payments/verify/{payment.order_id}/",
            {"razorpay_order_id": payment.order_id, "razorpay_payment_id": "pay_test", "razorpay_signature": "signed"},
            content_type="application/json",
        )

    def webhook():
        return client.post(
            "/payments/webhook/", captured_event(payment.order_id), content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="signed",
        )

    callbacks = [webhook, browser] if first == "webhook" else [browser, webhook]
    for callback in callbacks * 2:
        response = callback()
        assert response.status_code == 200
        assert response.json()["success"] is True
    booking.refresh_from_db()
    payment.refresh_from_db()
    assert booking.state == "confirmed"
    assert payment.status == "paid"
    assert Payment.objects.count() == 1
    assert not any(call[0] == "refund" for call in fake_gateway.calls)


def test_webhook_refund_processed_marks_refunded(client, customer, make_booking, fake_gateway):
    booking = make_booking(state="refund_pending", refund_id="rfnd_test")
    payment = Payment.objects.create(user=customer, order_id="order_test", amount="199.00", status="refund_pending")
    payment.bookings.add(booking)
    for _ in range(2):
        response = client.post(
            "/payments/webhook/", refund_event("rfnd_test"), content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="signed",
        )
        assert response.status_code == 200
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "refunded"
    assert booking.state == "refunded"


def test_expired_capture_acknowledged_and_browser_shows_refund(client, customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    booking.state = "expired"
    booking.save(update_fields=["state"])
    response = client.post(
        "/payments/webhook/", captured_event(payment.order_id), content_type="application/json",
        HTTP_X_RAZORPAY_SIGNATURE="signed",
    )
    assert response.status_code == 200
    client.force_login(customer)
    response = client.post(
        f"/payments/verify/{payment.order_id}/",
        {"razorpay_payment_id": "pay_test", "razorpay_signature": "signed"}, content_type="application/json",
    )
    assert response.status_code == 400
    assert response.json()["user_message"] == "Your hold expired, so we refunded your payment. Please book again."
    payment.refresh_from_db()
    assert payment.status == "refunded"
    assert [call for call in fake_gateway.calls if call[0] == "refund"] == [("refund", "pay_test", 19900)]


@pytest.mark.parametrize("body,status", [("{", 400), ("[]", 400), ('{"event": "ignored"}', 200)])
def test_webhook_bad_json_and_unknown_events(client, fake_gateway, body, status):
    response = client.post(
        "/payments/webhook/", body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE="signed",
    )
    assert response.status_code == status


def test_webhook_refund_failure_is_retried_without_leaking_errors(client, customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    booking.state = "expired"
    booking.save(update_fields=["state"])
    fake_gateway.fail_refund = True
    response = client.post(
        "/payments/webhook/", captured_event(payment.order_id), content_type="application/json",
        HTTP_X_RAZORPAY_SIGNATURE="signed",
    )
    assert response.status_code == 500
    assert response.json()["user_message"] == "Webhook could not be processed. Please try again."
    assert b"Could not refund payment" not in response.content
    payment.refresh_from_db()
    assert payment.status == "created"
    fake_gateway.fail_refund = False
    assert client.post(
        "/payments/webhook/", captured_event(payment.order_id), content_type="application/json",
        HTTP_X_RAZORPAY_SIGNATURE="signed",
    ).status_code == 200


def test_duplicate_order_capture_is_refunded_and_acknowledged(client, customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    # A legacy duplicate order has already confirmed the same booking.
    winner = Payment.objects.create(
        user=customer, order_id="order_winner", payment_id="pay_winner", amount="199", status="paid",
    )
    winner.bookings.add(booking)
    booking.state = "confirmed"
    booking.save(update_fields=["state"])

    for _ in range(2):
        response = client.post(
            "/payments/webhook/", captured_event(payment.order_id), content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="signed",
        )
        assert response.status_code == 200
    payment.refresh_from_db()
    winner.refresh_from_db()
    booking.refresh_from_db()
    assert payment.payment_id == "pay_test"
    assert payment.refund_amount == 199
    assert payment.status == "refunded"
    assert winner.status == "paid"
    assert booking.state == "confirmed"
    assert len([call for call in fake_gateway.calls if call[0] == "refund"]) == 1


def test_refund_processed_matches_payment_refund_id(customer, make_booking, fake_gateway):
    booking = make_booking(state="expired")
    payment = Payment.objects.create(
        user=customer, order_id="order_full_refund", amount="199", status="refund_pending", refund_id="rfnd_full",
    )
    payment.bookings.add(booking)
    other = Payment.objects.create(
        user=customer, order_id="order_other", amount="199", status="refund_pending", refund_id="rfnd_other",
    )
    for _ in range(2):
        handle_webhook_event(refund_event("rfnd_full"))
    payment.refresh_from_db()
    other.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "refunded"
    assert other.status == "refund_pending"
    assert booking.state == "expired"
    assert fake_gateway.calls == []


@pytest.mark.parametrize("field,value", [
    ("amount", 1), ("amount", None), ("currency", "USD"), ("currency", None),
    ("order_id", "order_wrong"), ("status", "authorized"),
])
def test_captured_webhook_rejects_mismatched_entity(customer, make_booking, fake_gateway, field, value):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    event = captured_event(payment.order_id)
    event["payload"]["payment"]["entity"][field] = value
    with pytest.raises(PaymentError):
        handle_webhook_event(event)
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "created"
    assert booking.state == "held"


def test_booking_refund_cannot_complete_different_full_order_refund(customer, make_booking, fake_gateway):
    booking = make_booking(state="refund_pending", refund_id="rfnd_booking")
    payment = Payment.objects.create(
        user=customer, order_id="order_full_refund", amount="199",
        status="refund_pending", refund_id="rfnd_full",
    )
    payment.bookings.add(booking)

    handle_webhook_event(refund_event("rfnd_booking"))

    booking.refresh_from_db()
    payment.refresh_from_db()
    assert booking.state == "refunded"
    assert payment.status == "refund_pending"
    handle_webhook_event(refund_event("rfnd_full"))
    payment.refresh_from_db()
    assert payment.status == "refunded"


@pytest.mark.parametrize("with_sibling", [False, True])
def test_lost_booking_refund_response_is_recovered_by_webhook(
    customer, make_booking, fake_gateway, monkeypatch, with_sibling,
):
    booking = make_booking(state="confirmed", price="199.45")
    sibling = make_booking(state="confirmed", price="398.90") if with_sibling else None
    payment = Payment.objects.create(
        user=customer, order_id="order_lost_booking", payment_id="pay_lost_booking",
        amount="598.35" if with_sibling else "199.45", status="paid",
    )
    payment.bookings.set([booking, sibling] if sibling else [booking])
    refund = fake_gateway.refund

    def refund_then_timeout(*args, **kwargs):
        refund(*args, **kwargs)
        raise GatewayError("Response lost")

    monkeypatch.setattr(fake_gateway, "refund", refund_then_timeout)
    with pytest.raises(RefundFailed):
        cancel_booking(booking, by_manager=True)
    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert booking.refund_id is None
    assert booking.refund_idempotency_key

    event = refund_event("rfnd_test_1")
    event["payload"]["refund"]["entity"].update({
        "amount": 19945,
        "notes": {"idempotency_key": booking.refund_idempotency_key, "booking_id": booking.pk},
    })
    for _ in range(2):
        handle_webhook_event(event)
    booking.refresh_from_db()
    payment.refresh_from_db()
    assert booking.state == "refunded"
    assert booking.refund_id == "rfnd_test_1"
    assert str(booking.refund_amount) == "199.45"
    assert payment.status == ("paid" if sibling else "refunded")
    assert fake_gateway.refund_notes == [event["payload"]["refund"]["entity"]["notes"]]
    assert len(fake_gateway.refunds) == 1
    if sibling:
        sibling.refresh_from_db()
        assert sibling.state == "confirmed"
        assert sibling.refund_id is None


@pytest.mark.parametrize("state", ["expired", "confirmed"])
def test_lost_full_refund_response_is_recovered_by_webhook(
    customer, make_booking, fake_gateway, monkeypatch, state,
):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    booking.state = state
    booking.save(update_fields=["state"])
    refund = fake_gateway.refund

    def refund_then_timeout(*args, **kwargs):
        refund(*args, **kwargs)
        raise GatewayError("Response lost")

    monkeypatch.setattr(fake_gateway, "refund", refund_then_timeout)
    with pytest.raises(PaymentError, match="could not be refunded"):
        confirm_payment(payment.order_id, "pay_test", None)
    payment.refresh_from_db()
    assert payment.status == "created"
    assert payment.refund_id is None
    assert payment.refund_idempotency_key

    event = refund_event("rfnd_test_1")
    event["payload"]["refund"]["entity"].update({
        "amount": 19900,
        "notes": {"idempotency_key": payment.refund_idempotency_key, "payment_id": payment.pk},
    })
    for _ in range(2):
        handle_webhook_event(event)
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "refunded"
    assert payment.refund_id == "rfnd_test_1"
    assert str(payment.refund_amount) == "199.00"
    assert booking.state == state
    assert fake_gateway.refund_notes == [event["payload"]["refund"]["entity"]["notes"]]
    assert len(fake_gateway.refunds) == 1
