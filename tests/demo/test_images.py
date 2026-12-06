from django.templatetags.static import static

from booking.models import CartItem


def test_service_image_url_fallbacks(make_service):
    service = make_service()
    assert service.image_url == static("images/default.jpg")
    service.static_image = "images/services/haircut.jpg"
    assert service.image_url == static("images/services/haircut.jpg")
    service.image = "services/uploaded.jpg"
    assert service.image_url == "/media/services/uploaded.jpg"


def test_home_and_cart_use_service_image_url(client, customer, make_service):
    service = make_service()
    service.static_image = "images/services/haircut.jpg"
    service.save()
    home = client.get("/")
    assert home.status_code == 200
    assert b'src="/static/images/hero.jpg"' in home.content
    assert b'src="/static/images/services/haircut.jpg"' in home.content
    CartItem.objects.create(user=customer, service=service)
    client.force_login(customer)
    cart = client.get("/cart")
    assert cart.status_code == 200
    assert b'src="/static/images/services/haircut.jpg"' in cart.content
