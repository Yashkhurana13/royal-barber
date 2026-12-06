from datetime import time, timedelta

import pytest

from booking.models import Booking


@pytest.fixture(autouse=True)
def block_http(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Payment tests must use FakeGateway, never HTTP.")

    monkeypatch.setattr("requests.sessions.Session.request", blocked)


@pytest.fixture
def make_booking(customer, make_service, make_staff, now):
    service = make_service(minutes=30)
    staff = make_staff()[0]

    def create(**kwargs):
        values = {
            "user": customer,
            "service": service,
            "staff": staff,
            "date": now.date(),
            "slot": time(11),
            "price": "199.00",
            "state": "held",
            "hold_expires_at": now + timedelta(minutes=10),
        }
        values.update(kwargs)
        return Booking.objects.create(**values)

    return create
