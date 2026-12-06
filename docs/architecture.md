# Royal Barber — Architecture

Status: **all decisions made, awaiting final approval** (2026-12-06). Part 1 describes the system as it is in `main` today. Part 2 proposes the target architecture for the next round of work. Nothing in Part 2 is built yet. Items marked **Decision needed** are Yash's call.

---

## Part 1 — Current architecture

### 1.1 What the system does

A single-salon booking site. A customer browses services, adds them to a cart, picks a date (next 7 days) and a start time, then pays with Razorpay. The salon's manager sees today's, upcoming and recent bookings, marks them completed or cancelled (with an automatic refund), and adds services and staff. A Gemini chatbot answers FAQs.

Non-functional profile: one salon, tens of bookings a day, one server. Scale is not a concern. **Correctness of money and slot capacity is the main concern.**

### 1.2 Components

```mermaid
flowchart LR
    Browser["Browser<br/>Django templates + vanilla JS (fetch)"]
    subgraph Django["Django 5.2 monolith (gunicorn + WhiteNoise)"]
        dashboard["dashboard<br/>Service model, home page"]
        user["user<br/>CustomUser (phone login), OTP"]
        booking["booking<br/>Cart, Staff, Booking, slot engine"]
        mybooking["mybooking<br/>customer bookings + cancel"]
        payment["payment<br/>Payment, Razorpay order/verify"]
        manager["manager<br/>staff dashboard, refunds"]
        assistant["assistant<br/>Gemini chatbot"]
        contact["contact<br/>contact form"]
    end
    DB[("SQLite<br/>db.sqlite3")]
    Media[("media/ on local disk")]
    Razorpay["Razorpay API"]
    Twilio["Twilio SMS"]
    Gemini["Gemini API"]
    SMTP["Gmail SMTP<br/>(password reset)"]

    Browser --> Django
    Django --> DB
    Django --> Media
    payment --> Razorpay
    manager --> Razorpay
    mybooking --> Razorpay
    user --> Twilio
    assistant --> Gemini
    Django --> SMTP
```

| App | Owns | Key files |
|---|---|---|
| `dashboard` | `Service` (name, price, duration, image); home page | `dashboard/models.py`, `dashboard/views.py` |
| `user` | `CustomUser` (phone is the username), `OTP`; signup / OTP verify / login / logout | `user/models.py`, `user/views.py` |
| `booking` | `CartItem`, `Staff`, `Booking`; slot availability; booking confirmation | `booking/models.py`, `booking/views.py` |
| `mybooking` | Customer booking list and cancellation (+ refund) | `mybooking/views.py` |
| `payment` | `Payment` (Razorpay order ↔ many bookings); create order, verify signature | `payment/models.py`, `payment/views.py` |
| `manager` | Staff dashboard; complete/cancel (+ refund); add service/staff | `manager/views.py` |
| `assistant` | Gemini Q&A with a hard-coded salon prompt | `assistant/views.py` |
| `contact` | `Contact` messages | `contact/views.py` |

Config: `salon_site/settings.py`, secrets via python-decouple from `.env`. Deploy: `Procfile` (gunicorn). No tests, no CI.

### 1.3 Data model

```mermaid
erDiagram
    CustomUser ||--o{ CartItem : has
    CustomUser ||--o{ Booking : makes
    CustomUser ||--o{ Payment : pays
    CustomUser |o--o| Staff : "may be"
    Service ||--o{ CartItem : in
    Service ||--o{ Booking : for
    Staff |o--o{ Booking : "assigned to"
    Payment }o--o{ Booking : covers

    Booking {
        date date
        time slot
        string status "upcoming|pending|completed|canceled|refunded"
        string payment_status "Unpaid|paid|refund_pending|refunded|failed"
        bool is_paid "duplicates payment_status"
        decimal price "snapshot of service price"
        string refund_id
        decimal refund_amount
    }
    Payment {
        string order_id "Razorpay order, unique"
        string payment_id
        string status "created|paid|failed|refund_pending|refunded"
        decimal amount
        string refund_id
    }
```

