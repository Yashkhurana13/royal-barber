
"""Server-priced orders and payment state changes."""
import logging
from decimal import Decimal
from uuid import uuid4

from django.db import connection, transaction
from django.db.models import F, Q
from django.utils import timezone

from booking.models import Booking, Staff
from booking.services import DEFAULT_DURATION, active_bookings, capacity
from booking.state import BookingState, transition

from . import gateway
from .models import Payment


logger = logging.getLogger(__name__)
EXPIRED_HOLD_MESSAGE = "Your hold expired, so we refunded your payment. Please book again."
UNAVAILABLE_BOOKINGS_MESSAGE = "These bookings cannot be confirmed, so we refunded your payment. Please book again."
VERIFICATION_FAILED_MESSAGE = "Payment verification failed. Please try again or contact us."


class PaymentError(Exception):
    def __init__(self, user_message: str):
        self.user_message = user_message
        super().__init__(user_message)


def create_order(user, booking_ids: list[int]) -> Payment:
    if not isinstance(booking_ids, list) or not booking_ids or any(
        type(pk) is not int or pk <= 0 for pk in booking_ids
    ):
        raise PaymentError("Invalid booking data. Please choose your bookings again.")
    with transaction.atomic():
        bookings = list(Booking.objects.filter(pk__in=booking_ids).order_by("pk").select_for_update())
        now = timezone.now()
        if not bookings or len(bookings) != len(booking_ids) or any(
            booking.user_id != user.pk or booking.state != BookingState.HELD
            or booking.hold_expires_at is None or booking.hold_expires_at <= now
            for booking in bookings
        ):
            raise PaymentError("Please choose your own unexpired bookings and try again.")
        existing = list(Payment.objects.filter(
            bookings__in=bookings, status__in=[Payment.STATUS_CREATED, Payment.STATUS_PAID],
        ).distinct().prefetch_related("bookings"))
        if existing:
            if (
                len(existing) == 1 and existing[0].status == Payment.STATUS_CREATED
                and existing[0].user_id == user.pk
                and {booking.pk for booking in existing[0].bookings.all()} == set(booking_ids)
            ):
                return existing[0]
            raise PaymentError("These bookings already have a payment. Please use the existing order.")
        amount = sum((booking.price for booking in bookings), Decimal("0.00"))
        if amount <= 0:
            raise PaymentError("Invalid booking amount. Please contact us.")
        try:
            order = gateway.get_gateway().create_order(int(amount * 100), f"booking-{uuid4().hex}")
        except gateway.GatewayError as exc:
            logger.exception("Could not create payment order")
            raise PaymentError("Payment could not be started. Please try again.") from exc
        payment = Payment.objects.create(
            user=user, order_id=order["id"], amount=amount,
            currency="INR", status=Payment.STATUS_CREATED,
        )
        payment.bookings.set(bookings)
        return payment


def _slots_still_free(bookings, now):
    """Recheck exact intervals: an unswept hold no longer reserves capacity."""
    others = active_bookings(now).filter(date__in={b.date for b in bookings}).exclude(
        pk__in=[b.pk for b in bookings],
    ).select_related("service")
    intervals = [
        (b, b.scheduled_datetime(), b.scheduled_datetime() + (b.service.duration or DEFAULT_DURATION))
        for b in [*others, *bookings]
    ]
    seats = capacity()
    for booking, start, end in intervals[-len(bookings):]:
        overlaps = [
            (other, other_start, other_end) for other, other_start, other_end in intervals
            if other.pk != booking.pk and start < other_end and other_start < end
        ]
        if booking.staff_id and any(other.staff_id == booking.staff_id for other, _, _ in overlaps):
            return False
        # Check each occupancy change, allowing adjacent appointments to meet.
        for instant in [start, *(other_start for _, other_start, _ in overlaps if other_start > start)]:
            if sum(other_start <= instant < other_end for _, other_start, other_end in overlaps) >= seats:
                return False
    return True


