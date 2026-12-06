import pytest
from django.core.management import call_command
from django.test import Client


pytestmark = pytest.mark.django_db

BANNER = (
    "Demo site · Payments use Razorpay test mode: card 4111 1111 1111 1111, "
    "any future expiry, any CVV, or UPI success@razorpay · Data resets when the server restarts"
    " · Please don't enter real personal details."
)


@pytest.mark.parametrize("role", ["customer", "manager"])
@pytest.mark.parametrize("method", ["get", "post"])
def test_demo_login_404_when_off(client, settings, role, method):
    settings.DEMO_MODE = False
    call_command("seed_demo")
    assert getattr(client, method)(f"/demo/login/{role}/").status_code == 404
    assert "_auth_user_id" not in client.session


@pytest.mark.parametrize("role, phone, destination", [
    ("customer", "+919000000001", "/"),
    ("manager", "+919000000002", "/dashboard/"),
])
def test_demo_login_customer_and_manager(client, settings, role, phone, destination):
    settings.DEMO_MODE = True
    call_command("seed_demo")
    response = client.post(f"/demo/login/{role}/", follow=True)
    assert response.redirect_chain == [(destination, 302)]
    assert response.status_code == 200
    user = response.wsgi_request.user
    assert user.phone == phone
    assert user.is_staff == (role == "manager")
    assert not user.is_superuser


def test_demo_login_requires_post_and_csrf(settings):
    settings.DEMO_MODE = True
    call_command("seed_demo")
    client = Client(enforce_csrf_checks=True)
    assert client.get("/demo/login/customer/").status_code == 405
    assert client.post("/demo/login/customer/").status_code == 403
    assert "_auth_user_id" not in client.session
    client.get("/")
    response = client.post("/demo/login/customer/", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)
    assert response.status_code == 302
    assert "_auth_user_id" in client.session


@pytest.mark.parametrize("role", ["admin", "superuser", "invalid"])
def test_demo_login_rejects_unknown_roles(client, settings, role):
    settings.DEMO_MODE = True
    assert client.post(f"/demo/login/{role}/").status_code == 404
    assert "_auth_user_id" not in client.session


def test_demo_login_missing_seed_returns_404(client, settings):
    settings.DEMO_MODE = True
    assert client.post("/demo/login/customer/").status_code == 404


@pytest.mark.parametrize("enabled", [True, False])
def test_banner_only_in_demo_mode(client, settings, enabled):
    settings.DEMO_MODE = enabled
    response = client.get("/")
    assert response.context["DEMO_MODE"] is enabled
    html = response.content.decode()
    assert (BANNER in html) is enabled
    assert ("Please don't enter real personal details." in html) is enabled
    for role in ("customer", "manager"):
        assert (f"Try as {role}" in html) is enabled
        assert (f'method="post" action="/demo/login/{role}/"' in html) is enabled


def test_home_renders_with_debug_false_and_demo_on(client, settings):
    settings.DEBUG = False
    settings.DEMO_MODE = True
    # tests/conftest.py uses plain StaticFilesStorage; no collectstatic required.
    call_command("seed_demo")
    response = client.get("/")
    assert response.status_code == 200
    assert BANNER in response.content.decode()
    assert b'src="/static/images/hero.jpg"' in response.content
    assert b'src="/static/images/services/haircut.jpg"' in response.content



@pytest.mark.parametrize("description", [None, ""])
def test_home_hides_empty_service_description(client, make_service, description):
    service = make_service(name="Service without description")
    service.description = description
    service.save()

    response = client.get("/")

    assert response.status_code == 200
    assert b"Service without description" in response.content
    assert b">None<" not in response.content
