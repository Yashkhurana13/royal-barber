import importlib

import pytest
from django.core.checks import run_checks
from django.test import override_settings
from django.urls import clear_url_caches, resolve, reverse


@pytest.mark.parametrize("name, args, expected", [
    ("home", [], "/"),
    ("usersignup", [], "/user/signup"),
    ("verify_otp", [], "/user/verify_otp"),
    ("userlogin", [], "/user/login"),
    ("userlogout", [], "/user/logout"),
    ("current_user", [], "/user/current_user"),
    ("view_cart", [], "/cart"),
    ("add_to_cart", [7], "/cart/add/7/"),
    ("remove_from_cart", [7], "/cart/item/7/remove/"),
    ("update_cart_item", [7], "/cart/item/7/update/"),
    ("confirm_booking", [], "/cart/confirm/"),
    ("slots_api", [], "/cart/slots/"),
    ("my_bookings", [], "/booking"),
    ("cancel_booking", [7], "/booking/7/cancel/"),
    ("create_multiple_payment", [], "/payments/create_multiple/"),
    ("verify_payment", ["order_test"], "/payments/verify/order_test/"),
    ("payment_webhook", [], "/payments/webhook/"),
    ("contact", [], "/contact"),
    ("password_reset", [], "/password-reset/"),
    ("password_reset_done", [], "/password-reset/done/"),
    ("password_reset_confirm", ["uid", "token"], "/reset/uid/token/"),
    ("password_reset_complete", [], "/reset/done/"),
    ("dashboard", [], "/dashboard/"),
    ("manager_complete_booking", [7], "/dashboard/booking/7/complete/"),
    ("manager_cancel_booking", [7], "/dashboard/booking/7/cancel/"),
    ("add_service", [], "/add-service/"),
    ("add_staff", [], "/add-staff/"),
    ("assistant_ask", [], "/ai/ask"),
    ("demo_login", ["customer"], "/demo/login/customer/"),
    ("demo_login", ["manager"], "/demo/login/manager/"),
])
def test_named_urls_keep_exact_paths(name, args, expected):
    assert reverse(name, args=args) == expected
    assert resolve(expected).url_name == name


def test_url_checks_have_no_leading_slash_warnings():
    assert not [issue for issue in run_checks(tags=["urls"]) if issue.id == "urls.W002"]


@pytest.mark.django_db
@pytest.mark.parametrize("debug, demo, expected", [
    (True, False, 200), (False, True, 200), (False, False, 404),
])
def test_media_served_in_debug_or_demo_only(client, tmp_path, debug, demo, expected):
    from salon_site import urls

    (tmp_path / "uploaded.jpg").write_bytes(b"demo uploaded image")
    try:
        with override_settings(DEBUG=debug, DEMO_MODE=demo, MEDIA_ROOT=tmp_path):
            importlib.reload(urls)
            clear_url_caches()
            response = client.get("/media/uploaded.jpg")
            assert response.status_code == expected
            if expected == 200:
                assert b"".join(response.streaming_content) == b"demo uploaded image"
    finally:
        importlib.reload(urls)
        clear_url_caches()
