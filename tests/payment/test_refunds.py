from datetime import timedelta
from decimal import Decimal

import pytest

from booking.models import Booking
from booking.state import IllegalTransition
from payment.models import Payment
from payment.refunds import CancelNotAllowed, CancelResult, RefundFailed, cancel_booking, complete_booking


@pytest.fixture
def booking(customer, make_service, now):
    scheduled = now + timedelta(days=2)
    return Booking.objects.create(
        user=customer, service=make_service(price=Decimal("999.00")),
        date=scheduled.date(), slot=scheduled.time(), state="confirmed", price=Decimal("199.45"),
    )


@pytest.fixture
def paid_payment(booking):
    payment = Payment.objects.create(
        user=booking.user, order_id="order_refund_test", payment_id="pay_refund_test",
        status="paid", amount=Decimal("598.35"),
    )
    payment.bookings.add(booking)
    return payment


def test_refund_amount_is_booking_price_in_paise(booking, paid_payment, fake_gateway):
    result = cancel_booking(booking, by_manager=False)

    assert result == CancelResult(refund_issued=True, amount=Decimal("199.45"))
    assert fake_gateway.calls == [("refund", "pay_refund_test", 19945)]
    booking.refresh_from_db()
    assert booking.refund_amount == Decimal("199.45")
    assert booking.refund_id == "rfnd_test_1"


def test_refund_failure_leaves_booking_confirmed(booking, paid_payment, fake_gateway):
    fake_gateway.fail_refund = True

    with pytest.raises(RefundFailed):
        cancel_booking(booking, by_manager=False)

    booking.refresh_from_db()
    paid_payment.refresh_from_db()
    assert booking.state == "confirmed"
    assert booking.refund_id is None
    assert booking.refund_amount is None
    assert paid_payment.status == "paid"
    assert paid_payment.refund_id is None
    assert paid_payment.refund_amount is None
    assert fake_gateway.calls == [("refund", "pay_refund_test", 19945)]


def test_late_customer_cancellation_is_rejected(booking, paid_payment, fake_gateway, now):
    booking.date = now.date()
    booking.save(update_fields=["date"])

    with pytest.raises(CancelNotAllowed):
        cancel_booking(booking, by_manager=False, now=now)

    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert fake_gateway.calls == []


def test_refund_processed_immediately_marks_refunded(booking, paid_payment, fake_gateway):
    cancel_booking(booking, by_manager=False)

    booking.refresh_from_db()
    assert booking.state == "refunded"


@pytest.mark.parametrize("status", ["pending", "created", "completed", "succeeded"])
def test_only_processed_refund_marks_refunded(
    booking, paid_payment, fake_gateway, monkeypatch, status,
):
    refund = fake_gateway.refund

    def refund_with_status(payment_id, amount_paise, idempotency_key, notes=None):
        response = refund(payment_id, amount_paise, idempotency_key, notes=notes)
        return {**response, "status": status}

    monkeypatch.setattr(fake_gateway, "refund", refund_with_status)

    cancel_booking(booking, by_manager=False)

    booking.refresh_from_db()
    assert booking.state == "refund_pending"
    assert booking.refund_id == "rfnd_test_1"
    assert booking.refund_amount == Decimal("199.45")


def test_cancel_unpaid_confirmed_booking_no_refund(booking, fake_gateway):
    result = cancel_booking(booking, by_manager=False)

    booking.refresh_from_db()
    assert booking.state == "cancelled"
    assert booking.refund_id is None
    assert booking.refund_amount is None
    assert result == CancelResult(refund_issued=False, amount=Decimal("0.00"))
    assert fake_gateway.calls == []


@pytest.mark.parametrize(
    "status,payment_id",
    [("created", "pay_test"), ("failed", "pay_test"), ("paid", ""), ("paid", None)],
)
def test_only_paid_payment_with_payment_id_is_refunded(
    booking, paid_payment, fake_gateway, status, payment_id,
):
    paid_payment.status = status
    paid_payment.payment_id = payment_id
    paid_payment.save()

    result = cancel_booking(booking, by_manager=False)

    booking.refresh_from_db()
    assert booking.state == "cancelled"
    assert result.refund_issued is False
    assert fake_gateway.calls == []


def test_newer_unpaid_payment_does_not_hide_paid_payment(booking, paid_payment, fake_gateway):
    latest = Payment.objects.create(user=booking.user, order_id="order_newer", amount="199.45")
    latest.bookings.add(booking)

    cancel_booking(booking, by_manager=False)

    assert fake_gateway.calls == [("refund", "pay_refund_test", 19945)]


