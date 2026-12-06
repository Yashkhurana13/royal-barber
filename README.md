# Royal Barber

A booking platform for a barber salon. Customers pick a service and a time slot, sign in with an OTP, pay online with Razorpay, and get help from an AI assistant. The salon manages bookings, services and refunds from its own dashboard.

**Live demo:** https://royalbarber.yashkhurana.dev — click *Try as customer* or *Try as manager*. Payments run in Razorpay test mode. The free server sleeps when idle, so the first load can take about a minute.

![Home page with the hero and the demo banner](docs/screenshots/home.jpg)

| Services | Pick a time (free chairs per slot) |
|---|---|
| ![Service cards with duration and price](docs/screenshots/services.jpg) | ![Time slots showing free and taken chairs](docs/screenshots/cart-slots.jpg) |
| **My bookings (10-minute hold, Pay now)** | **Manager dashboard** |
| ![Held bookings with a countdown bar and Pay now](docs/screenshots/my-bookings.jpg) | ![Dashboard with today's and upcoming bookings](docs/screenshots/dashboard.jpg) |

<img src="docs/screenshots/dashboard-mobile.jpg" alt="Dashboard on a phone, bookings shown as cards" width="280">

## Features

- **Time-slot booking:** a slot closes once every available staff member is booked
- **OTP sign-in** (Twilio)
- **Online payments and refunds** through Razorpay
- **Customer dashboard:** upcoming and past bookings
- **Manager dashboard:** bookings, services and refunds
- **AI support assistant** powered by Gemini that answers customer questions
- **Contact form**

## Tech stack

Django 5.2 · Python 3.12 · SQLite · Razorpay · Twilio · Gemini API · WhiteNoise · Gunicorn

## App layout

| App | What it does |
|---|---|
| `booking` | Services, time slots and the booking flow |
| `payment` | Razorpay checkout, verification and refunds |
| `user` | OTP sign-in and profiles |
| `mybooking` | The customer's bookings |
| `manager`, `dashboard` | Salon admin views |
| `assistant` | The Gemini support assistant |
| `contact` | Contact form |

## Run it locally

```sh
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env    # optional keys; use only Razorpay test keys
export DJANGO_DEBUG=True OTP_BACKEND=console
python manage.py migrate
pytest
python manage.py runserver
```

Then open http://localhost:8000. Signup OTPs are printed to the console. Set your
own Razorpay test keys in `.env` to try checkout.

## Live demo

URL: `https://<render-service-name>.onrender.com` (placeholder until deployed).

The free Render service may take ~30 s to wake up after being idle. Use **Try as
customer** or **Try as manager** to explore without signing up. Payments use
Razorpay test mode: card **4111 1111 1111 1111**, any future expiry and any CVV,
or UPI **success@razorpay**. No real money is charged.

SQLite and uploaded images live on Render's ephemeral disk. Every server start
runs migrations and `seed_demo`, resetting demo data while preserving superusers.
The [Render Blueprint](render.yaml) defines the service; enter Razorpay **test**
keys, the webhook secret and the optional Gemini key in Render, never in source.
Seed images use the paths defined in `scripts/image_prompts.py`; generate them
with `scripts/generate_images.py` before deploying.

To try demo mode locally after the setup above:

```sh
export DEMO_MODE=True OTP_BACKEND=demo
python manage.py seed_demo
python manage.py runserver
```

`seed_demo` deletes existing bookings, payments, carts, OTPs, contacts, staff,
services and non-superuser accounts. Demo accounts have unusable passwords;
use the demo buttons. Demo signup displays its OTP on screen.

## Tests

```sh
ruff check .
pytest -q
DJANGO_DEBUG=True python manage.py makemigrations --check --dry-run
DJANGO_DEBUG=True python manage.py check
```

Tests configure their own database and environment; no `.env`, credentials or
network access are needed. Coverage includes booking capacity and holds,
payments, refunds, OTPs, manager permissions, assistant fallbacks and demo mode.

## Status

Demo setup and automated tests are included. Deployed on Render's free plan at https://royalbarber.yashkhurana.dev; demo data is reseeded on every start.
