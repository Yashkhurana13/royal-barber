import runpy
from pathlib import Path

import decouple
import pytest
from django.core.exceptions import ImproperlyConfigured


@pytest.fixture
def reload_settings(monkeypatch):
    # Read only the supplied environment, never a developer's .env file.
    monkeypatch.setattr(decouple, "config", decouple.Config(decouple.RepositoryEmpty()))

    def load(**env):
        for key in ("DJANGO_DEBUG", "DJANGO_SECRET_KEY", "DATABASE_URL", "DEMO_MODE",
                    "OTP_BACKEND", "DJANGO_ALLOWED_HOSTS", "CSRF_TRUSTED_ORIGINS"):
            monkeypatch.delenv(key, raising=False)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        return runpy.run_path(str(Path(__file__).resolve().parents[1] / "salon_site/settings.py"))

    return load


def test_debug_false_string_is_false(reload_settings):
    assert reload_settings(DJANGO_DEBUG="False", DJANGO_SECRET_KEY="test-key")["DEBUG"] is False


@pytest.mark.parametrize("secret", [None, ""])
def test_missing_secret_key_raises_when_not_debug(reload_settings, secret):
    env = {"DJANGO_DEBUG": "False"}
    if secret is not None:
        env["DJANGO_SECRET_KEY"] = secret
    with pytest.raises(ImproperlyConfigured):
        reload_settings(**env)


def test_debug_allows_development_key(reload_settings):
    result = reload_settings(DJANGO_DEBUG="True")
    assert result["SECRET_KEY"] == "dev-insecure-key"
    assert result["OTP_BACKEND"] == "console"


def test_production_defaults_are_secure(reload_settings):
    result = reload_settings(DJANGO_SECRET_KEY="test-key")
    assert result["DEBUG"] is False
    assert result["SESSION_COOKIE_SECURE"] is True
    assert result["CSRF_COOKIE_SECURE"] is True
    assert result["SECURE_PROXY_SSL_HEADER"] == ("HTTP_X_FORWARDED_PROTO", "https")
    assert result["SECURE_HSTS_SECONDS"] == 3600
    assert result["OTP_BACKEND"] == "twilio"
    assert result["DEMO_MODE"] is False
    assert result["CSRF_TRUSTED_ORIGINS"] == []
    assert result["DATABASES"]["default"]["ENGINE"] == "django.db.backends.sqlite3"


def test_environment_settings_are_parsed(reload_settings):
    result = reload_settings(
        DJANGO_DEBUG="True", DEMO_MODE="True", OTP_BACKEND="demo",
        DATABASE_URL="sqlite:///:memory:",
        CSRF_TRUSTED_ORIGINS="https://example.com, https://demo.example.com",
    )
    assert result["DEMO_MODE"] is True
    assert result["OTP_BACKEND"] == "demo"
    assert result["DATABASES"]["default"]["NAME"] == ":memory:"
    assert result["CSRF_TRUSTED_ORIGINS"] == ["https://example.com", "https://demo.example.com"]


@pytest.mark.parametrize("debug", ["True", "False"])
@pytest.mark.parametrize("demo_mode", [None, "False"])
def test_demo_otp_backend_requires_demo_mode(reload_settings, debug, demo_mode):
    env = {"DJANGO_DEBUG": debug, "DJANGO_SECRET_KEY": "test-key", "OTP_BACKEND": "demo"}
    if demo_mode is not None:
        env["DEMO_MODE"] = demo_mode
    with pytest.raises(ImproperlyConfigured, match="DEMO_MODE"):
        reload_settings(**env)


def test_demo_otp_backend_allowed_in_production_demo(reload_settings):
    result = reload_settings(
        DJANGO_DEBUG="False", DJANGO_SECRET_KEY="test-key", DEMO_MODE="True", OTP_BACKEND="demo",
    )
    assert result["OTP_BACKEND"] == "demo"
    assert result["DEMO_MODE"] is True


@pytest.mark.parametrize("separator", [",", ", "])
def test_render_custom_domain_settings(reload_settings, separator):
    result = reload_settings(
        DJANGO_SECRET_KEY="test-key",
        DJANGO_ALLOWED_HOSTS=separator.join([".onrender.com", "royalbarber.yashkhurana.dev"]),
        CSRF_TRUSTED_ORIGINS=separator.join([
            "https://*.onrender.com", "https://royalbarber.yashkhurana.dev",
        ]),
    )
    assert "royalbarber.yashkhurana.dev" in result["ALLOWED_HOSTS"]
    assert "https://royalbarber.yashkhurana.dev" in result["CSRF_TRUSTED_ORIGINS"]
