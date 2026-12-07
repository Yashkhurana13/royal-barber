from django.conf import settings


def demo_mode(request):
    return {"DEMO_MODE": bool(settings.DEMO_MODE)}


def salon_details(request):
    """Contact details and opening days shared by the footer and assistant."""
    return {
        "salon_address": "Numaish Camp, Saharanpur",
        "salon_phone": "+91 9876XXXXXX",
        "salon_open_days": "Daily",
    }


def shop_hours(request):
    from datetime import time

    from booking.services import SLOT_END_HOUR, SLOT_START_HOUR

    return {
        "shop_opens_at": time(SLOT_START_HOUR),
        "shop_closes_at": time(SLOT_END_HOUR),
        "booking_hold_seconds": settings.BOOKING_HOLD_MINUTES * 60,
    }
