import json
import logging

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import gateway, services


logger = logging.getLogger(__name__)


def _error(message, status=400):
    return JsonResponse({"success": False, "user_message": message}, status=status)


def _json_data(request):
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        return data
    except (ValueError, UnicodeDecodeError) as exc:
        raise services.PaymentError("Invalid payment data.") from exc


@require_POST
@login_required
def create_multiple_payment(request):
    try:
        data = _json_data(request)
        payment = services.create_order(request.user, data.get("booking_ids"))
    except services.PaymentError as exc:
        return _error(exc.user_message)
    except Exception:
        logger.exception("Could not create payment")
        return _error("Payment could not be started. Please try again.", status=500)
    return JsonResponse({
        "success": True,
        "order_id": payment.order_id,
        "amount_paise": int(payment.amount * 100),
        "currency": payment.currency,
        "key": settings.RAZORPAY_KEY_ID,
        "name": "Royal Barber",
        "description": f"Bookings {', '.join(map(str, data['booking_ids']))}",
    })


@require_POST
@login_required
def verify_payment(request, order_id):
    try:
        data = _json_data(request)
        payment_id = data.get("razorpay_payment_id")
        signature = data.get("razorpay_signature")
        if (
            not isinstance(payment_id, str) or not payment_id or len(payment_id) > 100
            or not isinstance(signature, str) or not signature or len(signature) > 255
            or data.get("razorpay_order_id", order_id) != order_id
        ):
            raise services.PaymentError("Invalid payment data.")
        services.confirm_payment(order_id, payment_id, signature, user=request.user)
    except services.PaymentError as exc:
        return _error(exc.user_message)
    except Exception:
        logger.exception("Could not verify payment", extra={"order_id": order_id})
        return _error("Payment verification failed. Please try again or contact us.", status=500)
    return JsonResponse({"success": True})


@csrf_exempt
@require_POST
def webhook(request):
    signature = request.headers.get("X-Razorpay-Signature", "")
    try:
        if not signature:
            raise gateway.SignatureError("Missing webhook signature")
        gateway.get_gateway().verify_webhook_signature(request.body, signature)
    except gateway.SignatureError:
        logger.warning("Rejected webhook signature")
        return _error("Invalid webhook signature.")
    except Exception:
        logger.exception("Could not verify webhook signature")
        return _error("Webhook could not be verified.", status=500)
    try:
        event = _json_data(request)
    except services.PaymentError as exc:
        return _error(exc.user_message)
    try:
        services.handle_webhook_event(event)
    except Exception:
        logger.exception("Could not process webhook")
        return _error("Webhook could not be processed. Please try again.", status=500)
    return JsonResponse({"success": True})
