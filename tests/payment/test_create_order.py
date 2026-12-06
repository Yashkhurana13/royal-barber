from datetime import timedelta
from decimal import Decimal

import pytest

from payment.models import Payment
from payment.services import PaymentError, create_order


def test_order_uses_booking_prices_and_is_created(customer, make_booking, fake_gateway):
    first = make_booking(price="199.00")
    second = make_booking(price="50.25")
    # Checkout uses the price saved on the hold, even after the catalogue changes.
    first.service.price = Decimal("999.00")
    first.service.save(update_fields=["price"])

    payment = create_order(customer, [first.pk, second.pk])

    payment.refresh_from_db()
    assert payment.status == Payment.STATUS_CREATED
    assert payment.user == customer
    assert payment.amount == Decimal("249.25")
    assert payment.currency == "INR"
    assert set(payment.bookings.values_list("pk", flat=True)) == {first.pk, second.pk}
    assert len(fake_gateway.calls) == 1
    assert fake_gateway.calls[0][:2] == ("create_order", 24925)


def test_cannot_pay_for_other_users_bookings(customer, other_customer, make_booking, fake_gateway):
    own = make_booking()
    other = make_booking(user=other_customer)
    with pytest.raises(PaymentError):
        create_order(customer, [own.pk, other.pk])
    assert not Payment.objects.exists()
    assert fake_gateway.calls == []


@pytest.mark.parametrize("state", ["expired", "confirmed", "completed", "cancelled", "refund_pending", "refunded"])
def test_cannot_pay_for_expired_or_confirmed_bookings(customer, make_booking, fake_gateway, state):
    booking = make_booking(state=state)
    with pytest.raises(PaymentError):
        create_order(customer, [booking.pk])
    assert not Payment.objects.exists()
    assert fake_gateway.calls == []


@pytest.mark.parametrize("expiry", [None, -1, 0])
def test_cannot_pay_for_past_due_hold(customer, make_booking, fake_gateway, now, expiry):
    booking = make_booking(hold_expires_at=None if expiry is None else now + timedelta(seconds=expiry))
    with pytest.raises(PaymentError):
        create_order(customer, [booking.pk])
    assert fake_gateway.calls == []


@pytest.mark.parametrize("booking_ids", [[], [999999], [True], [1.5], ["invalid"], "1", None, {}])
def test_order_rejects_invalid_booking_ids(customer, fake_gateway, booking_ids):
    with pytest.raises(PaymentError):
        create_order(customer, booking_ids)
    assert not Payment.objects.exists()
    assert fake_gateway.calls == []


def test_order_rejects_missing_or_duplicate_ids(customer, make_booking, fake_gateway):
    booking = make_booking()
    for ids in [[booking.pk, 999999], [booking.pk, booking.pk]]:
        with pytest.raises(PaymentError):
            create_order(customer, ids)
    assert fake_gateway.calls == []


@pytest.mark.parametrize("price", ["0.00", "-1.00"])
def test_order_rejects_nonpositive_amount(customer, make_booking, fake_gateway, price):
    booking = make_booking(price=price)
    with pytest.raises(PaymentError):
        create_order(customer, [booking.pk])
    assert fake_gateway.calls == []


def test_same_booking_set_reuses_created_order(customer, make_booking, fake_gateway):
    first, second = make_booking(), make_booking()
    original = create_order(customer, [first.pk, second.pk])

    repeated = create_order(customer, [second.pk, first.pk])

    assert repeated.pk == original.pk
    assert Payment.objects.count() == 1
    assert len(fake_gateway.calls) == 1


@pytest.mark.parametrize("status", ["created", "paid"])
@pytest.mark.parametrize("overlap", ["subset", "superset", "partial", "same"])
def test_overlapping_active_payment_rejects_new_order(
    customer, make_booking, fake_gateway, status, overlap,
):
    first, second, third = make_booking(), make_booking(), make_booking()
    existing = Payment.objects.create(user=customer, order_id="order_existing", amount="398", status=status)
    existing.bookings.set([first, second])
    requested = {
        "subset": [first.pk], "superset": [first.pk, second.pk, third.pk],
        "partial": [second.pk, third.pk], "same": [first.pk, second.pk],
    }[overlap]
    if status == "created" and overlap == "same":
        assert create_order(customer, requested).pk == existing.pk
    else:
        with pytest.raises(PaymentError):
            create_order(customer, requested)
    assert Payment.objects.count() == 1
    assert fake_gateway.calls == []
