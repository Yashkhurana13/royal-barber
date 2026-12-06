from datetime import time, timedelta
from html import unescape

import pytest
from django.urls import reverse

from booking.models import Booking, CartItem
from payment.models import Payment


@pytest.mark.parametrize("amount,formatted", [("9999", "9,999"), ("100000.50", "1,00,000.50")])
def test_prices_share_indian_format_across_pages_and_dialogs(
    client, customer, manager_user, make_service, now, amount, formatted,
):
    service = make_service(price=amount, minutes=120)
    CartItem.objects.create(user=customer, service=service)
    booking = Booking.objects.create(
        user=customer, service=service, date=(now + timedelta(days=2)).date(),
        slot=time(11), state="confirmed", price=amount,
    )
    payment = Payment.objects.create(
        user=customer, order_id="order_format", payment_id="pay_format", status="paid", amount=amount,
    )
    payment.bookings.add(booking)
    home = client.get('/').content.decode()
    assert f'<span class="price">₹{formatted}</span>' in home
    assert '<span class="chip">2 hours</span>' in home
    client.force_login(customer)
    cart_html = client.get(reverse('view_cart')).content.decode()
    assert cart_html.count(f'₹{formatted}</span>') == 3  # Line, summary line, total.
    own = unescape(client.get(reverse('my_bookings')).content.decode())
    assert f'₹{formatted}</span>' in own
    assert f"full refund of ₹{formatted} to your original payment method." in own
    assert 'at 11:00 am</time>' in own
    client.force_login(manager_user)
    dashboard = client.get(reverse('dashboard')).content.decode()
    assert f'₹{formatted}</td>' in dashboard
    assert f'1 booking · ₹{formatted}</p>' in dashboard
    assert f'full refund of ₹{formatted}.' in dashboard
    assert '>11:00 am</time>' in dashboard


def test_held_dashboard_shows_awaiting_payment_and_readable_phone(
    client, manager_user, make_service, now,
):
    Booking.objects.create(
        user=manager_user, service=make_service(), date=now.date(), slot=time(11), state='held',
    )
    client.force_login(manager_user)
    html = client.get(reverse('dashboard')).content.decode()
    assert '+91 90000 00003</td>' in html
    assert '<span class="muted">Awaiting payment</span>' in html
    assert 'data-confirm-cancel-label="Not yet"' not in html  # Held bookings have no completion action.


def test_dashboard_actions_have_unambiguous_dismiss_labels(
    client, manager_user, make_service, now,
):
    Booking.objects.create(
        user=manager_user, service=make_service(), date=now.date(), slot=time(11), state='confirmed',
    )
    client.force_login(manager_user)
    html = client.get(reverse('dashboard')).content.decode()
    assert 'data-confirm-cancel-label="Not yet"' in html
    assert 'data-confirm-cancel-label="Keep booking"' in html
