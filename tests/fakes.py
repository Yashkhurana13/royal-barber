from itertools import count

from payment.gateway import GatewayError, SignatureError


class FakeGateway:
    def __init__(self):
        self.calls = []
        self.fail_refund = False
        self.bad_signature = False
        self.payment_entity = None
        self.refund_idempotency_keys = []
        self.refund_notes = []
        self.refunds = {}
        self._order_details = {}
        self._payment_orders = {}
        self._orders = count(1)
        self._refunds = count(1)

    def create_order(self, amount_paise: int, receipt: str) -> dict:
        self.calls.append(("create_order", amount_paise, receipt))
        order = {
            "id": f"order_test_{next(self._orders)}", "amount": amount_paise,
            "currency": "INR", "receipt": receipt, "status": "created",
        }
        self._order_details[order["id"]] = order
        return order

    def verify_payment_signature(self, order_id: str, payment_id: str, signature: str) -> None:
        self.calls.append(("verify_payment_signature", order_id, payment_id, signature))
        if self.bad_signature:
            raise SignatureError("Invalid payment signature.")
        self._payment_orders[payment_id] = order_id

    def fetch_payment(self, payment_id: str) -> dict:
        self.calls.append(("fetch_payment", payment_id))
        if self.payment_entity is not None:
            return self.payment_entity.copy()
        order_id = self._payment_orders[payment_id]
        order = self._order_details[order_id]
        return {
            "id": payment_id, "order_id": order_id, "amount": order["amount"],
            "currency": order["currency"], "status": "captured",
        }

    def verify_webhook_signature(self, body: bytes, signature: str) -> None:
        self.calls.append(("verify_webhook_signature", body, signature))
        if self.bad_signature:
            raise SignatureError("Invalid webhook signature.")

    def refund(
        self, payment_id: str, amount_paise: int, idempotency_key: str = "", notes: dict | None = None,
    ) -> dict:
        self.calls.append(("refund", payment_id, amount_paise))
        self.refund_idempotency_keys.append(idempotency_key)
        self.refund_notes.append(notes.copy() if notes is not None else None)
        if self.fail_refund:
            raise GatewayError("Could not refund payment.")
        if idempotency_key and idempotency_key in self.refunds:
            return self.refunds[idempotency_key].copy()
        refund = {"id": f"rfnd_test_{next(self._refunds)}", "status": "processed"}
        self.refunds[idempotency_key or refund["id"]] = refund
        return refund.copy()
