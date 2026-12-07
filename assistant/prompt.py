from booking import policy
from dashboard import context_processors
from dashboard.models import Service
from dashboard.templatetags.rb_format import duration, inr, rb_time


SALON_PROMPT = """
You are the assistant for Royal Barber Salon.
Salon details:
- Opening hours: {salon_open_days} · {opens_at}–{closes_at}.
- Address: {salon_address}. Parking is available.
- Phone: {salon_phone}.
- To book, contact us or log in, add a service to your cart, select a date and time slot, and pay.
- You can cancel a confirmed booking only more than {cancellation_hours} hours before the appointment starts. Cancellation is not allowed exactly {cancellation_hours} hours before the appointment or later. Go to My Bookings and select Cancel to initiate your refund.
- Home services are not available.
- Walk-ins are welcome, but customers with bookings have priority.
Rules:
- If the question is not related to the salon, reply: "Please ask only salon-related questions."
- If the question is related to the salon but the answer is not in these details or the service list, reply: "Please contact us directly at {salon_phone} for details."
Quote service prices and durations exactly as listed. Do not guess or change them.
"""


def build_prompt(user_message: str) -> str:
    hours = context_processors.shop_hours(None)
    salon_prompt = SALON_PROMPT.format(
        **context_processors.salon_details(None),
        opens_at=rb_time(hours["shop_opens_at"]),
        closes_at=rb_time(hours["shop_closes_at"]),
        cancellation_hours=policy.CUSTOMER_CANCELLATION_HOURS,
    )
    services = "\n".join(
        f"- {service.name}: ₹{inr(service.price)}, {duration(service.duration)}"
        for service in Service.objects.order_by("pk")
    )
    return f"{salon_prompt}\nServices:\n{services}\nUser: {user_message}"
