"""The Razorpay boundary; callers handle these errors without SDK dependencies."""
import hashlib
import hmac

import razorpay
from django.conf import settings


class GatewayError(Exception):
    pass


class SignatureError(GatewayError):
    pass


class RazorpayGateway:
    def __init__(self):
        self.client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))

    def create_order(self, amount_paise: int, receipt: str) -> dict:
        try:
            return self.client.order.create({
                "amount": amount_paise,
                "currency": "INR",
                "receipt": receipt,
                "payment_capture": 1,
            })
        except Exception as exc:
            raise GatewayError("Could not create payment order.") from exc

    def verify_payment_signature(self, order_id: str, payment_id: str, signature: str) -> None:
        if not self.client.auth[1] or not signature.isascii():
            raise SignatureError("Invalid payment signature.")
        try:
            self.client.utility.verify_payment_signature({
                "razorpay_order_id": order_id,
                "razorpay_payment_id": payment_id,
                "razorpay_signature": signature,
            })
        except razorpay.errors.SignatureVerificationError as exc:
            raise SignatureError("Invalid payment signature.") from exc

    def verify_webhook_signature(self, body: bytes, signature: str) -> None:
        secret = settings.RAZORPAY_WEBHOOK_SECRET
        if not secret:
            raise SignatureError("Webhook signing secret is not configured.")
        # Hash the exact bytes received, before any JSON decoding or normalization.
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if not signature.isascii() or not hmac.compare_digest(expected, signature):
            raise SignatureError("Invalid webhook signature.")

    def fetch_payment(self, payment_id: str) -> dict:
        try:
            return self.client.payment.fetch(payment_id)
        except Exception as exc:
            raise GatewayError("Could not fetch payment.") from exc

    def refund(
        self, payment_id: str, amount_paise: int, idempotency_key: str = "", notes: dict | None = None,
    ) -> dict:
        body = {"amount": amount_paise}
        if notes is not None:
            body["notes"] = notes
        try:
            return self.client.payment.refund(
                payment_id, body,
                headers={"X-Refund-Idempotency": idempotency_key},
            )
        except Exception as exc:
            raise GatewayError("Could not refund payment.") from exc


def get_gateway() -> RazorpayGateway:
    return RazorpayGateway()
