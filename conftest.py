"""Set deterministic test configuration before pytest-django initializes Django."""
import os

import django


os.environ["DJANGO_SETTINGS_MODULE"] = "salon_site.settings"
os.environ["DJANGO_DEBUG"] = "True"
os.environ["DJANGO_SECRET_KEY"] = "test-only-secret-key"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["DJANGO_ALLOWED_HOSTS"] = "localhost,testserver"
os.environ["DEMO_MODE"] = "False"
os.environ["OTP_BACKEND"] = "console"
# Never use credentials from the shell or a developer's .env in tests.
for name in (
    "RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET",
    "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_PHONE_NUMBER",
    "GEMINI_API_KEY", "EMAIL_HOST_USER", "EMAIL_HOST_PASSWORD",
):
    os.environ[name] = ""

# Initialize after the environment is set, before child conftests import models.
django.setup()
