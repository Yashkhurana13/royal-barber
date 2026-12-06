from pathlib import Path

from django.core.management import call_command
from django.templatetags.static import static

from booking.models import CartItem


def test_production_home_with_collected_manifest_images(
    client, settings, tmp_path, make_service,
):
    settings.DEBUG = False
    settings.STATIC_ROOT = tmp_path / "staticfiles"
    settings.STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    }
    settings.DEMO_MODE = True
    call_command("seed_demo", verbosity=0)
    settings.DEMO_MODE = False
    make_service(name="Service without an image")
    call_command("collectstatic", interactive=False, verbosity=0)

    paths = [
        "images/hero.jpg", "images/default.jpg",
        "images/services/haircut.jpg", "images/services/beard-trim.jpg",
        "images/services/facial.jpg", "images/services/hair-wash.jpg",
        "images/services/shaving.jpg", "images/services/hair-colour.jpg",
        "images/services/kids-haircut.jpg", "images/services/groom-package.jpg",
    ]
    missing = [path for path in paths if not (Path(settings.BASE_DIR) / "static" / path).is_file()]
    assert not missing, f"Missing static image files: {', '.join(missing)}"
    assert all((settings.STATIC_ROOT / path).is_file() for path in paths)

    response = client.get("/")

    assert response.status_code == 200
    html = response.content.decode()
    assert "/media/services/" not in html
    for path in paths:
        assert f'src="{static(path)}"' in html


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
