# ADR-0001: One state machine for the booking lifecycle

**Status:** Accepted
**Date:** 2026-12-06
**Deciders:** Yash Khurana

## Context

A booking's state is spread over three fields: `Booking.status` (upcoming / pending / completed / canceled / refunded), `Booking.payment_status` (Unpaid / paid / refund_pending / refunded / failed) and `Booking.is_paid`. `Payment.save()` also flips `is_paid` as a side effect. The fields drift apart: a booking can be `is_paid=True` with no paid payment, or `canceled` while still `paid`. Bookings are also created before payment and never expire, so abandoned checkouts hold slots forever. See `docs/architecture.md` §1.5, problems P4, P5, P8.

## Decision

Replace the three fields with one `Booking.state` field and explicit, tested transitions:

`held → confirmed → completed`, `held → expired`, `confirmed → cancelled → refund_pending → refunded`.

- A `held` booking has `hold_expires_at` (now + 10 minutes). Availability counts unexpired `held`, `confirmed` and `completed` bookings.
- "Pending" (time has passed but the booking isn't marked done) is derived for display, not stored.
- Transitions happen only through service functions (`booking/services.py`, `payment/services.py`), which raise on an illegal move.
- `Payment.status` stays separate (`created → paid → refunded`), because one payment covers many bookings. `Payment.save()` loses its side effect.
- A data migration maps existing rows: paid upcoming/pending → `confirmed`; unpaid upcoming → `expired`; completed → `completed`; canceled with refund_id → `refund_pending` or `refunded`; other canceled → `cancelled`.

## Options considered

### Option A: Single state machine (chosen)
| Dimension | Assessment |
|---|---|
| Complexity | Medium: model change, data migration, view and template updates |
| Cost | One-off; no new dependencies |
| Correctness | High: illegal states can't be represented |
| Testability | High: each transition is a unit test |

**Pros:** one source of truth; slot holds fall out naturally; easy to explain in an interview.
**Cons:** touches every app that reads booking status; migration needs care.

### Option B: Keep the fields, fix each bug in place
| Dimension | Assessment |
|---|---|
| Complexity | Low per fix |
| Correctness | Medium: fields can still drift |
| Testability | Medium |

**Pros:** smaller diff; no migration.
**Cons:** the root cause stays; every new feature has to update three fields consistently.

## Consequences

- Easier: reasoning about money and capacity; tests; the webhook (idempotent moves between known states).
- Harder: this change lands before the payment and refund work, since they build on it.
- Revisit: if partial refunds or rescheduling are added, extend the machine rather than adding flags.

## Action items

1. [ ] Add `state` and `hold_expires_at`, migrate data, drop `is_paid` and `payment_status`.
2. [ ] Implement transition functions with tests for every legal and illegal move.
3. [ ] Update availability, My Bookings, the manager dashboard and the templates to read `state`.
