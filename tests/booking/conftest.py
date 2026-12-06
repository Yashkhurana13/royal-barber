from datetime import time

import pytest

from booking.models import Booking, CartItem


@pytest.fixture
def make_booking(customer, make_service, now):
    def create(**kwargs):
        values = {
            "user": customer,
            "service": make_service(minutes=30),
            "date": now.date(),
            "slot": time(10),
            "state": "confirmed",
            "price": "199.00",
        }
        values.update(kwargs)
        return Booking.objects.create(**values)

    return create


@pytest.fixture
def cart(customer, make_service):
    return CartItem.objects.create(user=customer, service=make_service(), quantity=1)
