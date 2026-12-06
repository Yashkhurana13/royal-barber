# Royal Barber Hardening and Live Demo Implementation Plan

> **For agentic workers:** Each task is dispatched to Codex in its own git worktree (see the user's global CLAUDE.md). Steps use checkbox (`- [ ]`) syntax. Read the spec before starting your task.

**Goal:** Fix the money, capacity and auth bugs behind one booking state machine, prove the fixes with tests, and ship a hosted demo on Render that a reviewer can try in two minutes.

**Architecture:** Keep the Django monolith and its apps. Move business rules out of the views into plain service modules (`booking/services.py`, `payment/services.py`, `payment/refunds.py`, `user/otp.py`). All Razorpay calls go through `payment/gateway.py` so tests use a fake. One `Booking.state` field replaces `status`, `payment_status` and `is_paid`.

**Tech Stack:** Python 3.12, Django 5.2, SQLite (`DATABASE_URL` optional), Razorpay (test mode), Twilio, `google-genai`, pytest + pytest-django + time-machine, ruff, GitHub Actions, Render.

**Spec:** `docs/architecture.md` (Part 2) and `docs/adr/0001-booking-state-machine.md`.

## Global Constraints

- Python 3.12. Django stays on 5.2.x.
- No secret is ever committed. `.env` stays ignored. Use only Razorpay **test** keys anywhere in docs, CI or the demo.
- Git identity for commits is whatever the repo's local config already has. Don't change it.
- `pytest` and `ruff check .` must pass from a clean checkout with **no `.env` file present**.
- Views stay thin: they parse the request, check auth, call a service and render the response. Business rules live in services.
- Booking states are exactly: `held`, `confirmed`, `completed`, `expired`, `cancelled`, `refund_pending`, `refunded`.
- Allowed transitions: `held→confirmed`, `held→expired`, `confirmed→completed`, `confirmed→cancelled`, `cancelled→refund_pending`, `refund_pending→refunded`. Nothing else.
- Hold length: `settings.BOOKING_HOLD_MINUTES = 10`. Opening hours 10:00–21:00, 30-minute grid, 15-minute lead time today, 7 bookable days. These are the current values; keep them.
- Customers can cancel only a `confirmed` booking, and only more than 24 hours before its start. Managers can cancel any `confirmed` booking.
- Every state-changing endpoint is POST-only and CSRF-protected, except the Razorpay webhook (it checks its signature instead).
- User-facing error messages never include exception text. Log the detail with `logging`.
- Codex model flags per task follow the global CLAUDE.md table. Each task names its flags.

## Review Focus

1. **Payment completes after the hold expired.** A customer takes 12 minutes in Checkout. Expected: if the bookings are already `expired`, the payment is refunded in full and the customer sees "Your hold expired, so we refunded your payment. Please book again." No booking becomes `confirmed`. Test in Task 4.
2. **Browser verify and webhook both arrive** (in either order, or twice). Expected: the bookings are confirmed once, and nothing errors or double-counts. Test in Task 4.
3. **Direct POST to cancel someone else's booking, or a late cancel.** Expected: 404 for another user's booking; for one within 24 hours, an error message, no refund call, and the booking stays `confirmed`. Test in Task 5.
4. **Razorpay refund call fails.** Expected: the booking stays `confirmed`, nothing is half-written, and the user sees "Refund could not be started. Please try again or contact us." Test in Task 5.
5. **Staff with no linked user account, or deactivated staff.** Expected: a `Staff` row with `user=None` and `is_active=True` counts toward capacity; `is_active=False` doesn't, and isn't assigned. Test in Task 2.

---

## Dependency waves

| Wave | Tasks (parallel within a wave) | Needs |
|---|---|---|
| 1 | Task 1 Foundation | — |
| 2 | Task 2 State machine · Task 3 OTP · Task 6 Assistant · Task 7 Image script | Task 1 merged |
| 3 | Task 4 Payments · Task 5 Refunds & manager auth | Task 2 merged (Task 4 also needs nothing from Task 5, and vice versa) |
| 4 | Task 8 Demo mode & Render deploy | Tasks 2–7 merged; Yash has run the image script |
| 5 | Verification, review, screenshots, README (Claude, not Codex) | All merged |

File ownership per wave is disjoint. Wave 2: Task 2 owns `booking/`, `mybooking/`, `manager/`, `payment/models.py` and the booking templates. Task 3 owns `user/` and the auth JS in `templates/base.html`. Task 6 owns `assistant/` and `requirements.txt`. Task 7 owns `scripts/` and `static/images/`. Wave 3: Task 4 owns `payment/` (except `payment/refunds.py`) and `templates/cart.html`. Task 5 owns `payment/refunds.py`, `booking/policy.py`, `mybooking/`, `manager/`, `salon_site/urls.py` and the dashboard and My Bookings templates.

---

### Task 1: Foundation: settings, test harness, gateway, CI

Flags: none (default model). Implements spec §2.6 (settings) and §2.8 (tests, CI); fixes P3.

**Files:**
- Modify: `salon_site/settings.py`, `requirements.txt`, `.env.example`, `.gitignore`, and any file `ruff` flags
- Create: `requirements-dev.txt`, `pyproject.toml`, `conftest.py` (repo root), `tests/__init__.py`, `tests/conftest.py`, `tests/fakes.py`, `tests/test_settings.py`, `tests/test_smoke.py`, `payment/gateway.py`, `.github/workflows/ci.yml`
- Delete: the empty per-app `tests.py` files

**Interfaces:**
- Produces settings: `DEBUG` (bool), `DEMO_MODE` (bool, default False), `OTP_BACKEND` (`"twilio" | "console" | "demo"`; default `"console"` when DEBUG, else `"twilio"`), `BOOKING_HOLD_MINUTES = 10`, `RAZORPAY_WEBHOOK_SECRET` (default `""`), `GEMINI_MODEL` (default `"gemini-2.5-flash"`), `CSRF_TRUSTED_ORIGINS` (CSV env, default empty).
- Produces `payment/gateway.py`:
  - `class GatewayError(Exception)`, `class SignatureError(GatewayError)`
  - `class RazorpayGateway`:
    - `create_order(amount_paise: int, receipt: str) -> dict`
    - `verify_payment_signature(order_id: str, payment_id: str, signature: str) -> None` (raises `SignatureError`)
    - `verify_webhook_signature(body: bytes, signature: str) -> None` (raises `SignatureError`)
    - `refund(payment_id: str, amount_paise: int) -> dict` (raises `GatewayError` on any Razorpay failure)
  - `get_gateway() -> RazorpayGateway`: the single place tests monkeypatch.
- Produces `tests/fakes.py`: `FakeGateway`, same methods. It records calls in `.calls`, returns `{"id": "order_test_N", ...}` and `{"id": "rfnd_test_N", "status": "processed"}`, and has flags `fail_refund: bool` and `bad_signature: bool`.
- Produces fixtures in `tests/conftest.py`: `customer`, `other_customer`, `manager_user` (is_staff), `make_service(name="Haircut", price=Decimal("199"), minutes=25)`, `make_staff(n=1, with_user=False)`, `fake_gateway` (monkeypatches `payment.gateway.get_gateway`), and `now` (time-machine travel to 2026-12-07 09:00 Asia/Kolkata).

- [ ] **Step 1: Write the failing tests** `tests/test_settings.py` and `tests/test_smoke.py`

```python
def test_debug_false_string_is_false(monkeypatch):  # reload settings module with DJANGO_DEBUG="False"
    assert settings_module.DEBUG is False
def test_missing_secret_key_raises_when_not_debug(monkeypatch):
    with pytest.raises(ImproperlyConfigured): reload_settings(DJANGO_DEBUG="False", DJANGO_SECRET_KEY="")
def test_home_page_renders(client, make_service):
    make_service(); assert client.get("/").status_code == 200
```

- [ ] **Step 2: Run** `pytest -q` → FAIL. On `main`, `"False"` is truthy and `pytest` isn't installed yet.
- [ ] **Step 3: Implement the settings.**
  - `config("DJANGO_DEBUG", default=False, cast=bool)`.
  - `SECRET_KEY`: if it's empty, use `"dev-insecure-key"` when DEBUG; otherwise raise `ImproperlyConfigured`.
  - `DATABASES["default"] = dj_database_url.config(default=f"sqlite:///{BASE_DIR/'db.sqlite3'}")`.
  - When not DEBUG: `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO","https")`, `SECURE_HSTS_SECONDS=3600`.
  - Add a console `LOGGING` config.
  - Add the new settings listed under Interfaces and document each in `.env.example`.
  - The root `conftest.py` sets the test env (DEBUG on, an in-memory or temp DB) so tests need no `.env`.
- [ ] **Step 4: Add `payment/gateway.py`, `tests/fakes.py`, `tests/conftest.py`.** `requirements.txt` gets `dj-database-url`. `requirements-dev.txt` is `-r requirements.txt` plus `pytest`, `pytest-django`, `time-machine` and `ruff`. `pyproject.toml` configures pytest-django and ruff: rules `E9,F`, migrations excluded.
- [ ] **Step 5: Fix every ruff finding** (unused and duplicate imports, redefinitions). Don't change behaviour.
- [ ] **Step 6: Add `.github/workflows/ci.yml`.** It runs on push and PR: Python 3.12, `pip install -r requirements-dev.txt`, `ruff check .`, `pytest -q`.
- [ ] **Step 7: Run** `ruff check . && pytest -q` → all pass with no `.env`.
- [ ] **Step 8: Commit** `chore: settings hardening, test harness, Razorpay gateway, CI`

---

### Task 2: Booking state machine, holds and availability

Flags: `--effort xhigh`. Implements ADR-0001 and spec §2.3; fixes P4, P5, P10, P11.

**Files:**
- Create: `booking/state.py`, `booking/services.py`, `booking/management/commands/release_expired_holds.py`, `booking/migrations/00NN_booking_state.py` (schema + data migration), `tests/booking/test_state.py`, `tests/booking/test_availability.py`, `tests/booking/test_holds.py`, `tests/booking/test_views.py`
- Modify: `booking/models.py`, `booking/views.py`, `payment/models.py` (drop the `save()` side effect), `mybooking/views.py` and `manager/views.py` (read `state` only; behaviour otherwise unchanged until Task 5), `templates/cart.html`, `templates/my_booking.html`, `templates/booking_table.html`, `templates/admin.html` (show state labels)

**Interfaces:**
- Consumes: Task 1 fixtures, `settings.BOOKING_HOLD_MINUTES`.
- Produces `booking/state.py`:
  - `class BookingState(models.TextChoices)` with the 7 states from Global Constraints
  - `ALLOWED: dict[str, set[str]]`
  - `class IllegalTransition(Exception)`
  - `transition(booking: Booking, to: str, *, save: bool = True) -> Booking`
- Produces on `Booking`: `state` (CharField, choices `BookingState`, db_index), `hold_expires_at` (DateTimeField, null), `display_status` (property: `"Awaiting completion"` when `state == confirmed` and the start time has passed, otherwise the state's label), `scheduled_datetime()` (kept). Removed: `status`, `payment_status`, `is_paid`, `refresh_runtime_status`, and the status logic in `save()`.
- Produces `booking/services.py`:
  - `class SlotUnavailable(Exception)`
  - `active_bookings(now: datetime | None = None) -> QuerySet[Booking]`: `confirmed`, `completed`, or `held` with `hold_expires_at > now`
  - `capacity() -> int`: `Staff` with `is_active=True` and (`user` is null or `user.is_active`)
  - `available_start_times(day: date, duration: timedelta, now: datetime | None = None) -> list[dict]`: dicts `{"time": time, "remaining": int}`; only start times that fit
  - `hold_slots(user, day: date, start: time, now: datetime | None = None) -> list[Booking]`: builds back-to-back `held` bookings from the user's cart, assigns a free active staff member to each, sets `hold_expires_at`, clears the cart, all in one `transaction.atomic()`; raises `SlotUnavailable`
  - `expire_holds(now: datetime | None = None) -> int`
- `confirm_booking` view returns `{"success": true, "booking_ids": [...], "hold_expires_at": iso}` (the payment step needs the ids).

- [ ] **Step 1: Write failing tests.**

```python
# test_state.py
def test_every_allowed_transition_succeeds(booking_in_each_state): ...
def test_illegal_transition_raises():  # held→completed, completed→cancelled, refunded→confirmed
    with pytest.raises(IllegalTransition): transition(held_booking, "completed")
# test_availability.py
def test_slot_full_when_all_staff_busy(now)            # 1 staff, confirmed 10:00–10:30 → 10:00 absent
def test_expired_hold_frees_slot(now)                  # held with hold_expires_at < now → 10:00 present
def test_unexpired_hold_blocks_slot(now)
def test_cancelled_and_refunded_do_not_block(now)
def test_staff_without_user_counts_toward_capacity()   # Review Focus 5
def test_inactive_staff_not_counted_nor_assigned()     # Review Focus 5
def test_session_must_end_by_closing(now)              # 120-min cart → no start after 19:00
def test_today_respects_15_min_lead(now)               # at 09:50 → 10:00 absent, 10:30 present
# test_holds.py
def test_hold_creates_back_to_back_held_bookings(now)  # haircut 25m + beard 20m at 11:00 → 11:00, 11:25
def test_hold_sets_expiry_10_minutes(now)
def test_second_user_cannot_hold_last_seat(now)        # 1 staff: user A holds 11:00, user B → SlotUnavailable
def test_hold_clears_cart(now)
def test_expire_holds_moves_only_past_due(now)
# test_views.py
def test_confirm_booking_requires_post_and_login(client)
def test_payment_save_does_not_touch_bookings()        # P5 regression
```

- [ ] **Step 2: Run** `pytest tests/booking -q` → FAIL (`ImportError: booking.state`).
- [ ] **Step 3: Implement `booking/state.py` and the model change.** The schema migration adds `state` and `hold_expires_at`. A `RunPython` data migration then maps old rows:
  - paid (`payment_status="paid"`) upcoming or pending → `confirmed`
  - unpaid upcoming or pending → `expired`
  - `completed` → `completed`
  - `canceled` with `refund_id` → `refunded` if `payment_status="refunded"`, else `refund_pending`
  - other `canceled` → `cancelled`

  A final migration removes the three old fields.
- [ ] **Step 4: Implement `booking/services.py`.** Fold `iter_slot_times`, `_overlaps`, `start_cells_that_fit` and `slots_with_status_duration_aware` from `booking/views.py` into it, and delete the duplicates and the unused `get_available_slots`. Staff assignment uses per-staff intervals from `active_bookings`. A booking with `staff=None` still uses up one seat in the capacity check.
- [ ] **Step 5: Rewire the views** `view_cart`, `slots_api` and `confirm_booking` to call the services. Update `mybooking`, `manager` and the templates to read `state` / `display_status`. Add the `release_expired_holds` command, which calls `expire_holds()` and prints the count.
- [ ] **Step 6: Run** `ruff check . && pytest -q` → all pass. Run `python manage.py migrate` on a copy of a DB with old-style rows; the mapping is covered by a migration test using `django_db` + `MigrationExecutor`, or by checking manually.
- [ ] **Step 7: Commit** `feat: single booking state machine with expiring slot holds`

---

### Task 3: OTP sign-up hardening

Flags: `--effort xhigh`. Implements spec §2.5; fixes P9.

**Files:**
- Create: `user/otp.py`, `user/phone.py`, `user/migrations/00NN_otp_hash.py`, `tests/user/test_otp.py`, `tests/user/test_signup_views.py`
- Modify: `user/models.py`, `user/views.py`, `templates/base.html` (signup/OTP JS only: show `demo_otp` when present)

**Interfaces:**
- Consumes: `settings.OTP_BACKEND`.
- Produces `user/phone.py`: `normalize_phone(raw: str) -> str` (strips spaces and dashes, prefixes `+91` when there's no `+`).
- Produces `user/otp.py`:
  - `class OtpSender(Protocol): send(phone: str, code: str) -> None`
  - `TwilioSender`, `ConsoleSender` (logs at INFO; refuses to run unless DEBUG), `DemoSender` (no-op)
  - `get_sender() -> OtpSender`
  - `class OtpRateLimited(Exception)`
  - `issue_otp(phone: str) -> str`: returns the plain code; raises `OtpRateLimited` after 3 issues per phone in 15 minutes
  - `verify_otp(phone: str, code: str) -> bool`
- `OTP` model fields: `phone`, `code_hash`, `created_at`, `attempts` (default 0), `used_at` (null). Rules: 5-minute expiry, at most 5 attempts, single use. Only the latest unused OTP for a phone is valid.
- Signup JSON: `{"success": true, "otp_required": true}`, plus `"demo_otp": "<code>"` only when `OTP_BACKEND == "demo"`.

- [ ] **Step 1: Write failing tests.**

```python
def test_otp_stored_hashed(db): code = issue_otp("+919000000001"); assert OTP.objects.get().code_hash != code
def test_otp_single_use(db): code = issue_otp(p); assert verify_otp(p, code); assert not verify_otp(p, code)
def test_otp_expires_after_5_minutes(db, time_machine)
def test_otp_locks_after_5_wrong_attempts(db)      # 6th try with the right code → False
def test_older_otp_invalid_after_reissue(db)
def test_issue_rate_limited_after_3_in_15_min(db)  # 4th → OtpRateLimited
def test_signup_never_prints_or_logs_code_with_twilio_backend(client, settings, caplog, capsys)
def test_pending_signup_password_is_hashed_in_session(client)  # session["pending_user"]["password"] startswith "pbkdf2_"
def test_verify_creates_user_who_can_log_in_with_original_password(client)
def test_demo_backend_returns_demo_otp(client, settings)
def test_signup_rejects_duplicate_phone_after_normalization(client)  # "90000 00001" vs "+919000000001"
```

- [ ] **Step 2: Run** `pytest tests/user -q` → FAIL.
- [ ] **Step 3: Implement** `user/phone.py`, `user/otp.py` and the migration. Old OTP rows can be deleted in the migration, since they're short-lived.
- [ ] **Step 4: Rewire `user/views.py`.**
  - Remove `print(otp_code)`.
  - Store `make_password(password)` in the session.
  - On verify, create the user and assign the stored hash to `user.password` directly.
  - Return a generic `"Could not send OTP. Please try again."` on a sender failure and log the detail.
  - Make `userlogout` return JSON only, and drop the stray `redirect()` call.
- [ ] **Step 5: Update the `base.html` OTP modal JS** to prefill or show `demo_otp` in a hint line ("Demo OTP: 123456").
- [ ] **Step 6: Run** `ruff check . && pytest -q` → pass.
- [ ] **Step 7: Commit** `feat: hashed single-use OTPs with pluggable sender and rate limit`

---

### Task 4: Server-side payments and Razorpay webhook

Flags: `--effort xhigh`. Implements spec §2.4 (orders, confirm, webhook); fixes P1, P8 (payment half).

**Files:**
- Create: `payment/services.py` (replaces the current one-function file), `tests/payment/test_create_order.py`, `tests/payment/test_confirm.py`, `tests/payment/test_webhook.py`, `tests/payment/test_views.py`
- Modify: `payment/views.py`, `payment/urls.py`, `templates/cart.html` (payment JS)

**Interfaces:**
- Consumes: `transition`, `BookingState` (Task 2); `get_gateway`, `SignatureError`, `GatewayError` (Task 1); `settings.RAZORPAY_WEBHOOK_SECRET`.
- Produces `payment/services.py`:
  - `class PaymentError(Exception)` with `.user_message: str`
  - `create_order(user, booking_ids: list[int]) -> Payment`: bookings must all belong to `user` and be `held` with an unexpired hold; amount = sum of `Booking.price`; `Payment(status="created")`
  - `confirm_payment(order_id: str, payment_id: str, signature: str | None, *, user=None) -> Payment`: when `signature` is None the caller has already verified a webhook; when `user` is given, `payment.user` must match. Idempotent.
  - `handle_webhook_event(event: dict) -> None`: `payment.captured` → `confirm_payment(..., signature=None)`; `refund.processed` → bookings with that `refund_id` move `refund_pending→refunded`, and `Payment.status` becomes `refunded` when all its bookings are refunded; any other event is ignored.
- Expired-hold rule (Review Focus 1): if `confirm_payment` finds any covered booking `expired`, it refunds the full payment via the gateway, sets `Payment.status="refunded"`, confirms nothing, and raises `PaymentError("Your hold expired, so we refunded your payment. Please book again.")`. `held` bookings whose `hold_expires_at` has passed but haven't been swept yet are still confirmed, as long as the slot remains free.
- Endpoints:
  - `POST /payments/create_multiple/`: login required, body `{"booking_ids": [...]}`; any `amount` in the body is ignored; returns `{order_id, amount_paise, currency, key, name, description}`
  - `POST /payments/verify/<order_id>/`: login required, CSRF required (JS sends `X-CSRFToken`)
  - `POST /payments/webhook/`: csrf_exempt, verifies the `X-Razorpay-Signature` header, returns 400 on a bad signature and 200 otherwise

- [ ] **Step 1: Write failing tests.**

```python
def test_amount_computed_server_side(fake_gateway)       # client sends amount=1 → order amount_paise == 19900
def test_cannot_pay_for_other_users_bookings()           # PaymentError, no gateway call
def test_cannot_pay_for_expired_or_confirmed_bookings()
def test_anonymous_create_order_is_401_or_redirect(client)
def test_confirm_moves_held_to_confirmed(fake_gateway)
def test_confirm_bad_signature_changes_nothing(fake_gateway)
def test_confirm_is_idempotent(fake_gateway)             # Review Focus 2: called twice → same result, one transition
def test_webhook_then_browser_verify_both_succeed(client, fake_gateway)   # Review Focus 2
def test_paid_after_hold_expired_refunds_in_full(fake_gateway)           # Review Focus 1
def test_verify_rejects_other_users_order(client)
def test_webhook_bad_signature_400(client, fake_gateway)
def test_webhook_refund_processed_marks_refunded(client, fake_gateway)
def test_errors_never_leak_exception_text(client, fake_gateway)
```

- [ ] **Step 2: Run** `pytest tests/payment -q` → FAIL.
- [ ] **Step 3: Implement** `payment/services.py`, then thin views. Remove the module-level `razorpay.Client`, and remove `csrf_exempt` from verify.
- [ ] **Step 4: Update the `cart.html` JS.** Stop sending `amount`, use `amount_paise` from the response, send `X-CSRFToken` on verify, and show `user_message` errors.
- [ ] **Step 5: Run** `ruff check . && pytest -q` → pass.
- [ ] **Step 6: Commit** `feat: server-priced Razorpay orders, idempotent confirm, signed webhook`

---

### Task 5: Cancellation, refunds and manager authorization

Flags: `--effort xhigh`. Implements spec §2.4 (refund) and §2.5 (staff auth, POST-only); fixes P2, P6, P7.

**Files:**
- Create: `booking/policy.py`, `payment/refunds.py`, `manager/decorators.py`, `tests/booking/test_policy.py`, `tests/payment/test_refunds.py`, `tests/manager/test_auth.py`, `tests/mybooking/test_cancel.py`
- Modify: `mybooking/views.py`, `manager/views.py`, `manager/urls.py`, `salon_site/urls.py` (`add-service/`, `add-staff/`), `templates/booking_table.html` and `templates/admin.html` (forms instead of links), `templates/my_booking.html` (cancel button uses the policy)

**Interfaces:**
- Consumes: `transition`, `BookingState` (Task 2); `get_gateway`, `GatewayError` (Task 1).
- Produces `booking/policy.py`: `can_customer_cancel(booking, now: datetime | None = None) -> bool` (`confirmed` and `now < scheduled_datetime() - 24h`).
- Produces `payment/refunds.py`:
  - `class CancelNotAllowed(Exception)`, `class RefundFailed(Exception)`
  - `@dataclass CancelResult(refund_issued: bool, amount: Decimal)`
  - `cancel_booking(booking, *, by_manager: bool, now=None) -> CancelResult`: customers are checked with `can_customer_cancel`, managers need `state == confirmed`. One `transaction.atomic()`: `confirmed→cancelled`; if a paid `Payment` with a `payment_id` covers the booking, refund `booking.price` in paise, store `refund_id` and `refund_amount`, `→refund_pending`, and `→refunded` when the gateway reports `status == "processed"`. A `GatewayError` raises `RefundFailed` and rolls everything back.
  - `complete_booking(booking) -> None`
- Produces `manager/decorators.py`: `staff_required` (anonymous → redirect to `/`; logged-in non-staff → 403).
- URLs: `POST dashboard/booking/<id>/complete/` and `POST dashboard/booking/<id>/cancel/` replace `update/<id>/<status>/`. Both are POST-only.

- [ ] **Step 1: Write failing tests.**

```python
def test_customer_can_cancel_more_than_24h_before(now)
def test_customer_cannot_cancel_within_24h_via_direct_post(client, now, fake_gateway)  # Review Focus 3: no refund call, still confirmed
def test_customer_cannot_cancel_other_users_booking(client)   # 404
def test_refund_amount_is_booking_price_in_paise(fake_gateway)
def test_refund_processed_immediately_marks_refunded(fake_gateway)
def test_refund_failure_leaves_booking_confirmed(fake_gateway)  # Review Focus 4, fail_refund=True
def test_cancel_unpaid_confirmed_booking_no_refund()
def test_manager_can_cancel_within_24h(fake_gateway)
@pytest.mark.parametrize("url", ["/dashboard/", "/add-service/", "/add-staff/", "/dashboard/booking/1/complete/", "/dashboard/booking/1/cancel/"])
def test_anonymous_and_customer_blocked(client, customer, url)   # anon → 302 to "/", customer → 403
def test_manager_state_changes_reject_get(client, manager_user)  # 405
```

- [ ] **Step 2: Run** `pytest tests/booking/test_policy.py tests/payment/test_refunds.py tests/manager tests/mybooking -q` → FAIL.
- [ ] **Step 3: Implement** `booking/policy.py`, `payment/refunds.py` and `manager/decorators.py`.
- [ ] **Step 4: Rewire the views.**
  - `mybooking.cancel_booking` and the manager cancel and complete views call the refund service and turn the exceptions into `messages`:
    - `CancelNotAllowed` → "This booking can no longer be cancelled online."
    - `RefundFailed` → "Refund could not be started. Please try again or contact us."
  - Apply `staff_required` to every manager view, including `add_service` and `add_staff`.
- [ ] **Step 5: Change the template buttons to POST forms** with `{% csrf_token %}`.
- [ ] **Step 6: Run** `ruff check . && pytest -q` → pass.
- [ ] **Step 7: Commit** `feat: policy-checked cancellation with atomic refunds; lock down manager views`

---

### Task 6: Assistant on the current Gemini SDK

Flags: `--model spark --effort low`. Implements spec §2.7; fixes P12.

**Files:**
- Modify: `assistant/views.py`, `requirements.txt` (replace `google-generativeai` and the `protobuf` pin with `google-genai`)
- Create: `assistant/prompt.py`, `tests/assistant/test_ask.py`

**Interfaces:**
- Consumes: `settings.GEMINI_API_KEY`, `settings.GEMINI_MODEL`, `dashboard.models.Service`.
- Produces `assistant/prompt.py`: `build_prompt(user_message: str) -> str`. The prompt keeps the current salon facts (timings, address, cancellation rule, rules for off-topic questions) but lists services, prices and durations from the `Service` table.
- `POST /ai/ask` only. JSON `{"message": str}`, max 500 characters. Response `{"success": bool, "answer": str}`.

- [ ] **Step 1: Write failing tests** with the client mocked at `assistant.views.get_client`.

```python
def test_prompt_lists_services_from_db(make_service)   # "Haircut", "₹199", "25 min" in build_prompt("hi")
def test_no_api_key_returns_canned_reply(client, settings)  # answer contains "contact us"
def test_sdk_error_returns_generic_message(client, monkeypatch)  # no exception text in answer
def test_get_not_allowed(client)                       # 405
def test_rate_limit_20_per_session_per_hour(client, monkeypatch)
def test_message_over_500_chars_rejected(client)
```

- [ ] **Step 2: Run** `pytest tests/assistant -q` → FAIL.
- [ ] **Step 3: Implement** with `google.genai.Client(api_key=...)` and `client.models.generate_content(model=settings.GEMINI_MODEL, contents=build_prompt(msg))`. Create the client lazily, not at import time. Check the SDK call against the current `google-genai` docs.
- [ ] **Step 4: Run** `ruff check . && pytest -q` → pass.
- [ ] **Step 5: Commit** `feat: assistant on google-genai with DB-driven prompt and safe errors`

---

### Task 7: Image generation script

Flags: `--model spark --effort low`. Implements open decision 4 in the spec; fixes P13 (asset half).

**Files:**
- Create: `scripts/generate_images.py`, `scripts/image_prompts.py`, `static/images/.gitkeep`, `tests/scripts/test_generate_images.py`
- Delete: every file in `media/services/`, and add `media/` to `.gitignore`

**Interfaces:**
- Produces image paths, which later tasks rely on: `static/images/hero.jpg`, `static/images/default.jpg`, and `static/images/services/<slug>.jpg` for each slug in `haircut`, `beard-trim`, `facial`, `hair-wash`, `shaving`, `hair-colour`, `kids-haircut`, `groom-package`.
- `scripts/image_prompts.py`: `PROMPTS: dict[str, str]`, keyed by output path relative to `static/images/`. One consistent art direction: warm, upscale Indian barbershop, natural light, photorealistic, no text, no logos, no recognisable real people or brands.
- CLI: `python scripts/generate_images.py [--model MODEL] [--force] [--dry-run] [--only KEY]`. The key comes from env `GEMINI_API_KEY` only. Existing files are skipped unless `--force`. The default model is the current Imagen or Gemini image model in the `google-genai` docs, and can be overridden with `--model`.

- [ ] **Step 1: Write failing tests** with a fake client injected.

```python
def test_dry_run_writes_nothing(tmp_path)
def test_writes_all_ten_paths(tmp_path)          # 10 files exist, non-empty
def test_skips_existing_without_force(tmp_path)
def test_missing_api_key_exits_nonzero(monkeypatch)
```

- [ ] **Step 2: Run** `pytest tests/scripts -q` → FAIL.
- [ ] **Step 3: Implement** the script. Write JPEGs at 1200 px on the long edge or less (Pillow is already a dependency).
- [ ] **Step 4: Run** `ruff check . && pytest -q` → pass.
- [ ] **Step 5: Commit** `feat: script to generate service images; remove third-party photos`

After merge: **Yash runs** `GEMINI_API_KEY=... python scripts/generate_images.py`, reviews the images, and Claude commits them.

---

### Task 8: Demo mode, seed data and Render deploy

Flags: none (default model). Implements spec §2.6 (DEMO_MODE, Render); fixes P13 (template half), P14 (seed).

**Files:**
- Create: `dashboard/management/commands/seed_demo.py`, `dashboard/context_processors.py`, `demo/` app (`views.py`, `urls.py`) or views in `dashboard/` (implementer's choice), `render.yaml`, `tests/demo/test_seed.py`, `tests/demo/test_demo_login.py`
- Modify: `dashboard/models.py` (+ migration), `templates/base.html` (banner, demo buttons), `templates/home.html`, `templates/cart.html`, `salon_site/urls.py`, `salon_site/settings.py` (context processor only), `Procfile`, `README.md` (run locally, tests, demo sections; leave a `<!-- screenshots -->` marker)

**Interfaces:**
- Consumes: `BookingState` (Task 2), `OTP_BACKEND="demo"` (Task 3), image paths (Task 7), `settings.DEMO_MODE`.
- Produces on `Service`: `static_image` (CharField, blank) and `image_url` (property: the uploaded `image.url` if set, else `static(static_image)` if set, else `static("images/default.jpg")`).
- `seed_demo`:
  - Idempotent: it wipes bookings, payments, cart items, OTPs, contacts, staff, services and non-superuser users, then creates everything below.
  - **Services**: Haircut ₹199/25 min, Beard trim & styling ₹199/20, Facial ₹499/30, Hair wash ₹199/20, Shaving ₹199/20, Hair colour ₹399/40, Kids haircut ₹149/20, Groom package ₹9999/120, each with `static_image="images/services/<slug>.jpg"`.
  - **Staff**: 3, without user accounts.
  - **Users**: demo customer `+919000000001` "Demo Customer" and demo manager `+919000000002` "Demo Manager" (`is_staff=True`), both with unusable passwords.
  - **Bookings** for the demo customer: two `confirmed` upcoming (one more than 24 h away, so it can be cancelled), one `completed` past, one `refunded`. Plus `confirmed` bookings for two other seeded customers today, so the manager dashboard and the slot grid look busy.
- `POST /demo/login/<role>/` with `role` in `customer|manager`: logs in the seeded user and redirects to `/` (customer) or `/dashboard/` (manager). Returns 404 when `DEMO_MODE` is off.
- Context processor `demo_mode` → `{"DEMO_MODE": bool}`. When on, `base.html` shows the banner: "Demo site · Payments use Razorpay test mode: card 4111 1111 1111 1111, any future expiry, any CVV, or UPI success@razorpay · Data resets when the server restarts". It also shows "Try as customer" / "Try as manager" buttons.
- When `DEBUG or DEMO_MODE`, `salon_site/urls.py` serves `MEDIA_URL` via `django.views.static.serve`, so manager-uploaded images work in the demo.
- `render.yaml`:
  - One free `web` service, `runtime: python`, `PYTHON_VERSION=3.12.x`.
  - `buildCommand: pip install -r requirements.txt && python manage.py collectstatic --noinput`.
  - `startCommand: python manage.py migrate --noinput && python manage.py seed_demo && gunicorn salon_site.wsgi:application`.
  - Env: `DJANGO_DEBUG=false`, `DEMO_MODE=true`, `OTP_BACKEND=demo`, `DJANGO_SECRET_KEY` (generateValue), `DJANGO_ALLOWED_HOSTS=.onrender.com`, `CSRF_TRUSTED_ORIGINS=https://*.onrender.com`.
  - Set by hand (`sync: false`): `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, `GEMINI_API_KEY`.
- `Procfile` matches the start command.

- [ ] **Step 1: Write failing tests.**

```python
def test_seed_demo_creates_expected_data(db)        # 8 services, 3 staff, 2 demo users, ≥4 demo-customer bookings
def test_seed_demo_is_idempotent(db)                # run twice → same counts
def test_seed_demo_keeps_superusers(db)
def test_demo_login_404_when_off(client, settings)
def test_demo_login_customer_and_manager(client, settings)  # manager lands on /dashboard/ with 200
def test_banner_only_in_demo_mode(client, settings)
def test_service_image_url_fallbacks(make_service)
def test_home_renders_with_debug_false_and_demo_on(client, settings)  # collectstatic-free: use plain StaticFilesStorage in tests
```

- [ ] **Step 2: Run** `pytest tests/demo -q` → FAIL.
- [ ] **Step 3: Implement** the model field + migration, `seed_demo`, demo login, the context processor, the banner and buttons, and media serving. `home.html` and `cart.html` use `service.image_url`, and the hero uses `{% static 'images/hero.jpg' %}`.
- [ ] **Step 4: Add `render.yaml`, update `Procfile` and the README** (local run with `OTP_BACKEND=console`, `pytest`, demo section with the cold-start note).
- [ ] **Step 5: Run** `ruff check . && pytest -q` → pass. Then run `DJANGO_DEBUG=false DEMO_MODE=true OTP_BACKEND=demo DJANGO_SECRET_KEY=x DJANGO_ALLOWED_HOSTS=localhost python manage.py collectstatic --noinput && python manage.py migrate && python manage.py seed_demo && gunicorn salon_site.wsgi` locally; the home page and both demo logins work.
- [ ] **Step 6: Commit** `feat: demo mode, seed data and Render blueprint`

---

## Wave 5: Verification and finish (Claude)

1. On `main` after all merges: `ruff check . && pytest -q`, and read the output.
2. Codex `review --base <pre-work commit>`, plus `adversarial-review` focused on payments, refunds and auth (design-level change). Run `security-review`, since this touches auth, tokens and payments.
3. Manual smoke run locally against Razorpay test mode: book → pay with a test card → see confirmed → cancel → refund. Customer and manager demo logins.
4. Screenshots of the home page, cart with the slot grid, Razorpay test checkout, My Bookings and the manager dashboard, taken with the built-in browser and saved to `docs/screenshots/`. README updated at the `<!-- screenshots -->` marker.
5. Ask Yash before: pushing, creating the Render service, and setting the Razorpay webhook URL in the Razorpay test dashboard.
