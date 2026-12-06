import logging
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from booking.models import Booking
from booking.state import IllegalTransition
from dashboard.templatetags.rb_format import inr
from payment import refunds
from payment.models import Payment

from .decorators import staff_required
from .forms import ServiceForm, StaffForm

logger = logging.getLogger(__name__)


@staff_required
def dashboard(request, *, service_form=None, staff_form=None):
    today = timezone.localdate()
    two_days_ago = today - timedelta(days=2)

    # Match the refund service: managers refund the booking price only when
    # a paid payment with a gateway payment ID exists, regardless of its age.
    paid_payments = (
        Payment.objects.filter(bookings=OuterRef('pk'), status=Payment.STATUS_PAID)
        .exclude(payment_id__isnull=True).exclude(payment_id='')
    )
    bookings = Booking.objects.select_related('user', 'service', 'staff__user').annotate(
        has_online_payment=Exists(paid_payments),
    )
    past_bookings = list(bookings.filter(date__gte=two_days_ago, date__lt=today).order_by('-date')[:15])
    todays_bookings = list(bookings.filter(date=today).order_by('slot'))
    upcoming_bookings = list(bookings.filter(date__gt=today).order_by('date'))

    service_form = service_form if service_form is not None else ServiceForm()
    staff_form = staff_form if staff_form is not None else StaffForm()
    for name, form in (('service', service_form), ('staff', staff_form)):
        form.auto_id = f'id_{name}_%s'
        for field in form:
            described_by = []
            if field.help_text:
                described_by.append(f'{field.auto_id}_helptext')
            if field.errors:
                field.field.widget.attrs['aria-invalid'] = 'true'
                described_by.append(f'{field.auto_id}_error')
            if described_by:
                field.field.widget.attrs['aria-describedby'] = ' '.join(described_by)

    sections = [
        ('today', 'Today', todays_bookings, 'No bookings today'),
        ('upcoming', 'Upcoming', upcoming_bookings, 'No upcoming bookings'),
        ('past', 'Past', past_bookings, 'No past bookings'),
    ]

    context = {
        'past_bookings': past_bookings,
        'todays_bookings': todays_bookings,
        'upcoming_bookings': upcoming_bookings,
        'service_form': service_form,
        'staff_form': staff_form,
        'booking_sections': [
            {'id': key, 'title': title, 'bookings': rows, 'empty_message': empty,
             'total': sum((booking.price for booking in rows), Decimal('0'))}
            for key, title, rows, empty in sections
        ],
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
        return dashboard(request, service_form=form)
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
        return dashboard(request, staff_form=form)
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
            messages.success(request, f"Booking cancelled. Refund of ₹{inr(result.amount)} initiated.")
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
