"""Booking cancellation and refund operations."""
from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

from django.db import transaction

from booking.models import Booking
from booking.policy import can_customer_cancel
from booking.state import BookingState, transition

from . import gateway
from .models import Payment


class CancelNotAllowed(Exception):
    pass


class RefundFailed(Exception):
    pass


@dataclass
class CancelResult:
    refund_issued: bool
    amount: Decimal


def cancel_booking(booking, *, by_manager: bool, now=None) -> CancelResult:
    # Commit the key separately so a failed gateway call cannot roll it back.
    with transaction.atomic(durable=True):
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if booking.state != BookingState.CONFIRMED or (
            not by_manager and not can_customer_cancel(booking, now=now)
        ):
            raise CancelNotAllowed("Booking is not eligible for cancellation.")
        payment = (
            booking.payments.filter(status=Payment.STATUS_PAID)
            .exclude(payment_id__isnull=True).exclude(payment_id="")
            .order_by("-created_at", "-pk").first()
        )
        if payment is None:
            transition(booking, BookingState.CANCELLED)
            return CancelResult(refund_issued=False, amount=Decimal("0.00"))
        if not booking.refund_idempotency_key:
            booking.refund_idempotency_key = uuid4().hex
            booking.save(update_fields=["refund_idempotency_key"])

    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if booking.state != BookingState.CONFIRMED or (
            not by_manager and not can_customer_cancel(booking, now=now)
        ):
            raise CancelNotAllowed("Booking is not eligible for cancellation.")
        transition(booking, BookingState.CANCELLED)

        try:
            refund = gateway.get_gateway().refund(
                payment.payment_id, int(booking.price * 100), booking.refund_idempotency_key,
                notes={"idempotency_key": booking.refund_idempotency_key, "booking_id": booking.pk},
            )
        except gateway.GatewayError as exc:
            raise RefundFailed("Could not initiate booking refund.") from exc
        booking.refund_id = refund["id"]
        booking.refund_amount = booking.price
        transition(booking, BookingState.REFUND_PENDING, save=False)
        booking.save(update_fields=["state", "refund_id", "refund_amount"])
        if refund.get("status") == "processed":
            transition(booking, BookingState.REFUNDED)
        return CancelResult(refund_issued=True, amount=booking.price)


def complete_booking(booking) -> None:
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if booking.state == BookingState.CONFIRMED and booking.refund_idempotency_key:
            raise CancelNotAllowed(
                "A refund for this booking is in progress. Retry the cancellation to finish it."
            )
        transition(booking, BookingState.COMPLETED)
