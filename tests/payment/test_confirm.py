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

    def slow_refund(*args):
        result = refund(*args)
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