def _lock_payment(order_id):
    if connection.vendor == "sqlite":
        # SQLite ignores row locks. Take its writer lock before reads or refunds.
        Payment.objects.filter(order_id=order_id).update(status=F("status"))
    # Share the allocator's staff locks before locking bookings.
    list(Staff.objects.order_by("pk").select_for_update().values_list("pk", flat=True))
    try:
        return Payment.objects.select_for_update().get(order_id=order_id)
    except Payment.DoesNotExist as exc:
        raise PaymentError("Payment record not found.") from exc


def _check_capture(payment, payment_id, entity, *, browser):
    if (
        not isinstance(entity, dict) or entity.get("id") != payment_id
        or entity.get("order_id") != payment.order_id
        or type(entity.get("amount")) is not int or entity["amount"] != int(payment.amount * 100)
        or entity.get("currency") != "INR"
    ):
        raise PaymentError(VERIFICATION_FAILED_MESSAGE)
    if browser and entity.get("status") == "authorized":
        raise PaymentError("Payment received and being processed. Your booking will be confirmed shortly.")
    if entity.get("status") != "captured":
        raise PaymentError(VERIFICATION_FAILED_MESSAGE)


def confirm_payment(
    order_id: str, payment_id: str, signature: str | None, *, user=None, payment_entity=None,
) -> Payment:
    with transaction.atomic(durable=True):
        payment = _lock_payment(order_id)
        if user is not None and payment.user_id != user.pk:
            raise PaymentError("Payment record not found.")
        if signature is not None:
            try:
                gateway.get_gateway().verify_payment_signature(order_id, payment_id, signature)
                payment_entity = gateway.get_gateway().fetch_payment(payment_id)
            except gateway.GatewayError as exc:
                logger.exception("Could not verify payment signature", extra={"order_id": order_id})
                raise PaymentError(VERIFICATION_FAILED_MESSAGE) from exc
        if signature is not None or payment_entity is not None:
            _check_capture(payment, payment_id, payment_entity, browser=signature is not None)
        if payment.payment_id and payment.payment_id != payment_id:
            raise PaymentError("Payment details do not match this order.")
        bookings = list(payment.bookings.select_for_update(of=("self",)).select_related("service").order_by("pk"))
        if payment.status == Payment.STATUS_REFUNDED:
            if any(booking.state in {BookingState.HELD, BookingState.EXPIRED} for booking in bookings):
                raise PaymentError(EXPIRED_HOLD_MESSAGE)
            return payment
        if payment.status in {Payment.STATUS_PAID, Payment.STATUS_REFUND_PENDING}:
            return payment

        unavailable = not bookings or any(
            booking.state not in {BookingState.HELD, BookingState.EXPIRED} for booking in bookings
        )
        now = timezone.now()
        hold_expired = any(
            booking.state == BookingState.EXPIRED or booking.scheduled_datetime() <= now
            for booking in bookings
        )
        past_due = any(
            booking.hold_expires_at is None or booking.hold_expires_at <= now for booking in bookings
        )
        if not unavailable and not hold_expired and past_due:
            hold_expired = not _slots_still_free(bookings, now)
        payment.payment_id = payment_id
        payment.signature = signature
        if not unavailable and not hold_expired and not payment.refund_idempotency_key:
            for booking in bookings:
                transition(booking, BookingState.CONFIRMED)
            payment.status = Payment.STATUS_PAID
            payment.save(update_fields=["payment_id", "signature", "status", "updated_at"])
            return payment
        if not payment.refund_idempotency_key:
            payment.refund_idempotency_key = uuid4().hex
        # Record the capture and commit the key before attempting its refund.
        payment.save(update_fields=["payment_id", "signature", "refund_idempotency_key", "updated_at"])

    with transaction.atomic():
        payment = _lock_payment(order_id)
        if payment.status not in {Payment.STATUS_PAID, Payment.STATUS_REFUND_PENDING, Payment.STATUS_REFUNDED}:
            try:
                refund = gateway.get_gateway().refund(
                    payment_id, int(payment.amount * 100), payment.refund_idempotency_key,
                    notes={"idempotency_key": payment.refund_idempotency_key, "payment_id": payment.pk},
                )
            except gateway.GatewayError as exc:
                logger.exception("Could not refund unconfirmable payment", extra={"order_id": order_id})
                raise PaymentError("Payment could not be refunded. Please try again or contact us.") from exc
            payment.status = (
                Payment.STATUS_REFUNDED if refund.get("status") == "processed" else Payment.STATUS_REFUND_PENDING
            )
            payment.refund_id = refund["id"]
            payment.refund_amount = payment.amount
            payment.save(update_fields=["status", "refund_id", "refund_amount", "updated_at"])
    # Raising outside atomic preserves the refund before reporting it.
    raise PaymentError(UNAVAILABLE_BOOKINGS_MESSAGE if unavailable else EXPIRED_HOLD_MESSAGE)


