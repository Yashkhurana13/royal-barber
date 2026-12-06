import json
import re
from datetime import time, timedelta
from html import unescape

import pytest
from django.urls import reverse

from booking.models import Booking
from payment.services import create_order


@pytest.fixture
def held_booking(customer, make_service, now):
    def create(**overrides):
        values = dict(
            user=customer, service=make_service(), date=now.date(), slot=time(11),
            state="held", price="199.00", hold_expires_at=now + timedelta(minutes=10),
        )
        values.update(overrides)
        return Booking.objects.create(**values)
    return create


def pay_groups(response):
    return [json.loads(unescape(ids)) for ids in re.findall(
        r'data-pay="([^"]+)"', response.content.decode(),
    )]


@pytest.mark.parametrize("count", [1, 2])
def test_resume_existing_order_uses_complete_booking_set(
    client, customer, held_booking, fake_gateway, count,
):
    bookings = [held_booking() for _ in range(count)]
    ids = [booking.pk for booking in bookings]
    order = create_order(customer, ids)
    client.force_login(customer)

    page = client.get(reverse("my_bookings"))

    assert pay_groups(page) == [ids]
    html = page.content.decode()
    assert html.count('class="hold-bar"') == 1
    assert f'>Pay now · ₹{199 * count}</button>' in html
    response = client.post(
        "/payments/create_multiple/", {"booking_ids": pay_groups(page)[0]},
        content_type="application/json",
    )
    assert response.status_code == 200
    assert response.json()["order_id"] == order.order_id
    assert create_order(customer, pay_groups(page)[0]).pk == order.pk
    assert len(fake_gateway.calls) == 1


def test_unpaid_holds_group_by_batch_but_existing_orders_stay_separate(
    client, customer, held_booking, fake_gateway, now,
):
    first, second = held_booking(), held_booking()
    ordered = held_booking()
    order = create_order(customer, [ordered.pk])
    separate = held_booking(hold_expires_at=now + timedelta(minutes=9))
    client.force_login(customer)

    page = client.get(reverse("my_bookings"))

    assert pay_groups(page) == [[first.pk, second.pk], [ordered.pk], [separate.pk]]
    assert page.content.decode().count('class="hold-bar"') == 3
    for ids in pay_groups(page):
        payment = create_order(customer, ids)
        if ids == [ordered.pk]:
            assert payment.pk == order.pk


def test_partly_expired_existing_order_does_not_offer_invalid_subset(
    client, customer, held_booking, fake_gateway, now,
):
    first, second = held_booking(), held_booking()
    create_order(customer, [first.pk, second.pk])
    second.hold_expires_at = now
    second.save()
    client.force_login(customer)

    assert pay_groups(client.get(reverse("my_bookings"))) == []
