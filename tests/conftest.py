from datetime import datetime, timedelta
from decimal import Decimal
from itertools import count
from zoneinfo import ZoneInfo

import pytest

from booking.models import Staff
from dashboard.models import Service


@pytest.fixture
def customer(db, django_user_model):
    return django_user_model.objects.create_user(phone="+919000000001", password="test-password")


@pytest.fixture
def other_customer(db, django_user_model):
    return django_user_model.objects.create_user(phone="+919000000002", password="test-password")


@pytest.fixture
def manager_user(db, django_user_model):
    return django_user_model.objects.create_user(
        phone="+919000000003", password="test-password", is_staff=True,
    )


@pytest.fixture
def make_service(db):
    def create(name="Haircut", price=Decimal("199"), minutes=25):
        return Service.objects.create(name=name, price=price, duration=timedelta(minutes=minutes))

    return create


@pytest.fixture
def make_staff(db, django_user_model):
    sequence = count(1)

    def create(n=1, with_user=False):
        staff = []
        for _ in range(n):
            index = next(sequence)
            user = None
            if with_user:
                user = django_user_model.objects.create_user(
                    phone=f"+918{index:09d}", password="test-password",
                )
            staff.append(Staff.objects.create(name=f"Staff {index}", user=user))
        return staff

    return create


@pytest.fixture
def fake_gateway(monkeypatch):
    from payment import gateway
    from tests.fakes import FakeGateway

    fake = FakeGateway()
    monkeypatch.setattr(gateway, "get_gateway", lambda: fake)
    return fake


@pytest.fixture
def now(time_machine):
    instant = datetime(2026, 12, 7, 9, tzinfo=ZoneInfo("Asia/Kolkata"))
    time_machine.move_to(instant, tick=False)
    return instant


@pytest.fixture(autouse=True)
def test_storage(settings):
    # Rendering should not require collectstatic or a production manifest.
    settings.STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
