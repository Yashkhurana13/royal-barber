from itertools import count

from payment.gateway import GatewayError, SignatureError


class FakeGateway:
    def __init__(self):
        self.calls = []
        self.fail_refund = False
        self.bad_signature = False
        self._orders = count(1)
        self._refunds = count(1)

    def create_order(self, amount_paise: int, receipt: str) -> dict:
        self.calls.append(("create_order", amount_paise, receipt))
        return {
            "id": f"order_test_{next(self._orders)}", "amount": amount_paise,
            "currency": "INR", "receipt": receipt, "status": "created",
        }

    def verify_payment_signature(self, order_id: str, payment_id: str, signature: str) -> None:
        self.calls.append(("verify_payment_signature", order_id, payment_id, signature))
        if self.bad_signature:
            raise SignatureError("Invalid payment signature.")

    def verify_webhook_signature(self, body: bytes, signature: str) -> None:
        self.calls.append(("verify_webhook_signature", body, signature))
        if self.bad_signature:
            raise SignatureError("Invalid webhook signature.")

    def refund(self, payment_id: str, amount_paise: int) -> dict:
        self.calls.append(("refund", payment_id, amount_paise))
        if self.fail_refund:
            raise GatewayError("Could not refund payment.")
        return {"id": f"rfnd_test_{next(self._refunds)}", "status": "processed"}
