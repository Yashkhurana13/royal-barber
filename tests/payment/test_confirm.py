from datetime import time, timedelta

import pytest

from booking.state import transition
from payment.models import Payment
from payment.services import PaymentError, confirm_payment, create_order


def test_confirm_moves_held_to_confirmed(customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])

    result = confirm_payment(payment.order_id, "pay_test", "signed", user=customer)

    result.refresh_from_db()
    booking.refresh_from_db()
    assert result.pk == payment.pk
    assert result.status == Payment.STATUS_PAID
    assert result.payment_id == "pay_test"
    assert result.signature == "signed"
    assert booking.state == "confirmed"
    assert ("verify_payment_signature", payment.order_id, "pay_test", "signed") in fake_gateway.calls


def test_confirm_bad_signature_changes_nothing(customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    fake_gateway.bad_signature = True
    with pytest.raises(PaymentError):
        confirm_payment(payment.order_id, "pay_test", "bad", user=customer)
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "created"
    assert payment.payment_id is None
    assert booking.state == "held"


def test_confirm_checks_ownership(customer, other_customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    with pytest.raises(PaymentError):
        confirm_payment(payment.order_id, "pay_test", "signed", user=other_customer)
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "created"
    assert booking.state == "held"
    assert len(fake_gateway.calls) == 1  # Only order creation reached the gateway.


def test_confirm_is_idempotent(customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    first = confirm_payment(payment.order_id, "pay_test", "signed", user=customer)
    second = confirm_payment(payment.order_id, "pay_test", "signed", user=customer)
    assert first.pk == second.pk
    assert second.status == "paid"
    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert not any(call[0] == "refund" for call in fake_gateway.calls)


def test_repeat_confirm_still_checks_signature(customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    confirm_payment(payment.order_id, "pay_test", "signed", user=customer)
    fake_gateway.bad_signature = True
    with pytest.raises(PaymentError):
        confirm_payment(payment.order_id, "pay_test", "bad", user=customer)


def test_confirm_rejects_different_payment_id_on_replay(customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    confirm_payment(payment.order_id, "pay_test", None)
    with pytest.raises(PaymentError):
        confirm_payment(payment.order_id, "pay_different", None)
    payment.refresh_from_db()
    assert payment.payment_id == "pay_test"


def test_confirm_webhook_skips_checkout_signature(customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    fake_gateway.bad_signature = True
    assert confirm_payment(payment.order_id, "pay_test", None).status == "paid"
    assert [call[0] for call in fake_gateway.calls] == ["create_order"]


@pytest.mark.parametrize("state", ["completed", "cancelled", "refund_pending", "refunded"])
def test_replay_does_not_reconfirm_later_booking_state(customer, make_booking, fake_gateway, state):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    confirm_payment(payment.order_id, "pay_test", None)
    booking.state = state
    booking.save(update_fields=["state"])
    if state in {"refund_pending", "refunded"}:
        payment.status = state
        payment.save(update_fields=["status"])
    result = confirm_payment(payment.order_id, "pay_test", "signed", user=customer)
    booking.refresh_from_db()
    assert booking.state == state
    assert result.status == (state if state in {"refund_pending", "refunded"} else "paid")


def test_paid_after_hold_expired_refunds_in_full(customer, make_booking, fake_gateway):
    expired = make_booking()
    held = make_booking(slot=time(11, 30), price="50.25")
    payment = create_order(customer, [held.pk, expired.pk])
    transition(expired, "expired")

    with pytest.raises(PaymentError) as error:
        confirm_payment(payment.order_id, "pay_test", "signed", user=customer)

    assert error.value.user_message == "Your hold expired, so we refunded your payment. Please book again."
    payment.refresh_from_db()
    expired.refresh_from_db()
    held.refresh_from_db()
    assert payment.status == "refunded"
    assert payment.payment_id == "pay_test"
    assert payment.refund_id == "rfnd_test_1"
    assert str(payment.refund_amount) == "249.25"
    assert expired.state == "expired"
    assert held.state == "held"
    assert ("refund", "pay_test", 24925) in fake_gateway.calls

    # Repeated browser/webhook delivery must not start another refund.
    with pytest.raises(PaymentError, match="Your hold expired"):
        confirm_payment(payment.order_id, "pay_test", None)
    assert len([call for call in fake_gateway.calls if call[0] == "refund"]) == 1


def test_expired_hold_refund_failure_changes_nothing(customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    transition(booking, "expired")
    fake_gateway.fail_refund = True
    with pytest.raises(PaymentError):
        confirm_payment(payment.order_id, "pay_test", None)
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "created"
    assert payment.refund_id is None
    assert booking.state == "expired"

    fake_gateway.fail_refund = False
    with pytest.raises(PaymentError, match="Your hold expired"):
        confirm_payment(payment.order_id, "pay_test", None)
    payment.refresh_from_db()
    assert payment.status == "refunded"


def test_unswept_past_due_hold_confirms_when_slot_still_free(customer, make_booking, fake_gateway, now, time_machine):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    time_machine.move_to(now + timedelta(minutes=12))
    assert confirm_payment(payment.order_id, "pay_test", None).status == "paid"
    booking.refresh_from_db()
    assert booking.state == "confirmed"


@pytest.mark.parametrize("hold_still_live", [False, True])
@pytest.mark.parametrize("seconds_after_start", [0, 1])
def test_capture_at_or_after_appointment_refunds_entire_order(
    customer, make_booking, fake_gateway, now, time_machine, hold_still_live, seconds_after_start,
):
    booking = make_booking(
        slot=time(9, 5),
        hold_expires_at=now + timedelta(minutes=10 if hold_still_live else 1),
    )
    later = make_booking(slot=time(11), price="50.25")
    payment = create_order(customer, [booking.pk, later.pk])
    time_machine.move_to(now + timedelta(minutes=5, seconds=seconds_after_start), tick=False)

    for _ in range(2):
        with pytest.raises(PaymentError, match="Your hold expired"):
            confirm_payment(payment.order_id, "pay_test", "signed", user=customer)

    payment.refresh_from_db()
    booking.refresh_from_db()
    later.refresh_from_db()
    assert payment.status == "refunded"
    assert str(payment.refund_amount) == "249.25"
    assert booking.state == later.state == "held"
    assert [call for call in fake_gateway.calls if call[0] == "refund"] == [("refund", "pay_test", 24925)]


@pytest.mark.parametrize("replacement_state", ["held", "confirmed", "completed"])
def test_unswept_past_due_hold_refunds_if_slot_taken(
    customer, other_customer, make_booking, fake_gateway, now, time_machine, replacement_state,
):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    time_machine.move_to(now + timedelta(minutes=12))
    replacement = make_booking(
        user=other_customer, state=replacement_state, slot=time(11, 15),
        hold_expires_at=now + timedelta(minutes=22),
    )
    with pytest.raises(PaymentError, match="Your hold expired"):
        confirm_payment(payment.order_id, "pay_test", None)
    booking.refresh_from_db()
    replacement.refresh_from_db()
    payment.refresh_from_db()
    assert booking.state == "held"
    assert replacement.state == replacement_state
    assert payment.status == "refunded"
    assert ("refund", "pay_test", 19900) in fake_gateway.calls


@pytest.mark.django_db(transaction=True)
def test_overlapping_sqlite_callbacks_refund_only_once(customer, make_booking, fake_gateway, tmp_path, monkeypatch):
    import sqlite3
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import connection, connections

    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    transition(booking, "expired")
    database_path = tmp_path / "payment-callbacks.sqlite3"
    with sqlite3.connect(database_path) as copy:
        connection.connection.backup(copy)

    refund_started = Event()
    second_started = Event()
    duplicate_refund = Event()
    release_refund = Event()
    refund = fake_gateway.refund

    def slow_refund(*args, **kwargs):
        result = refund(*args, **kwargs)
        if refund_started.is_set():
            duplicate_refund.set()
        else:
            refund_started.set()
            assert release_refund.wait(timeout=5)
        return result

    def capture(second=False):
        if second:
            second_started.set()
        try:
            confirm_payment(payment.order_id, "pay_test", None)
        except PaymentError as exc:
            assert exc.user_message == "Your hold expired, so we refunded your payment. Please book again."
            return "refunded"
        finally:
            connections.close_all()

    monkeypatch.setattr(fake_gateway, "refund", slow_refund)
    with monkeypatch.context() as patch:
        patch.setitem(connection.settings_dict, "NAME", str(database_path))
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(capture)
            try:
                assert refund_started.wait(timeout=5)
                second = pool.submit(capture, True)
                assert second_started.wait(timeout=5)
                duplicate_refund.wait(timeout=0.5)
            finally:
                release_refund.set()
            assert [first.result(timeout=5), second.result(timeout=5)] == ["refunded", "refunded"]
    assert not duplicate_refund.is_set()
    assert [call for call in fake_gateway.calls if call[0] == "refund"] == [("refund", "pay_test", 19900)]
    with sqlite3.connect(database_path) as copy:
        assert copy.execute("SELECT status FROM payment_payment").fetchall() == [("refunded",)]
        assert copy.execute("SELECT state FROM booking_booking").fetchall() == [("expired",)]


@pytest.mark.parametrize("state", ["confirmed", "completed", "cancelled", "refund_pending", "refunded"])
def test_captured_order_with_unavailable_bookings_records_full_refund(
    customer, make_booking, fake_gateway, state,
):
    first, second = make_booking(), make_booking(price="50.25")
    payment = create_order(customer, [first.pk, second.pk])
    first.state = state
    first.save(update_fields=["state"])

    with pytest.raises(PaymentError, match="cannot be confirmed"):
        confirm_payment(payment.order_id, "pay_duplicate", None)

    payment.refresh_from_db()
    first.refresh_from_db()
    second.refresh_from_db()
    assert payment.payment_id == "pay_duplicate"
    assert payment.status == "refunded"
    assert payment.refund_id == "rfnd_test_1"
    assert payment.refund_amount == payment.amount == 249.25
    assert first.state == state
    assert second.state == "held"


@pytest.mark.parametrize("state", ["expired", "confirmed"])
@pytest.mark.parametrize("refund_status", ["pending", "created", "completed", "succeeded"])
def test_full_refund_stays_pending_until_processed(
    customer, make_booking, fake_gateway, monkeypatch, state, refund_status,
):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    booking.state = state
    booking.save(update_fields=["state"])
    refund = fake_gateway.refund

    def pending_refund(*args, **kwargs):
        return {**refund(*args, **kwargs), "status": refund_status}

    monkeypatch.setattr(fake_gateway, "refund", pending_refund)
    with pytest.raises(PaymentError):
        confirm_payment(payment.order_id, "pay_test", None)
    payment.refresh_from_db()
    assert payment.status == "refund_pending"
    assert payment.refund_id == "rfnd_test_1"
    assert payment.payment_id == "pay_test"
    confirm_payment(payment.order_id, "pay_test", None)
    assert len([call for call in fake_gateway.calls if call[0] == "refund"]) == 1


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("state", ["expired", "confirmed"])
def test_failed_full_refund_retry_reuses_committed_key(
    customer, make_booking, fake_gateway, monkeypatch, state,
):
    from uuid import UUID

    from django.db import connection

    from payment.gateway import GatewayError

    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    booking.state = state
    booking.save(update_fields=["state"])
    refund = fake_gateway.refund
    keys = []

    def refund_then_timeout(payment_id, amount_paise, idempotency_key=None, notes=None):
        # The provider accepted the refund before the response was lost.
        if idempotency_key:
            assert UUID(idempotency_key).hex == idempotency_key
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT refund_idempotency_key FROM payment_payment WHERE id = %s", [payment.pk],
                )
                assert cursor.fetchone()[0] == idempotency_key
        keys.append(idempotency_key)
        result = refund(payment_id, amount_paise, idempotency_key, notes=notes)
        if len(keys) == 1:
            raise GatewayError("Response lost")
        return result

    monkeypatch.setattr(fake_gateway, "refund", refund_then_timeout)
    with pytest.raises(PaymentError, match="could not be refunded"):
        confirm_payment(payment.order_id, "pay_test", None)
    payment.refresh_from_db()
    assert payment.refund_idempotency_key == keys[0]
    assert keys[0]
    assert payment.status == "created"

    with pytest.raises(PaymentError):
        confirm_payment(payment.order_id, "pay_test", None)
    payment.refresh_from_db()
    assert keys == [keys[0], keys[0]]
    assert fake_gateway.refund_idempotency_keys == keys
    assert len(fake_gateway.refunds) == 1
    assert payment.refund_id == "rfnd_test_1"
    assert payment.status == "refunded"


def test_authorized_browser_payment_waits_for_capture(customer, make_booking, fake_gateway):
    from tests.payment.test_webhook import captured_event
    from payment.services import handle_webhook_event

    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    fake_gateway.payment_entity = {
        "id": "pay_test", "status": "authorized", "order_id": payment.order_id,
        "amount": 19900, "currency": "INR",
    }

    with pytest.raises(PaymentError) as error:
        confirm_payment(payment.order_id, "pay_test", "signed", user=customer)
    assert str(error.value) == "Payment received and being processed. Your booking will be confirmed shortly."
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "created"
    assert booking.state == "held"

    handle_webhook_event(captured_event(payment.order_id))
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "paid"
    assert booking.state == "confirmed"


@pytest.mark.parametrize("field,value", [
    ("status", "failed"), ("status", None), ("order_id", "order_wrong"),
    ("amount", 1), ("amount", "19900"), ("currency", "USD"), ("currency", None),
])
def test_browser_checks_capture_details(customer, make_booking, fake_gateway, field, value):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    fake_gateway.payment_entity = {
        "id": "pay_test", "status": "captured", "order_id": payment.order_id,
        "amount": 19900, "currency": "INR", field: value,
    }
    with pytest.raises(PaymentError, match="Payment verification failed"):
        confirm_payment(payment.order_id, "pay_test", "signed", user=customer)
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "created"
    assert payment.payment_id is None
    assert booking.state == "held"


def test_full_refund_retry_cannot_confirm_if_slot_becomes_free(
    customer, other_customer, make_booking, fake_gateway, now, time_machine,
):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    time_machine.move_to(now + timedelta(minutes=12))
    replacement = make_booking(user=other_customer, state="confirmed")
    fake_gateway.fail_refund = True
    with pytest.raises(PaymentError, match="could not be refunded"):
        confirm_payment(payment.order_id, "pay_test", None)
    first_key = fake_gateway.refund_idempotency_keys[-1]

    replacement.state = "cancelled"
    replacement.save(update_fields=["state"])
    fake_gateway.fail_refund = False
    with pytest.raises(PaymentError, match="Your hold expired"):
        confirm_payment(payment.order_id, "pay_test", None)
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "refunded"
    assert booking.state == "held"
    assert fake_gateway.refund_idempotency_keys == [first_key, first_key]
