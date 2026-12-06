from datetime import datetime, time, timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from booking.models import Booking, CartItem, Staff
from booking.state import BookingState
from contact.models import Contact
from dashboard.models import Service
from payment.models import Payment
from user.models import CustomUser, OTP


pytestmark = pytest.mark.django_db

EXPECTED_SERVICES = [
    ("Haircut", Decimal("199"), timedelta(minutes=25), "images/services/haircut.jpg"),
    ("Beard trim & styling", Decimal("199"), timedelta(minutes=20), "images/services/beard-trim.jpg"),
    ("Facial", Decimal("499"), timedelta(minutes=30), "images/services/facial.jpg"),
    ("Hair wash", Decimal("199"), timedelta(minutes=20), "images/services/hair-wash.jpg"),
    ("Shaving", Decimal("199"), timedelta(minutes=20), "images/services/shaving.jpg"),
    ("Hair colour", Decimal("399"), timedelta(minutes=40), "images/services/hair-colour.jpg"),
    ("Kids haircut", Decimal("149"), timedelta(minutes=20), "images/services/kids-haircut.jpg"),
    ("Groom package", Decimal("9999"), timedelta(minutes=120), "images/services/groom-package.jpg"),
]


@pytest.fixture(autouse=True)
def demo_mode(settings):
    settings.DEMO_MODE = True


def test_seed_demo_preserves_existing_data_when_demo_mode_is_off(
    settings, customer, make_service, make_staff,
):
    settings.DEMO_MODE = False
    service = make_service()
    staff = make_staff()[0]
    booking = Booking.objects.create(
        user=customer, service=service, staff=staff,
        date=timezone.localdate(), slot=time(10), price=199,
    )
    payment = Payment.objects.create(user=customer, order_id="real-order", amount=199)
    payment.bookings.add(booking)
    models = (CustomUser, Service, Staff, Booking, Payment, Payment.bookings.through)
    before = [list(model.objects.values()) for model in models]
    stdout = StringIO()

    assert call_command("seed_demo", stdout=stdout) is None

    assert [list(model.objects.values()) for model in models] == before
    assert "DEMO_MODE" in stdout.getvalue()
    assert "--force" in stdout.getvalue()


def test_seed_demo_force_seeds_outside_demo_mode(settings, customer):
    settings.DEMO_MODE = False
    old_user_pk = customer.pk

    call_command("seed_demo", "--force")

    assert not CustomUser.objects.filter(pk=old_user_pk).exists()
    assert list(Service.objects.order_by("pk").values_list(
        "name", "price", "duration", "static_image",
    )) == EXPECTED_SERVICES
    assert CustomUser.objects.count() == 4
    assert Booking.objects.count() == 6


@pytest.mark.parametrize("instant", [datetime(2026, 12, 31, 23, 59), datetime(2027, 1, 1, 0, 1)])
def test_seed_demo_creates_expected_data(time_machine, instant):
    time_machine.move_to(timezone.make_aware(instant), tick=False)
    call_command("seed_demo")
    assert list(Service.objects.order_by("pk").values_list(
        "name", "price", "duration", "static_image",
    )) == EXPECTED_SERVICES
    assert Staff.objects.count() == 3
    assert Staff.objects.filter(user__isnull=True, is_active=True).count() == 3
    customer = CustomUser.objects.get(phone="+919000000001")
    manager = CustomUser.objects.get(phone="+919000000002")
    assert customer.name == "Demo Customer"
    assert not customer.is_staff
    assert manager.name == "Demo Manager"
    assert manager.is_staff
    assert not customer.has_usable_password()
    assert not manager.has_usable_password()
    assert not customer.is_superuser and not manager.is_superuser
    bookings = Booking.objects.filter(user=customer)
    assert bookings.count() == 4
    upcoming = list(bookings.filter(state=BookingState.CONFIRMED))
    assert len(upcoming) == 2
    assert all(b.scheduled_datetime() > timezone.now() for b in upcoming)
    assert any(b.scheduled_datetime() > timezone.now() + timedelta(hours=24) for b in upcoming)
    completed = bookings.get(state=BookingState.COMPLETED)
    assert completed.date < timezone.localdate()
    refunded = bookings.get(state=BookingState.REFUNDED)
    assert refunded.refund_amount == refunded.price
    today = Booking.objects.filter(date=timezone.localdate(), state=BookingState.CONFIRMED).exclude(user=customer)
    assert today.values("user").distinct().count() == 2
    for booking in today.select_related("service"):
        assert booking.user_id != manager.pk
        assert booking.slot >= time(10)
        end = booking.scheduled_datetime() + booking.service.duration
        assert end <= timezone.make_aware(datetime.combine(timezone.localdate(), time(21)))
    assert not Booking.objects.filter(staff__isnull=True).exists()


def test_seed_demo_is_idempotent():
    call_command("seed_demo")
    models = (Service, Staff, CustomUser, Booking, Payment, CartItem, OTP, Contact)
    counts = [model.objects.count() for model in models]
    call_command("seed_demo")
    assert [model.objects.count() for model in models] == counts


def test_seed_demo_wipes_existing_data(customer, make_service, make_staff):
    service = make_service(name="Old service")
    staff = make_staff()[0]
    booking = Booking.objects.create(
        user=customer, service=service, staff=staff,
        date=timezone.localdate(), slot=time(10), price=199,
    )
    payment = Payment.objects.create(user=customer, order_id="old-order", amount=199)
    payment.bookings.add(booking)
    CartItem.objects.create(user=customer, service=service)
    OTP.objects.create(phone=customer.phone, code_hash="old-hash")
    Contact.objects.create(name="Old contact", message="Old message")
    old_user_pk = customer.pk
    call_command("seed_demo")
    assert not CustomUser.objects.filter(pk=old_user_pk).exists()
    assert not Service.objects.filter(pk=service.pk).exists()
    assert not Staff.objects.filter(pk=staff.pk).exists()
    assert not Booking.objects.filter(pk=booking.pk).exists()
    assert not Payment.objects.filter(pk=payment.pk).exists()
    assert not CartItem.objects.exists()
    assert not OTP.objects.exists()
    assert not Contact.objects.exists()


def test_seed_demo_keeps_superusers():
    admin = CustomUser.objects.create_superuser(phone="+919999999999", name="Owner")
    original_password = admin.password
    call_command("seed_demo")
    call_command("seed_demo")
    admin.refresh_from_db()
    assert admin.is_superuser and admin.is_staff
    assert admin.name == "Owner"
    assert admin.password == original_password



def test_seeded_services_have_descriptions():
    call_command("seed_demo")

    descriptions = list(Service.objects.values_list("description", flat=True))
    assert len(descriptions) == 8
    assert all(description and description.strip() for description in descriptions)