def handle_webhook_event(event: dict) -> None:
    event_type = event.get("event")
    if event_type not in {"payment.captured", "refund.processed"}:
        return
    kind = "payment" if event_type == "payment.captured" else "refund"
    try:
        entity = event["payload"][kind]["entity"]
        entity_id = entity["id"]
        order_id = entity["order_id"] if kind == "payment" else None
        if not isinstance(entity_id, str) or not entity_id or (kind == "payment" and not isinstance(order_id, str)):
            raise ValueError("Missing webhook identifiers")
    except (KeyError, TypeError, ValueError) as exc:
        raise PaymentError("Invalid webhook data.") from exc
    if kind == "payment":
        try:
            confirm_payment(order_id, entity_id, signature=None, payment_entity=entity)
        except PaymentError as exc:
            # The refund is already durable; acknowledge this capture and its retries.
            if exc.user_message not in {EXPIRED_HOLD_MESSAGE, UNAVAILABLE_BOOKINGS_MESSAGE}:
                raise
        return

    with transaction.atomic():
        booking_match = Q(refund_id=entity_id)
        payment_match = Q(refund_id=entity_id)
        refund_key = None
        if not Booking.objects.filter(booking_match).exists() and not Payment.objects.filter(payment_match).exists():
            notes = entity.get("notes")
            refund_key = notes.get("idempotency_key") if isinstance(notes, dict) else None
            if not isinstance(refund_key, str) or not refund_key:
                return
            booking_match = Q(refund_idempotency_key=refund_key)
            payment_match = Q(refund_idempotency_key=refund_key)
        payment_ids = Payment.objects.filter(bookings__in=Booking.objects.filter(booking_match)).values("pk")
        payments = list(Payment.objects.filter(
            Q(pk__in=payment_ids) | payment_match,
        ).order_by("pk").select_for_update())
        bookings = list(Booking.objects.filter(booking_match).order_by("pk").select_for_update())
        refund_amount = None
        if refund_key and (bookings or payments):
            if type(entity.get("amount")) is not int or entity["amount"] <= 0:
                raise PaymentError("Invalid webhook data.")
            refund_amount = Decimal(entity["amount"]) / 100
        for booking in bookings:
            if refund_key and booking.state == BookingState.CONFIRMED:
                booking.refund_id = entity_id
                booking.refund_amount = refund_amount
                transition(booking, BookingState.CANCELLED, save=False)
                transition(booking, BookingState.REFUND_PENDING, save=False)
                booking.save(update_fields=["state", "refund_id", "refund_amount"])
            if booking.state == BookingState.REFUND_PENDING:
                transition(booking, BookingState.REFUNDED)
        for payment in payments:
            if refund_key and payment.refund_idempotency_key == refund_key:
                payment.refund_id = entity_id
                payment.refund_amount = refund_amount
                payment.status = Payment.STATUS_REFUNDED
                payment.save(update_fields=["refund_id", "refund_amount", "status", "updated_at"])
            elif (
                payment.refund_id == entity_id and payment.status == Payment.STATUS_REFUND_PENDING
            ) or (
                payment.status != Payment.STATUS_REFUNDED and not payment.refund_id and payment.bookings.exists()
                and not payment.bookings.exclude(state=BookingState.REFUNDED).exists()
            ):
                payment.status = Payment.STATUS_REFUNDED
                payment.save(update_fields=["status", "updated_at"])
