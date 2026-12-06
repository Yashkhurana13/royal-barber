import re
from datetime import timedelta

import pytest
from django.urls import reverse

from booking.models import Booking
from payment.models import Payment


@pytest.fixture
def dashboard_booking(customer, make_service, now):
    return Booking.objects.create(
        user=customer, service=make_service(), date=now.date(),
        slot=(now + timedelta(hours=1)).time(), state="confirmed", price="199.00",
    )


@pytest.mark.parametrize("state,label", [
    ("held", "Held"), ("confirmed", "Confirmed"), ("completed", "Completed"),
    ("cancelled", "Cancelled"), ("refund_pending", "Refund pending"),
    ("refunded", "Refunded"), ("expired", "Expired"),
])
def test_dashboard_renders_data_labels_and_state_chips(
    client, manager_user, dashboard_booking, state, label,
):
    dashboard_booking.state = state
    dashboard_booking.save()
    client.force_login(manager_user)

    html = client.get(reverse("dashboard")).content.decode()

    assert f'class="chip chip--{state}">{label}</span>' in html
    cells = re.findall(r"<td\b[^>]*>", html)
    assert len(cells) == 9
    assert all('data-label="' in cell for cell in cells)
    for label in ["Customer", "Phone", "Service", "Staff", "Date", "Time", "Price", "Status", "Actions"]:
        assert f'data-label="{label}"' in html
    assert 'class="table' in html
    assert '1 booking · ₹199' in html
    if state != "confirmed":
        assert f'/dashboard/booking/{dashboard_booking.pk}/complete/' not in html
        assert f'/dashboard/booking/{dashboard_booking.pk}/cancel/' not in html


def test_dashboard_shows_awaiting_completion_without_changing_state(
    client, manager_user, dashboard_booking, now,
):
    dashboard_booking.slot = (now - timedelta(hours=1)).time()
    dashboard_booking.save()
    client.force_login(manager_user)

    html = client.get(reverse("dashboard")).content.decode()

    assert 'class="chip chip--awaiting-completion">Awaiting completion</span>' in html
    dashboard_booking.refresh_from_db()
    assert dashboard_booking.state == "confirmed"


def test_empty_today_renders_empty_message(client, manager_user):
    client.force_login(manager_user)

    html = client.get(reverse("dashboard")).content.decode()

    for message in ["No bookings today", "No upcoming bookings", "No past bookings"]:
        assert message in html


def test_dashboard_form_labels_target_unique_controls(client, manager_user):
    client.force_login(manager_user)

    html = client.get(reverse("dashboard")).content.decode()

    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    for label in re.findall(r'<label\b[^>]*for="([^"]+)"', html):
        assert label in ids


@pytest.mark.parametrize("status,payment_id,refunded", [
    ("paid", "pay_dashboard", True), ("paid", "", False),
    ("paid", None, False), ("created", "pay_dashboard", False),
])
def test_dashboard_cancel_confirmation_uses_real_refund_rule(
    client, manager_user, dashboard_booking, status, payment_id, refunded,
):
    payment = Payment.objects.create(
        user=dashboard_booking.user, order_id="order_dashboard", payment_id=payment_id,
        status=status, amount="500.00",
    )
    payment.bookings.add(dashboard_booking)
    # A newer unpaid order must not hide a qualifying paid payment.
    newer = Payment.objects.create(
        user=dashboard_booking.user, order_id="order_newer", status="created", amount="500.00",
    )
    newer.bookings.add(dashboard_booking)
    client.force_login(manager_user)

    html = client.get(reverse("dashboard")).content.decode()

    expected = (
        "Cancel this booking? The customer gets a full refund of ₹199."
        if refunded else "Cancel this booking? No online payment was found, so no refund will be issued."
    )
    assert f'data-confirm-body="{expected}"' in html
    assert 'data-confirm-title="Mark this booking complete?"' in html


@pytest.mark.parametrize("url,data,field,error", [
    ("add_service", {"name": "Trim", "price": "-1", "duration_minutes": "bad"},
     "duration_minutes", "Enter a whole number."),
    ("add_staff", {"name": "x" * 101}, "name", "Ensure this value has at most 100 characters"),
])
def test_manager_forms_keep_values_and_show_inline_errors(
    client, manager_user, url, data, field, error,
):
    client.force_login(manager_user)

    response = client.post(reverse(url), data)

    assert response.status_code == 200
    html = response.content.decode()
    form_name = url.removeprefix('add_')
    assert error in html
    assert f'for="id_{form_name}_{field}"' in html
    assert f'id="id_{form_name}_{field}_error"' in html
    assert 'aria-invalid="true"' in html
    assert f'value="{data["name"]}"' in html
    assert re.search(r'<details\b[^>]*\bopen\b', html)
    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids))
