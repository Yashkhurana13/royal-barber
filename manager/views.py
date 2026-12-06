import logging
from datetime import timedelta

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from booking.models import Booking
from booking.state import IllegalTransition
from payment import refunds

from .decorators import staff_required
from .forms import ServiceForm, StaffForm

logger = logging.getLogger(__name__)


@staff_required
def dashboard(request):
    today = timezone.localdate()
    two_days_ago = today - timedelta(days=2)

    past_bookings = Booking.objects.filter(date__gte=two_days_ago, date__lt=today).order_by('-date')[:15]
    todays_bookings = Booking.objects.filter(date=today).order_by('slot')
    upcoming_bookings = Booking.objects.filter(date__gt=today).order_by('date')

    service_form = ServiceForm()
    staff_form = StaffForm()

    context = {
        'past_bookings': past_bookings,
        'todays_bookings': todays_bookings,
        'upcoming_bookings': upcoming_bookings,
        'service_form': service_form,
        'staff_form': staff_form,
    }
    return render(request, 'admin.html', context)


@staff_required
@require_POST
def add_service(request):
    form = ServiceForm(request.POST, request.FILES)
    if form.is_valid():
        form.save()
        messages.success(request, 'Service added successfully!')
    else:
        messages.error(request, 'Error adding service.')
    return redirect('dashboard')


@staff_required
@require_POST
def add_staff(request):
    form = StaffForm(request.POST)
    if form.is_valid():
        form.save()
        messages.success(request, 'Staff added successfully!')
    else:
        messages.error(request, 'Error adding staff.')
    return redirect('dashboard')


@staff_required
@require_POST
def cancel_booking(request, booking_id):
    booking = get_object_or_404(Booking, id=booking_id)
    try:
        result = refunds.cancel_booking(booking, by_manager=True)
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
    return redirect("dashboard")


@staff_required
@require_POST
def complete_booking(request, booking_id):
    booking = get_object_or_404(Booking, id=booking_id)
    try:
        refunds.complete_booking(booking)
    except refunds.CancelNotAllowed as exc:
        messages.error(request, str(exc))
    except IllegalTransition:
        logger.warning("Booking completion not allowed", extra={"booking_id": booking.pk})
        messages.error(request, "This booking is already finalized and cannot be changed.")
    else:
        messages.success(request, "Booking marked as completed.")
    return redirect("dashboard")
