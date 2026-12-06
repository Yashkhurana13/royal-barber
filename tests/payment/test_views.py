import pytest
from django.test import Client
from django.urls import reverse

from payment.gateway import GatewayError
from payment.models import Payment
from payment.services import create_order


def test_amount_computed_server_side(client, customer, make_booking, fake_gateway, settings):
    booking = make_booking()
    settings.RAZORPAY_KEY_ID = "rzp_test_public"
    client.force_login(customer)
    response = client.post(
        "/payments/create_multiple/", {"booking_ids": [booking.pk], "amount": 1}, content_type="application/json",
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["amount_paise"] == 19900
    assert data["currency"] == "INR"
    assert data["key"] == "rzp_test_public"
    assert data["name"] == "Royal Barber"
    assert data["description"]
    assert Payment.objects.get(order_id=data["order_id"]).amount == 199
    assert fake_gateway.calls[0][:2] == ("create_order", 19900)


@pytest.mark.parametrize("url", ["/payments/create_multiple/", "/payments/verify/order_test/"])
def test_anonymous_create_order_is_401_or_redirect(client, fake_gateway, url):
    response = client.post(url, {}, content_type="application/json")
    assert response.status_code in {302, 401}
    assert fake_gateway.calls == []


@pytest.mark.parametrize("url", ["/payments/create_multiple/", "/payments/verify/order_test/", "/payments/webhook/"])
def test_payment_endpoints_require_post(client, customer, fake_gateway, url):
    client.force_login(customer)
    assert client.get(url).status_code == 405
    assert fake_gateway.calls == []


def test_verify_rejects_other_users_order(client, customer, other_customer, make_booking, fake_gateway):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    client.force_login(other_customer)
    response = client.post(
        f"/payments/verify/{payment.order_id}/",
        {"razorpay_order_id": payment.order_id, "razorpay_payment_id": "pay_test", "razorpay_signature": "signed"},
        content_type="application/json",
    )
    assert response.status_code in {400, 403, 404}
    assert response.json()["success"] is False
    payment.refresh_from_db()
    booking.refresh_from_db()
    assert payment.status == "created"
    assert booking.state == "held"
    assert len(fake_gateway.calls) == 1


@pytest.mark.parametrize("url", ["/payments/create_multiple/", "/payments/verify/order_test/"])
def test_browser_payment_endpoints_require_csrf(customer, fake_gateway, url):
    client = Client(enforce_csrf_checks=True)
    client.force_login(customer)
    assert client.post(url, {}, content_type="application/json").status_code == 403
    assert fake_gateway.calls == []


def test_verify_with_csrf_token_succeeds(customer, make_booking, fake_gateway):
    client = Client(enforce_csrf_checks=True)
    client.force_login(customer)
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    client.get(reverse("view_cart"))
    response = client.post(
        f"/payments/verify/{payment.order_id}/",
        {"razorpay_order_id": payment.order_id, "razorpay_payment_id": "pay_test", "razorpay_signature": "signed"},
        content_type="application/json", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
    )
    assert response.status_code == 200
    assert response.json()["success"] is True
    booking.refresh_from_db()
    assert booking.state == "confirmed"


@pytest.mark.parametrize("payload", [
    {}, {"razorpay_payment_id": "pay_test"},
    {"razorpay_payment_id": "pay_test", "razorpay_signature": None},
    {"razorpay_payment_id": "pay_test", "razorpay_signature": ""},
    {"razorpay_order_id": "order_other", "razorpay_payment_id": "pay_test", "razorpay_signature": "signed"},
])
def test_verify_rejects_missing_or_mismatched_signature_data(client, customer, make_booking, fake_gateway, payload):
    booking = make_booking()
    payment = create_order(customer, [booking.pk])
    client.force_login(customer)
    response = client.post(f"/payments/verify/{payment.order_id}/", payload, content_type="application/json")
    assert response.status_code == 400
    assert response.json()["user_message"]
    booking.refresh_from_db()
    assert booking.state == "held"
    assert len(fake_gateway.calls) == 1


@pytest.mark.parametrize("body", ["{", "[]", "null", '"text"'])
@pytest.mark.parametrize("url", ["/payments/create_multiple/", "/payments/verify/order_test/"])
def test_payment_views_reject_malformed_json(client, customer, fake_gateway, url, body):
    client.force_login(customer)
    response = client.post(url, body, content_type="application/json")
    assert response.status_code == 400
    assert response.json()["user_message"]
    assert fake_gateway.calls == []


def test_errors_never_leak_exception_text(client, customer, make_booking, fake_gateway, monkeypatch, caplog):
    booking = make_booking()
    client.force_login(customer)

    def fail_order(*args, **kwargs):
        raise GatewayError("private gateway diagnostic")

    monkeypatch.setattr(fake_gateway, "create_order", fail_order)
    response = client.post(
        "/payments/create_multiple/", {"booking_ids": [booking.pk]}, content_type="application/json",
    )
    assert response.status_code == 400
    assert response.json()["user_message"] == "Payment could not be started. Please try again."
    assert b"private gateway diagnostic" not in response.content
    assert "private gateway diagnostic" in caplog.text
    assert not Payment.objects.exists()
