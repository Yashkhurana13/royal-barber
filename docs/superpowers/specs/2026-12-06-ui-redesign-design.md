# Royal Barber UI redesign

**Status:** Approved by Yash, 2026-12-06 ("Approve, build it")
**Branch:** `hardening-and-demo`

## Why

The site is the live demo linked from Yash's resume and portfolio. A recruiter opens it on a phone, taps "Try as customer", and books. Today mobile is broken, pages clash, and the booking flow gives little feedback. The redesign makes the one job (book a chair and pay) obvious on any screen.

## Goals

- Works at 360 px wide and up; no horizontal scroll on any page.
- One visual system across home, cart, My Bookings, dashboard, password reset and the auth modals.
- Clear feedback at every booking step: added to cart, hold timer, paid, cancelled with refund amount.
- Accessible floor: visible keyboard focus, labelled controls, 4.5:1 text contrast, `prefers-reduced-motion` respected.

## Non-goals

- No change to booking, payment or refund rules (services stay as they are).
- No JS framework or build step. Django templates, one CSS file, small vanilla JS.

## Anti-goals

- Anything that breaks the existing 521 tests' behaviour assertions.
- Purple gradient, generic SaaS look, decorative numbering.

## Approaches

1. **Restyle in place** (keep inline `<style>` per template): least churn, but the inconsistency stays. Rejected.
2. **One stylesheet with design tokens + shared JS helpers, templates rewritten on top** (chosen): one source of truth, pages can be built in parallel once the foundation lands.
3. **Add Tailwind/a component library**: needs a build step or a CDN runtime; heavier than the site needs. Rejected.

## Design tokens

| Token | Value | Use |
|---|---|---|
| `--green` | `#14342B` | nav, footer, primary buttons |
| `--brass` | `#B8893B` | accent, focus ring, active states |
| `--porcelain` | `#F3F4EF` | page background |
| `--ink` | `#1B1F1D` | text |
| `--sage` | `#6F8F7F` | muted text, borders (darken for text to meet 4.5:1) |
| `--oxblood` | `#8E2A2A` | destructive actions, errors |

- Display: **Big Shoulders Display** (700/800), headings only, uppercase for h1/h2.
- Body: **Instrument Sans** (400/500/600), `font-variant-numeric: tabular-nums` for prices and times.
- Loaded from Google Fonts with `display=swap`.
- Prices always `₹199` (no "Rs.").

## Signature

- **Chair board:** each time slot shows its remaining capacity as chair icons (filled = taken, outline = free) with a text label for screen readers ("2 of 3 chairs free").
- **Barber-pole hold bar:** a held booking shows a diagonal green/brass/porcelain striped bar shrinking over the 10-minute hold, with a live mm:ss countdown and a **Pay now** button. Animation stops under reduced motion; the countdown text stays.

## Page by page

- **Base:** responsive nav (menu button under 768 px, cart icon with live count badge); demo banner compact and collapsible (state in `localStorage`), never covering the nav; toast area for Django messages and JS feedback; one accessible confirm dialog (`<dialog>`); footer with address, hours, phone, dynamic year, no dead social links; restyled login/signup/OTP modals and chat widget.
- **Home:** hero with no empty gap: headline, "Open today until 9 pm" from shop hours, address, **Book a chair** button, salon photo. Service cards: image, name, description (hidden when empty), duration chip, price, **Add to cart** that turns into **In cart ✓** and bumps the badge.
- **Cart:** light theme. Steps top to bottom: services → day → time (chair board) → pay. Summary sticks on mobile. Empty cart: "Your cart is empty" + link to services. Hold countdown shown after **Book** while Razorpay opens.
- **My Bookings:** state chips (Held, Confirmed, Completed, Cancelled, Refund pending, Refunded, Expired) with consistent colours; held bookings show the hold bar + **Pay now** (reuses `POST /payments/create_multiple/` and verify); cancel opens the confirm dialog stating the refund amount; empty state links to services.
- **Dashboard (manager):** today / upcoming / past as tables on desktop, cards under 768 px; Complete and Cancel go through the confirm dialog; same state chips.
- **Password reset pages:** use the base styles.

## Left to the builder

Exact spacing scale, icon set (keep Font Awesome), breakpoints beyond 768 px, copy for toasts (active voice, consistent verbs: "Added to cart", "Booking cancelled · ₹199 refund started").
