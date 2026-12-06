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
                    "OTP_BACKEND", "CSRF_TRUSTED_ORIGINS"):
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
        DJANGO_DEBUG="True", DEMO_MODE="False", OTP_BACKEND="demo",
        DATABASE_URL="sqlite:///:memory:",
        CSRF_TRUSTED_ORIGINS="https://example.com, https://demo.example.com",
    )
    assert result["DEMO_MODE"] is False
    assert result["OTP_BACKEND"] == "demo"
    assert result["DATABASES"]["default"]["NAME"] == ":memory:"
    assert result["CSRF_TRUSTED_ORIGINS"] == ["https://example.com", "https://demo.example.com"]
