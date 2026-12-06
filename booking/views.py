from datetime import datetime, timedelta, time
from urllib.parse import urlencode

from django.contrib import messages
from django.db.models import F, Sum
from django.http import JsonResponse, HttpResponseBadRequest
from django.shortcuts import render, redirect, get_object_or_404
from django.utils.timezone import localtime
from django.views.decorators.http import require_POST

from dashboard.models import Service
from . import services
from .auth import ajax_login_required
from .models import CartItem


@require_POST
@ajax_login_required
def add_to_cart(request, service_id):
    service = get_object_or_404(Service, id=service_id)
    item, created = CartItem.objects.get_or_create(user=request.user, service=service)
    if created:
        item.quantity = 1
        item.save()
        status, message = "added", f"{service.name} added to cart."
    else:
        if item.quantity != 1:
            item.quantity = 1
            item.save()
        status, message = "exists", f"{service.name} is already in cart."

    agg = CartItem.objects.filter(user=request.user).aggregate(n=Sum("quantity"))
    count = agg["n"] or 0
    return JsonResponse({"success": True, "status": status, "message": message, "cart_count": count})




@ajax_login_required
def update_cart_item(request, item_id):
    if request.method != "POST":
        return HttpResponseBadRequest("Invalid method")
    item = get_object_or_404(CartItem, id=item_id, user=request.user)
    try:
        qty = int(request.POST.get("quantity", "1"))
    except ValueError:
        qty = 1
    item.quantity = max(1, qty)
    item.save()
    return redirect("view_cart")





@ajax_login_required
def view_cart(request):
    cart_items = list(CartItem.objects.filter(user=request.user).select_related("service"))
    for item in cart_items:
        item.line_total = item.service.price * item.quantity
    today = localtime().date()
    dates = [today + timedelta(days=i) for i in range(services.DAYS_TO_SHOW)]
    raw_date = request.GET.get("date")
    try:
        selected_date = datetime.strptime(raw_date, "%Y-%m-%d").date() if raw_date else today
    except ValueError:
        selected_date = today
    if selected_date not in dates:
        selected_date = today
    selected = selected_date.isoformat()
    if raw_date and raw_date != selected:
        return redirect(f"{request.path}?{urlencode({'date': selected})}")
    duration = services.cart_combined_duration(cart_items)
    slots = services.available_start_times(selected_date, duration)
    seats = services.capacity()
    remaining_by_time = {slot["time"]: slot["remaining"] for slot in slots}
    cutoff = (localtime() + timedelta(minutes=services.BOOKING_LEAD_MINUTES)).replace(tzinfo=None)
    closing = datetime.combine(selected_date, time(services.SLOT_END_HOUR))
    chair_slots = []
    # Keep the available-only contract; full slots belong only to the display board.
    if cart_items and duration > timedelta() and seats > 0:
        for start in services.iter_slot_times():
            begins = datetime.combine(selected_date, start)
            if begins < cutoff or begins + duration > closing:
                continue
            remaining = remaining_by_time.get(start, 0)
            chair_slots.append({
                "time": start, "remaining": remaining, "capacity": seats,
                "chairs": [index < seats - remaining for index in range(seats)],
            })
    return render(request, "cart.html", {
        "cart_items": cart_items,
        "total": sum(item.line_total for item in cart_items),
        "dates": dates,
        "selected_date": selected,
        "slot_status": slots,
        "chair_slots": chair_slots,
    })


@ajax_login_required
def slots_api(request):
    date_str = request.GET.get("date")
    if not date_str:
        return JsonResponse({"slots": [], "mode": "none"})
    try:
        day = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return JsonResponse({"slots": [], "error": "Invalid date."}, status=400)
    items = CartItem.objects.filter(user=request.user).select_related("service")
    slots = services.available_start_times(day, services.cart_combined_duration(items))
    return JsonResponse({"mode": "status", "slots": [
        {"time": slot["time"].strftime("%H:%M"), "label": slot["time"].strftime("%I:%M %p"),
         "available": True, "remaining": slot["remaining"]}
        for slot in slots
    ]})


@require_POST
@ajax_login_required
def confirm_booking(request):
    try:
        day = datetime.strptime(request.POST.get("date", ""), "%Y-%m-%d").date()
        start = time.fromisoformat(request.POST.get("slot", ""))
    except ValueError:
        return JsonResponse({"success": False, "error": "Invalid date or slot."}, status=400)
    try:
        bookings = services.hold_slots(request.user, day, start)
    except services.SlotUnavailable:
        return JsonResponse({"success": False, "error": "Selected time is unavailable. Please choose another slot."}, status=409)
    return JsonResponse({
        "success": True,
        "booking_ids": [booking.pk for booking in bookings],
        "hold_expires_at": bookings[0].hold_expires_at.isoformat(),
    })


def is_ajax(request):
    return request.headers.get("x-requested-with") == "XMLHttpRequest"

def cart_total_for(user):
    total = (
        CartItem.objects
        .filter(user=user)
        .aggregate(sum=Sum(F("quantity") * F("service__price")))  
        .get("sum") or 0
    )
    return total




@ajax_login_required
@require_POST
def remove_from_cart(request, item_id):
    try:
        item = get_object_or_404(CartItem, id=item_id, user=request.user)
        item.delete()

        if is_ajax(request):
            total = cart_total_for(request.user)
            return JsonResponse({
                "status": "success",
                "message": "Item removed from cart.",
                "total": total
            }, status=200)

        messages.success(request, "Item removed from cart.")
        return redirect("view_cart")

    except CartItem.DoesNotExist:
        if is_ajax(request):
            return JsonResponse({"status": "error", "message": "Item not found."}, status=404)
        messages.error(request, "Item not found.")
        return redirect("view_cart")

    except Exception:
        if is_ajax(request):
            return JsonResponse({"status": "error", "message": "Could not remove item."}, status=400)
        messages.error(request, "Could not remove item.")
        return redirect("view_cart")