Notes:
- One `Booking` row per service unit. A cart of "haircut + beard" becomes two back-to-back bookings, each assigned a staff member.
- `pending` means "time has passed but not marked completed". It is set lazily when a booking is saved or listed.
- Payment state lives in three places: `Booking.is_paid`, `Booking.payment_status` and `Payment.status`.

### 1.4 Key flows today

**Booking and payment**

```mermaid
sequenceDiagram
    participant B as Browser
    participant BK as booking
    participant P as payment
    participant R as Razorpay
    B->>BK: GET /cart/slots/?date= (start times that fit cart duration)
    B->>BK: POST /cart/confirm/ {date, slot}
    BK->>BK: lock bookings + staff, assign random free staff per service
    BK-->>B: booking_ids (bookings now exist, status=upcoming, Unpaid)
    B->>P: POST /payments/create_multiple/ {booking_ids, amount}
    P->>R: order.create(amount from browser)
    P-->>B: order_id
    B->>R: Razorpay Checkout popup
    R-->>B: payment_id + signature
    B->>P: POST /payments/verify/<order_id>/ (csrf_exempt)
    P->>R: verify signature
    P->>P: Payment=paid, bookings paid
```

**Slot capacity.** Hours 10:00–21:00 in 30-minute cells. A start time is offered if every cell the cart's total duration covers has at least one free staff member (capacity = active staff count). On confirm, each service unit is assigned a random staff member who has no overlapping booking.

**Sign-up.** Form → OTP generated, stored, sent by Twilio SMS → pending user (including plain-text password) held in the session → OTP verified → user created and logged in. Login afterwards is phone + password; OTP is used only at sign-up.

**Cancel and refund.** The customer (from My Bookings) or the manager cancels → if the latest payment is paid, call Razorpay refund for `booking.price` → booking marked `refund_pending`, or `refunded` if Razorpay reports it processed immediately. Nothing later moves `refund_pending` to `refunded`.

### 1.5 Known problems

Ranked by impact. File references are to `main` at `a1ad7ba`.

| # | Problem | Where | Impact |
|---|---|---|---|
| P1 | Payment amount comes from the browser; no login or ownership check on `create_multiple_payment` | `payment/views.py` | Pay ₹1 for any booking, or pay against someone else's bookings |
| P2 | `add_service` / `add_staff` have no auth check | `manager/views.py`, `salon_site/urls.py` | Anyone can add services and staff |
| P3 | `DEBUG = config("DJANGO_DEBUG")` is a string; `"False"` is truthy | `salon_site/settings.py` | Debug pages in production; `SECRET_KEY` has an insecure default |
| P4 | Bookings are created before payment and never expire | `booking/views.py` `confirm_booking` | Abandoned checkouts hold slots forever |
| P5 | `Payment.save()` marks every linked booking `is_paid=True` on every save | `payment/models.py` | Bookings can show as paid without payment |
| P6 | 1-day cancellation rule enforced only in the template | `mybooking/views.py` `cancel_booking` | Late cancels are refunded |
| P7 | Manager status change is a GET URL | `manager/urls.py` | Cancel + refund can be triggered by a link (CSRF) |
| P8 | Refund status never reconciled; no Razorpay webhook | `payment/` | `refund_pending` forever; a paid-but-browser-closed payment is never recorded |
| P9 | OTP printed to stdout; not single-use; no rate limit; plain-text password in session | `user/views.py` | Account takeover / SMS cost abuse |
| P10 | Slot views count all bookings vs capacity; confirm uses per-staff intervals and includes inactive staff | `booking/views.py` | Offered slots and actual capacity can disagree |
| P11 | Booking logic lives in 450-line view functions; duplicated helpers | `booking/views.py` | Hard to test |
| P12 | `google-generativeai==0.7.2` deprecated; raw exception text returned to users | `assistant/views.py` | Breakage, info leak |
| P13 | AdobeStock preview images in `media/services/` | `media/` | Licensing / watermark risk on a public demo |
| P14 | No tests, no CI, no seed data | — | Nothing proves the above is fixed |

