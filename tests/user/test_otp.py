import logging
from datetime import timedelta

import pytest
from django.contrib.auth.hashers import check_password
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

from user.models import OTP
from user.otp import (
    ConsoleSender,
    DemoSender,
    OtpRateLimited,
    TwilioSender,
    get_sender,
    issue_otp,
    verify_otp,
)
from user.phone import normalize_phone


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("90000 00001", "+919000000001"),
        ("90000-00001", "+919000000001"),
        (" +91 90000-00001 ", "+919000000001"),
        ("+1 202-555-0100", "+12025550100"),
        ("", ""),
    ],
)
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.fixture(autouse=True)
def demo_backend(settings):
    settings.OTP_BACKEND = "demo"


def test_otp_stored_hashed(db):
    code = issue_otp("+919000000001")

    otp = OTP.objects.get()
    assert len(code) == 6 and code.isascii() and code.isdigit()
    assert otp.code_hash != code
    assert check_password(code, otp.code_hash)
    assert otp.attempts == 0
    assert otp.used_at is None
    assert code not in str(otp)


def test_otp_single_use(db):
    phone = "+919000000001"
    code = issue_otp(phone)

    assert verify_otp(phone, code)
    assert OTP.objects.get().used_at is not None
    assert not verify_otp(phone, code)


@pytest.mark.parametrize("seconds", [300, 301])
def test_otp_expires_after_5_minutes(db, time_machine, seconds):
    time_machine.move_to("2026-12-07T09:00:00+05:30", tick=False)
    phone = "+919000000001"
    code = issue_otp(phone)
    time_machine.shift(timedelta(seconds=seconds))

    assert not verify_otp(phone, code)


def test_otp_valid_just_before_expiry(db, time_machine):
    time_machine.move_to("2026-12-07T09:00:00+05:30", tick=False)
    code = issue_otp("+919000000001")
    time_machine.shift(timedelta(minutes=5, microseconds=-1))

    assert verify_otp("+919000000001", code)
    assert OTP.objects.get().used_at == timezone.now()


def test_otp_locks_after_5_wrong_attempts(db):
    phone = "+919000000001"
    code = issue_otp(phone)
    wrong_code = "000000" if code != "000000" else "111111"

    for _ in range(5):
        assert not verify_otp(phone, wrong_code)

    assert not verify_otp(phone, code)
    assert OTP.objects.get().attempts == 5


def test_otp_can_succeed_on_fifth_attempt(db):
    code = issue_otp("+919000000001")
    for _ in range(4):
        assert not verify_otp("+919000000001", "wrong")

    assert verify_otp("+919000000001", code)
    assert OTP.objects.get().attempts == 5


def test_older_otp_invalid_after_reissue(db, monkeypatch, time_machine):
    time_machine.move_to("2026-12-07T09:00:00+05:30", tick=False)
    # Force different codes and tied timestamps to exercise deterministic ordering.
    codes = iter([123456, 654321])
    monkeypatch.setattr("user.otp.secrets.randbelow", lambda _: next(codes))
    phone = "+919000000001"
    old_code = issue_otp(phone)
    new_code = issue_otp(phone)

    assert not verify_otp(phone, old_code)
    assert verify_otp(phone, new_code)
    assert not verify_otp(phone, old_code)


def test_otp_normalizes_phone_for_issue_and_verify(db):
    code = issue_otp("90000 00001")

    assert OTP.objects.get().phone == "+919000000001"
    assert verify_otp("+91-90000-00001", code)


def test_verify_unknown_phone_returns_false(db):
    assert not verify_otp("+919000000001", "123456")


def test_issue_rate_limited_after_3_in_15_min(db, time_machine):
    time_machine.move_to("2026-12-07T09:00:00+05:30", tick=False)
    for phone in ["90000 00001", "+919000000001", "90000-00001"]:
        issue_otp(phone)

    time_machine.shift(timedelta(minutes=15, microseconds=-1))
    with pytest.raises(OtpRateLimited):
        issue_otp("+919000000001")
    assert OTP.objects.count() == 3

    # A different phone is unaffected; the original phone can retry after the window.
    issue_otp("+919000000002")
    time_machine.shift(timedelta(microseconds=1))
    assert issue_otp("+919000000001")


def test_used_otps_still_count_toward_issue_rate_limit(db):
    for _ in range(3):
        code = issue_otp("+919000000001")
        assert verify_otp("+919000000001", code)

    with pytest.raises(OtpRateLimited):
        issue_otp("+919000000001")


@pytest.mark.parametrize(
    ("backend", "sender_type"),
    [("twilio", TwilioSender), ("console", ConsoleSender), ("demo", DemoSender)],
)
def test_get_sender_selects_backend(settings, backend, sender_type):
    settings.DEBUG = True
    settings.OTP_BACKEND = backend
    assert isinstance(get_sender(), sender_type)


def test_get_sender_rejects_unknown_backend(settings):
    settings.OTP_BACKEND = "unknown"
    with pytest.raises(ImproperlyConfigured):
        get_sender()


def test_console_sender_logs_at_info_only_in_debug(settings, caplog):
    settings.DEBUG = True
    with caplog.at_level(logging.INFO, logger="user.otp"):
        ConsoleSender().send("+919000000001", "123456")

    assert "123456" in caplog.text
    assert caplog.records[-1].levelno == logging.INFO


def test_console_sender_refuses_outside_debug(settings, caplog):
    settings.DEBUG = False
    settings.OTP_BACKEND = "console"
    with pytest.raises(ImproperlyConfigured):
        ConsoleSender().send("+919000000001", "123456")
    with pytest.raises(ImproperlyConfigured):
        get_sender()
    assert "123456" not in caplog.text


def test_twilio_sender_delivers_normalized_phone(
    db, settings, twilio_client, caplog, capsys
):
    settings.OTP_BACKEND = "twilio"
    settings.TWILIO_ACCOUNT_SID = "test-account"
    settings.TWILIO_AUTH_TOKEN = "test-token"
    settings.TWILIO_PHONE_NUMBER = "+15005550006"
    with caplog.at_level(logging.DEBUG):
        code = issue_otp("90000-00001")

    twilio_client.assert_called_once_with("test-account", "test-token")
    twilio_client.return_value.messages.create.assert_called_once_with(
        body=f"Your Royal Barber OTP is {code}",
        from_="+15005550006",
        to="+919000000001",
    )
    assert code not in caplog.text
    captured = capsys.readouterr()
    assert code not in captured.out + captured.err
