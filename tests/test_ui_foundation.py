from datetime import time

import pytest
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory
from django.utils import timezone

from booking.context_processors import cart_count
from booking.models import CartItem
from dashboard.context_processors import shop_hours


@pytest.mark.django_db
def test_cart_count_guest_does_not_query(django_assert_num_queries):
    request = RequestFactory().get("/")
    request.user = AnonymousUser()
    with django_assert_num_queries(0):
        assert cart_count(request) == {"cart_count": 0}


def test_cart_count_empty(customer, django_assert_num_queries):
    request = RequestFactory().get("/")
    request.user = customer
    with django_assert_num_queries(1):
        assert cart_count(request) == {"cart_count": 0}


def test_cart_count_sums_only_own_quantities(customer, other_customer, make_service, client):
    service = make_service()
    CartItem.objects.create(user=customer, service=service, quantity=2)
    CartItem.objects.create(user=customer, service=make_service(name="Shave"), quantity=3)
    CartItem.objects.create(user=other_customer, service=service, quantity=7)
    request = RequestFactory().get("/")
    request.user = customer
    assert cart_count(request) == {"cart_count": 5}
    client.force_login(customer)
    response = client.get("/")
    assert response.context["cart_count"] == 5
    assert b'aria-label="Cart, 5 items"' in response.content
    assert b'id="cart-count" aria-hidden="true">5</span>' in response.content


@pytest.mark.django_db
def test_base_shared_controls_and_assets(client):
    response = client.get("/")
    html = response.content.decode()
    assert response.status_code == 200
    assert 'id="menu-toggle"' in html
    assert 'aria-expanded="false" aria-controls="nav-menu"' in html
    assert 'aria-label="Cart, 0 items"' in html
    assert 'id="cart-count" aria-hidden="true" hidden>0</span>' in html
    assert 'id="toast-region" role="status" aria-live="polite"' in html
    assert '<dialog class="dialog" id="confirm-dialog"' in html
    assert 'aria-labelledby="confirm-title" aria-describedby="confirm-body"' in html
    assert 'href="/static/css/site.css"' in html
    assert 'src="/static/js/site.js" defer' in html
    assert 'family=Big+Shoulders+Display:wght@700;800' in html
    assert 'family=Instrument+Sans:wght@400;500;600&amp;display=swap' in html


@pytest.mark.parametrize("staff", [True, False])
def test_dashboard_nav_for_staff(client, customer, staff):
    customer.is_staff = staff
    customer.save()
    client.force_login(customer)
    html = client.get("/").content.decode()
    assert ('href="/dashboard/" class="nav-link">Dashboard' in html) is staff
    assert 'id="bookings-link">My Bookings' in html


@pytest.mark.django_db
@pytest.mark.parametrize("enabled", [True, False])
def test_demo_banner_can_collapse_only_in_demo(client, settings, enabled):
    settings.DEMO_MODE = enabled
    html = client.get("/").content.decode()
    assert ('aria-label="Demo information"' in html) is enabled
    assert ('id="demo-toggle"' in html) is enabled
    assert ('aria-controls="demo-details"' in html) is enabled
    assert ("Please don't enter real personal details." in html) is enabled
    for role in ("customer", "manager"):
        assert (f'Try as {role}' in html) is enabled
        assert (f'method="post" action="/demo/login/{role}/"' in html) is enabled


@pytest.mark.django_db
def test_footer_current_year_and_policy_hours(client, now, monkeypatch, settings):
    from booking import services

    monkeypatch.setattr(services, "SLOT_START_HOUR", 8)
    monkeypatch.setattr(services, "SLOT_END_HOUR", 20)
    hours = shop_hours(RequestFactory().get("/"))
    assert hours == {
        "shop_opens_at": time(8), "shop_closes_at": time(20),
        "booking_hold_seconds": settings.BOOKING_HOLD_MINUTES * 60,
    }
    html = client.get("/").content.decode()
    assert f'&copy; {timezone.localdate().year} Royal Barber.' in html
    assert '<time datetime="08:00">8:00 am</time>' in html
    assert '<time datetime="20:00">8:00 pm</time>' in html
    assert 'class="social-icons"' not in html


@pytest.mark.django_db
@pytest.mark.parametrize("url", ["/password-reset/", "/password-reset/done/", "/reset/done/", "/reset/bad/bad/"])
def test_password_reset_uses_shared_components(client, url):
    response = client.get(url)
    assert response.status_code == 200
    html = response.content.decode()
    assert 'class="auth-page card stack"' in html
    assert '<style' not in html
    assert 'style=' not in html


def test_password_reset_confirm_preserves_form_errors_and_submission(client, customer):
    from django.contrib.auth.tokens import default_token_generator
    from django.urls import reverse
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    url = reverse("password_reset_confirm", kwargs={
        "uidb64": urlsafe_base64_encode(force_bytes(customer.pk)),
        "token": default_token_generator.make_token(customer),
    })
    response = client.get(url, follow=True)
    assert response.status_code == 200
    assert b'name="new_password1"' in response.content
    assert b'name="new_password2"' in response.content
    form_url = response.redirect_chain[-1][0]
    invalid = client.post(form_url, {"new_password1": "short", "new_password2": "mismatch"})
    assert invalid.status_code == 200
    assert b'aria-invalid="true"' in invalid.content
    password = "A-new-barber-password-472!"
    complete = client.post(form_url, {"new_password1": password, "new_password2": password}, follow=True)
    assert complete.status_code == 200
    assert b"Your password has been reset successfully." in complete.content
    customer.refresh_from_db()
    assert customer.check_password(password)


@pytest.mark.django_db
def test_demo_banner_details_do_not_hide_login_buttons(client, settings):
    import re

    settings.DEMO_MODE = True
    html = client.get('/').content.decode()
    assert html.count('Demo site') == 1
    assert '<strong>Demo site</strong> · test payments only' in html
    details = re.search(r'<div id="demo-details"[^>]*>(.*?)</div>', html, re.S).group(1)
    assert 'Payments use Razorpay test mode' in details
    assert 'Try as' not in details
    assert html.count('Try as') == 2
