from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from booking.models import CartItem


pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("hour, minute, expected", [
    (7, 59, "Opens today at 8:00 am"),
    (8, 0, "Open now until 8:00 pm"),
    (19, 59, "Open now until 8:00 pm"),
    (20, 0, "Closed now · opens tomorrow at 8:00 am"),
])
def test_home_renders_hero_and_policy_hours(client, monkeypatch, time_machine, hour, minute, expected):
    from booking import services

    monkeypatch.setattr(services, "SLOT_START_HOUR", 8)
    monkeypatch.setattr(services, "SLOT_END_HOUR", 20)
    time_machine.move_to(datetime(2026, 12, 7, hour, minute, tzinfo=ZoneInfo("Asia/Kolkata")), tick=False)
    response = client.get("/")
    html = response.content.decode()
    assert response.status_code == 200
    assert '<h1 id="home-headline">Elevate your presence</h1>' in html
    assert 'href="#services" class="btn btn--primary">Book a chair</a>' in html
    assert expected in html
    assert "Shop No.2, Numaish Camp" in html
    assert 'src="/static/images/hero.jpg"' in html


@pytest.mark.parametrize("instant, expected", [
    ("2026-12-07 04:29:59+00:00", "Opens today at 10:00 am"),
    ("2026-12-07 04:30:00+00:00", "Open now until 9:00 pm"),
    ("2026-12-07 15:29:59+00:00", "Open now until 9:00 pm"),
    ("2026-12-07 15:30:00+00:00", "Closed now · opens tomorrow at 10:00 am"),
    ("2026-12-07 18:29:59+00:00", "Closed now · opens tomorrow at 10:00 am"),
    ("2026-12-07 18:30:00+00:00", "Opens today at 10:00 am"),
    ("2026-12-13 06:00:00+00:00", "Open now until 9:00 pm"),
])
def test_home_hours_use_shop_timezone(client, time_machine, instant, expected):
    from django.utils import timezone

    time_machine.move_to(instant, tick=False)
    with timezone.override("UTC"):
        html = client.get("/").content.decode()
    assert f'<p class="muted">{expected}</p>' in html


def test_home_services_in_cart_render_disabled_only_for_owner(client, customer, other_customer, make_service):
    own = make_service(name="Haircut")
    other = make_service(name="Shave")
    CartItem.objects.create(user=customer, service=own)
    CartItem.objects.create(user=other_customer, service=other)
    client.force_login(customer)
    html = client.get("/").content.decode()
    assert f'data-id="{own.pk}" disabled>In cart ✓</button>' in html
    assert f'data-id="{other.pk}">Add to cart</button>' in html
    client.logout()
    html = client.get("/").content.decode()
    assert f'data-id="{own.pk}">Add to cart</button>' in html
    assert "In cart ✓</button>" not in html


@pytest.mark.parametrize("description", [None, "", "Shape your style."])
def test_home_service_details(client, make_service, description):
    service = make_service()
    service.description = description
    service.save()
    html = client.get("/").content.decode()
    assert ('class="home-service-description"' in html) is bool(description)
    if description:
        assert description in html
    assert '<span class="chip">25 min</span>' in html
    assert '<span class="price">₹199</span>' in html


def test_home_contact_fields_have_labels_and_inline_errors(client):
    html = client.get("/").content.decode()
    assert 'action="/contact" method="post"' in html
    for name in ("name", "email", "phone", "message"):
        assert f'for="contact-{name}"' in html
        assert f'id="contact-{name}" name="{name}"' in html
        assert f'aria-describedby="contact-{name}-error"' in html
        assert f'id="contact-{name}-error"' in html


def test_add_to_cart_json_includes_current_users_count(client, customer, other_customer, make_service):
    service = make_service()
    CartItem.objects.create(user=customer, service=make_service(name="Shave"))
    CartItem.objects.create(user=other_customer, service=service, quantity=7)
    client.force_login(customer)
    url = f"/cart/add/{service.pk}/"
    added = client.post(url, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
    assert added.status_code == 200
    assert added.json()["success"] is True
    assert added.json()["cart_count"] == 2
    again = client.post(url, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
    assert again.json()["status"] == "exists"
    assert again.json()["cart_count"] == 2
