import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from booking.models import Booking
from booking.policy import can_customer_cancel
from booking.state import BookingState
from payment import refunds
from payment.models import Payment

logger = logging.getLogger(__name__)


@login_required
def my_bookings(request):
    refundable_payments = (Payment.objects.filter(bookings=OuterRef("pk"), status=Payment.STATUS_PAID)
                           .exclude(payment_id__isnull=True).exclude(payment_id=""))
    bookings = (Booking.objects.filter(user=request.user)
                .annotate(has_refundable_payment=Exists(refundable_payments))
                .select_related("service", "staff").order_by("date", "slot"))
    now = timezone.localtime()
    active, past = [], []
    for booking in bookings:
        price = f"{booking.price:.2f}".removesuffix(".00")
        context = {
            "obj": booking,
            "price": price,
            "can_cancel": can_customer_cancel(booking, now=now),
            "can_pay": (booking.state == BookingState.HELD
                        and booking.hold_expires_at is not None and booking.hold_expires_at > now),
            "refund_text": (
                f"You'll get a full refund of ₹{price} to your original payment method."
                if booking.has_refundable_payment else
                "You won't receive a refund because no online payment was found for this booking."
            ),
        }
        if booking.state in (BookingState.HELD, BookingState.CONFIRMED):
            active.append(context)
        else:
            past.append(context)
    return render(request, "my_booking.html", {
        "active_bookings": active,
        "past_bookings": past,
        "booking_sections": [("Active", active), ("Past", past)],
    })


@login_required
@require_POST
def cancel_booking(request, booking_id):
    booking = get_object_or_404(Booking, pk=booking_id, user=request.user)
    try:
        result = refunds.cancel_booking(booking, by_manager=False)
    except refunds.CancelNotAllowed:
        logger.warning("Booking cancellation not allowed", extra={"booking_id": booking.pk})
        messages.error(request, "This booking can no longer be cancelled online.")
    except refunds.RefundFailed:
        logger.exception("Could not initiate booking refund", extra={"booking_id": booking.pk})
        messages.error(request, "Refund could not be started. Please try again or contact us.")
    else:
        if result.refund_issued:
            messages.success(request, f"Booking cancelled. Refund of ₹{result.amount} initiated.")
        else:
            messages.success(request, "Booking cancelled (no online payment found).")
    return redirect("my_bookings")