---

## Part 2 — Target architecture (proposal)

### 2.1 Goals

1. Money and capacity are correct, and tests prove it.
2. A reviewer can try the full flow in a hosted demo in under two minutes, without a real phone number or real money.
3. The code reads as deliberate: thin views, logic in services, one source of truth for state.

Non-goals: multi-salon, mobile app, rewriting the front end in a JS framework, microservices.

### 2.2 Shape: same monolith, with a service layer

Keep the Django monolith and the existing apps. Move business rules out of views into plain functions that views call and tests exercise directly.

```mermaid
flowchart TB
    subgraph Views["Views (HTTP only: parse, auth, call service, render/JSON)"]
        V1[booking views]
        V2[payment views + webhook]
        V3[mybooking / manager views]
        V4[user views]
    end
    subgraph Services["Services (pure business rules, unit-tested)"]
        S1["booking/services.py<br/>availability(), hold_slots(), release_expired_holds()"]
        S2["payment/services.py<br/>create_order(), confirm_payment(), refund_booking()"]
        S3["booking/policy.py<br/>can_cancel(), refund_amount()"]
        S4["user/otp.py<br/>OtpSender: Twilio | Console | Demo"]
    end
    subgraph Adapters["Gateways (mocked in tests)"]
        A1[RazorpayGateway]
        A2[Twilio]
        A3[Gemini]
    end
    Views --> Services --> Adapters
```

### 2.3 Booking lifecycle (one state machine)

Replace `is_paid` + `payment_status` + `status` with one explicit state on `Booking`:

```mermaid
stateDiagram-v2
    [*] --> held: confirm slot (hold expires in 10 min)
    held --> confirmed: payment verified (signature or webhook)
    held --> expired: hold timeout
    confirmed --> completed: manager marks done
    confirmed --> cancelled: customer (>24h before) or manager
    cancelled --> refund_pending: refund requested
    refund_pending --> refunded: Razorpay webhook refund.processed
    expired --> [*]
    completed --> [*]
    refunded --> [*]
```

- **Holds fix P4.** Slot capacity counts `held` (unexpired) + `confirmed` + `completed`. Expired holds are ignored by the availability query, so no background worker is required. A management command (`release_expired_holds`) tidies them up and can run on a cron if the host offers one.
- `pending` ("past but not marked") becomes a derived display value, not a stored state.
- `Payment` keeps its own status (`created → paid → refunded`) since one payment covers many bookings.

### 2.4 Payments

- `create_order(user, booking_ids)`: requires login, loads only the user's own `held` bookings, **computes the amount server-side** from `Booking.price` (P1).
- `confirm_payment(order_id, payment_id, signature)`: verifies the signature, is idempotent, moves bookings `held → confirmed` (P5).
- **Webhook** `POST /payments/webhook/`: verified with the Razorpay webhook secret; handles `payment.captured` (browser closed before verify) and `refund.processed` (P8). Same idempotent service functions.
- `refund_booking(booking, actor)`: one implementation used by both customer and manager paths; applies `policy.can_cancel` for customers (P6).
- All Razorpay calls go through a small `RazorpayGateway` wrapper so tests can fake it.

### 2.5 Auth and OTP

- `OtpSender` interface with three backends chosen by setting: `twilio` (real), `console` (local dev), `demo` (OTP is always shown on screen; used by the hosted demo).
- OTPs are hashed, single-use, expire in 5 minutes, max 5 attempts, and resend is rate-limited per phone.
- The pending sign-up stores a hashed password (`make_password`), never plain text (P9).
- Manager endpoints use one `staff_required` decorator, and state changes are POST-only (P2, P7).

### 2.6 Settings and deployment

