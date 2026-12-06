from django.conf import settings


def demo_mode(request):
    return {"DEMO_MODE": bool(settings.DEMO_MODE)}


def shop_hours(request):
    from datetime import time

    from booking.services import SLOT_END_HOUR, SLOT_START_HOUR

    return {
        "shop_opens_at": time(SLOT_START_HOUR),
        "shop_closes_at": time(SLOT_END_HOUR),
        "booking_hold_seconds": settings.BOOKING_HOLD_MINUTES * 60,
    }
