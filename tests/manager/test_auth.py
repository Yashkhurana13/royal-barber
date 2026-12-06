import pytest
from django.test import Client

from booking.models import Staff
from dashboard.models import Service


MANAGER_URLS = [
    "/dashboard/", "/add-service/", "/add-staff/",
    "/dashboard/booking/1/complete/", "/dashboard/booking/1/cancel/",
]


@pytest.mark.parametrize("url", MANAGER_URLS)
@pytest.mark.parametrize("method", ["get", "post"])
def test_anonymous_and_customer_blocked(client, customer, url, method):
    response = getattr(client, method)(url)
    assert response.status_code == 302
    assert response.url == "/"

    client.force_login(customer)
    assert getattr(client, method)(url).status_code == 403


@pytest.mark.parametrize("url", MANAGER_URLS[1:])
def test_manager_state_changes_reject_get(client, manager_user, url):
    client.force_login(manager_user)

    assert client.get(url).status_code == 405


@pytest.mark.parametrize("url", ["/add-service/", "/add-staff/"])
def test_add_views_require_csrf(manager_user, url):
    client = Client(enforce_csrf_checks=True)
    client.force_login(manager_user)

    assert client.post(url).status_code == 403
    assert not Service.objects.exists()
    assert not Staff.objects.exists()


def test_manager_can_add_service(client, manager_user):
    client.force_login(manager_user)

    response = client.post("/add-service/", {"name": "Beard trim", "price": "99.50", "duration_minutes": 15})

    assert response.status_code == 302
    assert response.url == "/dashboard/"
    assert Service.objects.get().name == "Beard trim"


def test_manager_can_add_staff(client, manager_user):
    client.force_login(manager_user)

    response = client.post("/add-staff/", {"name": "New barber", "is_active": "on"})

    assert response.status_code == 302
    assert response.url == "/dashboard/"
    assert Staff.objects.get().name == "New barber"