- `DEBUG = config("DJANGO_DEBUG", default=False, cast=bool)`; no default `SECRET_KEY` outside DEBUG; secure cookies, HSTS and `CSRF_TRUSTED_ORIGINS` when not DEBUG (P3).
- `DATABASE_URL` via `dj-database-url` (optional); defaults to SQLite, which the demo also uses.
- `DEMO_MODE=true` enables: OTP demo backend, a banner ("Demo: Razorpay test mode, use card 4111 1111 1111 1111"), one-click "Try as customer" / "Try as manager" logins, and a `seed_demo` management command that wipes and reseeds services, staff and sample bookings (run on every start in the demo).
- Razorpay **test keys only** in the demo.
- Service images replaced with AI-generated photos committed under `static/images/` (P13; see open decision 4).

**Decision needed — hosting.** Options, all with a free or near-free tier:

| Option | Pros | Cons |
|---|---|---|
| **Render** (web service + Postgres) | Procfile-style, simple, has cron jobs | Free web service sleeps (≈30 s cold start); free Postgres expires after 30 days |
| **Railway** | Fast deploys, no sleep, Postgres add-on | Trial credit, then ~$5/month |
| **Fly.io** | No sleep with a small machine, volumes for SQLite | More setup (Dockerfile, fly.toml) |
| **PythonAnywhere** | Free, made for Django, always on | Outbound HTTP allow-list on free tier (Razorpay/Gemini may be blocked); no Postgres on free |

**Decided: Render free web service.** Consequences, as proposed design:

- **Database: SQLite on Render's ephemeral disk, not Postgres.** Free Render Postgres expires after 30 days and cron jobs aren't free. A free instance spins down after ~15 minutes idle and starts with a fresh disk, so the start command runs `migrate && seed_demo && gunicorn`. Every cold start is a clean demo — that *is* the nightly reset. `DATABASE_URL` stays supported for anyone running it for real.
- Uploaded service images in the demo are also ephemeral; seed images ship in the repo under `static/`.
- The README states the ~30 s cold start.
- Config lives in `render.yaml` (Blueprint) so the deploy is reproducible; secrets are set in the Render dashboard, never committed.

### 2.7 Assistant

Move to the current `google-genai` SDK. Load services and prices from the `Service` table into the prompt instead of hard-coding them. Return a generic error message to users and log the detail. Add a simple per-session rate limit. With `DEMO_MODE` and no key, return a canned reply so the demo never breaks.

### 2.8 Testing strategy

| Layer | What | Tool |
|---|---|---|
| Unit | Availability engine (capacity, durations, closing time, lead time, holds), cancellation policy, OTP rules | `pytest` + `pytest-django` |
| Service | `hold_slots` concurrency (two users, one seat), `create_order` amount + ownership, `confirm_payment` idempotency, webhook signature, refund paths | pytest with a fake `RazorpayGateway` |
| View | Auth on every endpoint (anon / customer / staff matrix), POST-only state changes | Django test client |
| Smoke | Full flow against Razorpay test mode, done by hand before each demo deploy | manual checklist in README |

CI: GitHub Actions runs `pytest` and `ruff` on every push and PR.

### 2.9 What would change at larger scale (not now)

- Postgres row locks or an exclusion constraint for capacity, instead of `select_for_update` over a whole day.
- A task queue (Celery/RQ) for SMS, refunds and hold expiry.
- Multi-salon: `Salon` tenant FK on Service/Staff/Booking.
- Per-staff working hours and breaks instead of a global 10:00–21:00.

---

## Open decisions

1. ~~Hosting~~ — **Decided: Render free**, SQLite reseeded on each cold start (2.6).
2. ~~State machine vs fix in place~~ — **Decided: single state machine.** See [ADR-0001](adr/0001-booking-state-machine.md).
3. ~~Repo rename~~ — **Done 2026-12-06:** now `github.com/Yashkhurana13/royal-barber`. GitHub redirects the old URL; resume, portfolio and profile README links should still be updated.
4. ~~Images~~ — **Decided: AI-generated photos** via the Gemini image API. A one-off script (`scripts/generate_images.py`) reads `GEMINI_API_KEY` from the environment, generates ~10 images (8 services, hero banner, fallback) into `static/images/`, and Yash runs it locally; the images are committed, the key never is. All 9 files in `media/services/` are removed (AdobeStock previews and two images copied from other salons' sites).
