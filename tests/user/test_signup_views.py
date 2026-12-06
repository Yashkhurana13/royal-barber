import logging

import pytest
from django.contrib.auth.hashers import check_password
from django.test import Client
from django.urls import reverse

from user.models import OTP

pytestmark = pytest.mark.django_db


@pytest.fixture
def signup_data():
    return {
        "phone": "90000 00001",
        "email": "customer@example.com",
        "username": "Test Customer",
        "password": "OriginalPass123",
        "confirm_password": "OriginalPass123",
    }


@pytest.fixture(autouse=True)
def demo_backend(settings):
    settings.OTP_BACKEND = "demo"
    settings.DEMO_MODE = True


@pytest.mark.parametrize("backend", ["demo", "console", "twilio"])
@pytest.mark.parametrize("demo_mode", [True, False])
def test_signup_only_discloses_otp_with_demo_backend_and_demo_mode(
    client, settings, signup_data, backend, demo_mode,
):
    # Exercise the response guard even if settings are overridden after startup.
    settings.OTP_BACKEND = backend
    settings.DEMO_MODE = demo_mode
    settings.DEBUG = True

    response = client.post(reverse("usersignup"), signup_data)

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True and data["otp_required"] is True
    if backend == "demo" and demo_mode:
        assert check_password(data["demo_otp"], OTP.objects.get().code_hash)
    else:
        assert "demo_otp" not in data


def test_pending_signup_password_is_hashed_in_session(client, signup_data):
    response = client.post(reverse("usersignup"), signup_data)

    assert response.json()["success"] is True
    pending_user = client.session["pending_user"]
    assert pending_user["phone"] == "+919000000001"
    assert pending_user["password"].startswith("pbkdf2_")
    assert check_password(signup_data["password"], pending_user["password"])
    assert signup_data["password"] not in str(dict(client.session))


def test_signup_never_prints_or_logs_code_with_twilio_backend(
    client,
    settings,
    caplog,
    capsys,
    signup_data,
    twilio_client,
):
    settings.OTP_BACKEND = "twilio"
    with caplog.at_level(logging.DEBUG):
        response = client.post(reverse("usersignup"), signup_data)

    assert response.json() == {"success": True, "otp_required": True}
    sms = twilio_client.return_value.messages.create.call_args.kwargs
    code = sms["body"].rsplit(" ", 1)[-1]
    assert len(code) == 6 and code.isdigit()
    assert sms["to"] == "+919000000001"
    assert code not in response.content.decode()
    assert code not in caplog.text
    captured = capsys.readouterr()
    assert code not in captured.out + captured.err


def test_demo_backend_returns_demo_otp(client, settings, signup_data, twilio_client):
    settings.OTP_BACKEND = "demo"
    settings.DEBUG = False
    response = client.post(reverse("usersignup"), signup_data)

    data = response.json()
    assert data["success"] is True and data["otp_required"] is True
    assert check_password(data["demo_otp"], OTP.objects.get().code_hash)
    twilio_client.assert_not_called()


def test_verify_creates_user_who_can_log_in_with_original_password(
    client,
    signup_data,
    django_user_model,
):
    signup = client.post(reverse("usersignup"), signup_data).json()
    stored_hash = client.session["pending_user"]["password"]

    response = client.post(
        reverse("verify_otp"),
        {"phone": "+91-90000-00001", "otp": signup["demo_otp"]},
    )

    assert response.json() == {"success": True}
    user = django_user_model.objects.get(phone="+919000000001")
    assert user.password == stored_hash
    assert user.email == signup_data["email"]
    assert user.name == signup_data["username"]
    assert client.session["_auth_user_id"] == str(user.pk)
    assert "pending_user" not in client.session

    client.logout()
    response = client.post(
        reverse("userlogin"),
        {"phone": "90000-00001", "password": signup_data["password"]},
    )
    assert response.json() == {"success": True}
    assert client.session["_auth_user_id"] == str(user.pk)


def test_signup_rejects_duplicate_phone_after_normalization(
    client, customer, signup_data
):
    response = client.post(reverse("usersignup"), signup_data)

    assert response.json() == {"success": False, "error": "Phone already registered"}
    assert not OTP.objects.exists()
    assert "pending_user" not in client.session


def test_sender_failure_is_generic_and_logged(
    client, settings, signup_data, twilio_client, caplog
):
    settings.OTP_BACKEND = "twilio"
    twilio_client.return_value.messages.create.side_effect = RuntimeError(
        "Twilio unavailable"
    )

    with caplog.at_level(logging.ERROR, logger="user.views"):
        response = client.post(reverse("usersignup"), signup_data)

    assert response.json() == {
        "success": False,
        "error": "Could not send OTP. Please try again.",
    }
    assert "Twilio unavailable" in caplog.text
    assert "Twilio unavailable" not in response.content.decode()
    assert "pending_user" not in client.session
    assert not OTP.objects.exists()


def test_signup_rate_limit_returns_json(client, signup_data):
    for _ in range(3):
        assert client.post(reverse("usersignup"), signup_data).json()["success"] is True

    response = client.post(reverse("usersignup"), signup_data)
    assert response.status_code == 429
    assert response.json()["success"] is False
    assert "demo_otp" not in response.json()
    assert OTP.objects.count() == 3


def test_verify_requires_matching_pending_session(
    client, signup_data, django_user_model
):
    data = client.post(reverse("usersignup"), signup_data).json()
    wrong_phone = client.post(
        reverse("verify_otp"),
        {"phone": "+919000000002", "otp": data["demo_otp"]},
    )
    assert wrong_phone.json() == {"success": False, "error": "Session expired"}

    session = client.session
    del session["pending_user"]
    session.save()
    missing_session = client.post(
        reverse("verify_otp"),
        {"phone": signup_data["phone"], "otp": data["demo_otp"]},
    )
    assert missing_session.json() == {"success": False, "error": "Session expired"}
    assert OTP.objects.get().attempts == 0
    assert OTP.objects.get().used_at is None
    assert not django_user_model.objects.exists()


def test_wrong_otp_does_not_create_user(client, signup_data, django_user_model):
    client.post(reverse("usersignup"), signup_data)

    response = client.post(
        reverse("verify_otp"), {"phone": signup_data["phone"], "otp": "wrong"}
    )

    assert response.json() == {"success": False, "error": "Invalid or expired OTP"}
    assert not django_user_model.objects.exists()
    assert "pending_user" in client.session


def test_logout_returns_json_only(client, customer):
    client.force_login(customer)
    response = client.post(reverse("userlogout"))

    assert response.status_code == 200
    assert response.json() == {"success": True}
    assert "Location" not in response
    assert "_auth_user_id" not in client.session


@pytest.mark.parametrize(
    "endpoint", ["usersignup", "verify_otp", "userlogin", "userlogout"]
)
def test_auth_changes_require_post_and_csrf(client, endpoint):
    assert client.get(reverse(endpoint)).status_code == 405
    csrf_client = Client(enforce_csrf_checks=True)
    assert csrf_client.post(reverse(endpoint)).status_code == 403


@pytest.mark.parametrize("field", ["phone", "password"])
@pytest.mark.parametrize("value", [None, ""])
def test_signup_requires_phone_and_password(client, signup_data, field, value):
    if value is None:
        signup_data.pop(field)
    else:
        signup_data[field] = value
    if field == "password":
        signup_data["confirm_password"] = signup_data.get("password", "")

    response = client.post(reverse("usersignup"), signup_data)

    assert response.json()["success"] is False
    assert not OTP.objects.exists()
    assert "pending_user" not in client.session
