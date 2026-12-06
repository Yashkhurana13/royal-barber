# Royal Barber

A booking platform for a barber salon. Customers pick a service and a time slot, sign in with an OTP, pay online with Razorpay, and get help from an AI assistant. The salon manages bookings, services and refunds from its own dashboard.

<!-- Add 2–3 screenshots here: booking page, customer dashboard, admin dashboard. -->

## Features

- **Time-slot booking:** a slot closes once every available staff member is booked
- **OTP sign-in** (Twilio)
- **Online payments and refunds** through Razorpay
- **Customer dashboard:** upcoming and past bookings
- **Manager dashboard:** bookings, services and refunds
- **AI support assistant** powered by Gemini that answers customer questions
- **Contact form**

## Tech stack

Django 5.2 · Python · MySQL (SQLite works locally) · Razorpay · Twilio · Gemini API · WhiteNoise · Gunicorn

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
pip install -r requirements.txt
cp .env.example .env    # fill in your own keys (Razorpay test keys work)
python manage.py migrate
python manage.py runserver
```

Then open http://localhost:8000.

## Status

Feature-complete as a portfolio project; not running in production. Next steps: automated tests and a hosted demo.