def test_cancelling_one_booking_does_not_refund_other_bookings(booking, paid_payment, fake_gateway):
    sibling = Booking.objects.create(
        user=booking.user, service=booking.service, date=booking.date,
        slot=booking.slot, price=Decimal("398.90"), state="confirmed",
    )
    paid_payment.bookings.add(sibling)

    cancel_booking(booking, by_manager=False)

    sibling.refresh_from_db()
    paid_payment.refresh_from_db()
    assert sibling.state == "confirmed"
    assert sibling.refund_id is None
    assert paid_payment.status == "paid"
    assert fake_gateway.calls == [("refund", "pay_refund_test", 19945)]


def test_manager_can_cancel_within_24h(booking, paid_payment, fake_gateway, now):
    booking.date = now.date()
    booking.save(update_fields=["date"])

    cancel_booking(booking, by_manager=True, now=now)

    booking.refresh_from_db()
    assert booking.state == "refunded"
    assert fake_gateway.calls == [("refund", "pay_refund_test", 19945)]


@pytest.mark.parametrize("by_manager", [False, True])
@pytest.mark.parametrize("state", ["held", "completed", "expired", "cancelled", "refund_pending", "refunded"])
def test_nonconfirmed_booking_cannot_be_cancelled(booking, paid_payment, fake_gateway, by_manager, state):
    Booking.objects.filter(pk=booking.pk).update(state=state)

    with pytest.raises(CancelNotAllowed):
        cancel_booking(booking, by_manager=by_manager)

    booking.refresh_from_db()
    assert booking.state == state
    assert fake_gateway.calls == []


def test_repeated_cancel_using_stale_booking_does_not_refund_twice(booking, paid_payment, fake_gateway):
    cancel_booking(booking, by_manager=True)

    with pytest.raises(CancelNotAllowed):
        cancel_booking(booking, by_manager=True)

    assert fake_gateway.calls == [("refund", "pay_refund_test", 19945)]


def test_complete_booking_marks_confirmed_booking_completed(booking, paid_payment, fake_gateway):
    assert complete_booking(booking) is None

    booking.refresh_from_db()
    paid_payment.refresh_from_db()
    assert booking.state == "completed"
    assert paid_payment.status == "paid"
    assert fake_gateway.calls == []


def test_complete_booking_refuses_unknown_refund_outcome(booking, paid_payment, fake_gateway):
    fake_gateway.fail_refund = True
    with pytest.raises(RefundFailed):
        cancel_booking(booking, by_manager=True)

    with pytest.raises(CancelNotAllowed, match="A refund for this booking is in progress"):
        complete_booking(booking)

    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert booking.refund_idempotency_key


@pytest.mark.parametrize("state", ["held", "completed", "expired", "cancelled", "refund_pending", "refunded"])
def test_only_confirmed_bookings_can_be_completed(booking, state, fake_gateway):
    Booking.objects.filter(pk=booking.pk).update(state=state)

    with pytest.raises(IllegalTransition):
        complete_booking(booking)

    booking.refresh_from_db()
    assert booking.state == state
    assert fake_gateway.calls == []


@pytest.mark.django_db(transaction=True)
def test_cancel_retry_reuses_committed_refund_key(booking, paid_payment, fake_gateway, monkeypatch):
    from uuid import UUID

    from payment.gateway import GatewayError

    refund = fake_gateway.refund
    keys = []

    def refund_then_timeout(payment_id, amount_paise, idempotency_key=None, notes=None):
        keys.append(idempotency_key)
        result = refund(payment_id, amount_paise, idempotency_key, notes=notes)
        if len(keys) == 1:
            raise GatewayError("Response lost")
        return result

    monkeypatch.setattr(fake_gateway, "refund", refund_then_timeout)
    with pytest.raises(RefundFailed):
        cancel_booking(booking, by_manager=False)
    booking.refresh_from_db()
    assert booking.state == "confirmed"
    assert booking.refund_idempotency_key == keys[0]
    assert UUID(keys[0]).hex == keys[0]

    cancel_booking(booking, by_manager=False)
    booking.refresh_from_db()
    assert keys == [keys[0], keys[0]]
    assert fake_gateway.refund_idempotency_keys == keys
    assert len(fake_gateway.refunds) == 1
    assert booking.refund_id == "rfnd_test_1"
    assert booking.state == "refunded"
