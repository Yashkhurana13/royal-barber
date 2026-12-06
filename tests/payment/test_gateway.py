import json

import pytest

from payment.gateway import GatewayError, RazorpayGateway


def test_refund_idempotency_header_reaches_sdk_request(monkeypatch):
    gateway = RazorpayGateway()
    requests = []

    def request(method, path, **options):
        requests.append((method, path, options))
        return {"id": "rfnd_test", "status": "processed"}

    monkeypatch.setattr(gateway.client, "request", request)
    assert gateway.refund("pay_test", 19900, "refund-key")["id"] == "rfnd_test"
    method, path, options = requests[0]
    assert method == "post"
    assert path == "/v1/payments/pay_test/refund"
    assert json.loads(options["data"]) == {"amount": 19900}
    assert options["headers"]["X-Refund-Idempotency"] == "refund-key"


def test_refund_notes_reach_sdk_request(monkeypatch):
    gateway = RazorpayGateway()
    requests = []

    def request(method, path, **options):
        requests.append(options)
        return {"id": "rfnd_test", "status": "processed"}

    monkeypatch.setattr(gateway.client, "request", request)
    notes = {"idempotency_key": "refund-key", "booking_id": 123}
    gateway.refund("pay_test", 19900, "refund-key", notes=notes)

    assert json.loads(requests[0]["data"]) == {"amount": 19900, "notes": notes}


def test_fetch_payment_uses_sdk_and_wraps_errors(monkeypatch):
    gateway = RazorpayGateway()
    requests = []
    entity = {"id": "pay_test", "status": "captured", "amount": 19900, "currency": "INR"}

    def request(method, path, **options):
        requests.append((method, path))
        return entity

    monkeypatch.setattr(gateway.client, "request", request)
    assert gateway.fetch_payment("pay_test") == entity
    assert requests == [("get", "/v1/payments/pay_test")]

    def fail(*args, **kwargs):
        raise ConnectionError("private detail")

    monkeypatch.setattr(gateway.client, "request", fail)
    with pytest.raises(GatewayError):
        gateway.fetch_payment("pay_test")
