"""OTP issuance and verification, with delivery selected by OTP_BACKEND."""

import logging
import secrets
from datetime import timedelta
from typing import Protocol

from twilio import rest
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone

from .models import OTP
from .phone import normalize_phone

logger = logging.getLogger(__name__)


class OtpSender(Protocol):
    def send(self, phone: str, code: str) -> None: ...


class TwilioSender:
    def send(self, phone: str, code: str) -> None:
        client = rest.Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
        client.messages.create(
            body=f"Your Royal Barber OTP is {code}",
            from_=settings.TWILIO_PHONE_NUMBER,
            to=phone,
        )


class ConsoleSender:
    def send(self, phone: str, code: str) -> None:
        if not settings.DEBUG:
            raise ImproperlyConfigured("Console OTP backend requires DEBUG.")
        logger.info("OTP for %s: %s", phone, code)


class DemoSender:
    def send(self, phone: str, code: str) -> None:
        pass


class OtpRateLimited(Exception):
    pass


def get_sender() -> OtpSender:
    backends = {"twilio": TwilioSender, "console": ConsoleSender, "demo": DemoSender}
    if settings.OTP_BACKEND not in backends:
        raise ImproperlyConfigured("Unknown OTP backend.")
    if settings.OTP_BACKEND == "console" and not settings.DEBUG:
        raise ImproperlyConfigured("Console OTP backend requires DEBUG.")
    return backends[settings.OTP_BACKEND]()


@transaction.atomic
def issue_otp(phone: str) -> str:
    phone = normalize_phone(phone)
    now = timezone.now()
    # Lock existing challenges before retiring them; verification locks the same rows.
    recent_otps = list(
        OTP.objects.select_for_update().filter(
            phone=phone, created_at__gt=now - timedelta(minutes=15)
        )
    )
    if len(recent_otps) >= 3:
        raise OtpRateLimited
    OTP.objects.filter(phone=phone, used_at__isnull=True).update(used_at=now)
    code = f"{secrets.randbelow(1_000_000):06d}"
    OTP.objects.create(phone=phone, code_hash=make_password(code))
    get_sender().send(phone, code)
    return code


@transaction.atomic
def verify_otp(phone: str, code: str) -> bool:
    otp = (
        OTP.objects.select_for_update()
        .filter(phone=normalize_phone(phone), used_at__isnull=True)
        .order_by("-created_at", "-pk")
        .first()
    )
    now = timezone.now()
    if otp is None or otp.attempts >= 5 or now >= otp.created_at + timedelta(minutes=5):
        return False
    otp.attempts += 1
    valid = check_password(code, otp.code_hash)
    if valid:
        otp.used_at = now
    otp.save(update_fields=["attempts", "used_at"])
    return valid
