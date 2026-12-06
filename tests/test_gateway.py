import hashlib
import hmac
import json

import pytest
import razorpay
from django.test import override_settings

from payment.gateway import GatewayError, SignatureError, get_gateway


@pytest.fixture
def gateway():
    with override_settings(
        RAZORPAY_KEY_ID="rzp_test_dummy", RAZORPAY_KEY_SECRET="test-secret",
        RAZORPAY_WEBHOOK_SECRET="webhook-secret",
    ):
        yield get_gateway()


def test_orders_and_refunds_send_paise_to_razorpay(gateway, monkeypatch):
    requests = []

    def request(method, path, data, **kwargs):
        requests.append((method, path, data))
        if path == "/v1/orders":
            return {"id": "order_test_1", **json.loads(data)}
        return {"id": "rfnd_test_1", "status": "processed"}

    monkeypatch.setattr(gateway.client, "request", request)
    assert gateway.create_order(19900, "booking-1")["amount"] == 19900
    assert gateway.refund("pay_test_1", 19900)["id"] == "rfnd_test_1"
    assert requests == [
        ("post", "/v1/orders", json.dumps({
            "amount": 19900, "currency": "INR", "receipt": "booking-1", "payment_capture": 1,
        })),
        ("post", "/v1/payments/pay_test_1/refund", json.dumps({"amount": 19900})),
    ]


@pytest.mark.parametrize("operation", ["order", "refund"])
@pytest.mark.parametrize("error", [razorpay.errors.BadRequestError, ConnectionError])
def test_provider_failures_become_gateway_errors(gateway, monkeypatch, operation, error):
    def fail(*args, **kwargs):
        raise error("provider detail")

    monkeypatch.setattr(gateway.client, "request", fail)
    with pytest.raises(GatewayError) as caught:
        if operation == "order":
            gateway.create_order(19900, "booking-1")
        else:
            gateway.refund("pay_test_1", 19900)
    assert isinstance(caught.value.__cause__, error)


def test_payment_signature_is_verified(gateway):
    signature = hmac.new(b"test-secret", b"order_test_1|pay_test_1", hashlib.sha256).hexdigest()
    assert gateway.verify_payment_signature("order_test_1", "pay_test_1", signature) is None
    with pytest.raises(SignatureError):
        gateway.verify_payment_signature("order_other", "pay_test_1", signature)


def test_webhook_signature_uses_exact_body_and_separate_secret(gateway):
    body = '{"event": "payment.captured", "note": "₹199"}'.encode()
    signature = hmac.new(b"webhook-secret", body, hashlib.sha256).hexdigest()
    assert gateway.verify_webhook_signature(body, signature) is None
    with pytest.raises(SignatureError):
        gateway.verify_webhook_signature(body + b" ", signature)


def test_unconfigured_webhook_secret_is_rejected(gateway):
    body = b'{}'
    signature = hmac.new(b"", body, hashlib.sha256).hexdigest()
    with override_settings(RAZORPAY_WEBHOOK_SECRET=""), pytest.raises(SignatureError):
        gateway.verify_webhook_signature(body, signature)


@pytest.mark.parametrize("signature", ["invalid", "é"])
def test_invalid_signatures_raise_signature_error(gateway, signature):
    with pytest.raises(SignatureError):
        gateway.verify_payment_signature("order_test_1", "pay_test_1", signature)
    with pytest.raises(SignatureError):
        gateway.verify_webhook_signature(b"{}", signature)


def test_unconfigured_payment_secret_is_rejected():
    signature = hmac.new(b"", b"order_test_1|pay_test_1", hashlib.sha256).hexdigest()
    with override_settings(RAZORPAY_KEY_SECRET=""), pytest.raises(SignatureError):
        get_gateway().verify_payment_signature("order_test_1", "pay_test_1", signature)
