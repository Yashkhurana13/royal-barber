// Exercise the cart's inline script against its DOM and shared RB boundaries.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const template = readFileSync(new URL('../../templates/cart.html', import.meta.url), 'utf8');
const source = template.match(/<script>([\s\S]*?)<\/script>/)[1];

function setup({ response, networkError, paid = false, hash = '' } = {}) {
  const nodes = new Map();
  const calls = { requests: [], payments: [], toasts: [], countdowns: [], counts: [] };
  const node = id => {
    if (!nodes.has(id)) nodes.set(id, {
      disabled: false, hidden: false, dataset: {}, value: '', attributes: {}, listeners: {},
      addEventListener(name, listener) { this.listeners[name] = listener; },
      setAttribute(name, value) { this.attributes[name] = value; },
      focus() { this.focused = true; }
    });
    return nodes.get(id);
  };
  node('selectedDate').value = '2026-12-07';
  node('cartHold').hidden = true;
  const first = node('firstSlot'), second = node('secondSlot');
  first.dataset.time = '11:00';
  second.dataset.time = '11:30';
  let now = Date.parse('2026-12-07T09:00:00Z');
  const RB = {
    toast: (...args) => calls.toasts.push(args),
    setCartCount: count => calls.counts.push(count),
    holdCountdown: element => calls.countdowns.push({ expiry: element.dataset.expiresAt, visible: !element.hidden }),
    payBookings: async ids => {
      calls.payments.push({ ids: [...ids], visible: !node('cartHold').hidden, countdownStarted: calls.countdowns.length > 0 });
      return paid;
    }
  };
  const window = { location: { href: `https://royal-barber.test/cart?date=2026-12-07${hash}`, hash } };
  const timers = [];
  vm.runInNewContext(source, {
    document: {
      addEventListener: (name, listener) => { assert.equal(name, 'DOMContentLoaded'); listener(); },
      getElementById: node,
      querySelectorAll: selector => selector.includes('data-time') ? [first, second] : [first, second, node('quantity')]
    },
    RB, window, URL,
    Date: class extends Date { static now() { return now; } },
    FormData: class { constructor(form) { this.form = form; } },
    setTimeout: listener => timers.push(listener),
    fetch: async (url, options) => {
      calls.requests.push({ url, ...options });
      if (networkError) throw new Error('Network error');
      return { ok: response?.ok ?? true, json: async () => response?.data };
    }
  });
  return {
    node, calls, window, timers,
    click: async (id, target = node(id)) => {
      if (!node(id).disabled) await node(id).listeners.click({ target: { closest: () => target } });
    },
    advance: seconds => { now += seconds * 1000; }
  };
}

const held = { success: true, booking_ids: [7, 8], hold_expires_at: '2026-12-07T09:10:00Z' };

test('time selection updates pressed state and booking value; disabled slots do nothing', async () => {
  const env = setup();
  await env.click('timeGrid', env.node('firstSlot'));
  assert.equal(env.node('selectedTime').value, '11:00');
  assert.equal(env.node('firstSlot').attributes['aria-pressed'], 'true');
  assert.equal(env.node('secondSlot').attributes['aria-pressed'], 'false');
  env.node('secondSlot').disabled = true;
  await env.click('timeGrid', env.node('secondSlot'));
  assert.equal(env.node('selectedTime').value, '11:00');
});

test('booking requires a selected time and reports validation through the shared toast', async () => {
  const env = setup();
  await env.click('bookBtn');
  assert.equal(env.calls.requests.length, 0);
  assert.equal(env.calls.toasts[0][1], 'error');
  assert.equal(env.node('bookBtn').disabled, false);
});

for (const kind of ['server', 'network']) {
  test(`${kind} booking errors show a toast and allow retry without starting payment`, async () => {
    const env = setup({ response: { ok: false, data: { success: false, error: 'Choose another slot.' } }, networkError: kind === 'network' });
    await env.click('timeGrid', env.node('firstSlot'));
    await env.click('bookBtn');
    assert.equal(env.calls.toasts[0][1], 'error');
    if (kind === 'server') assert.equal(env.calls.toasts[0][0], 'Choose another slot.');
    assert.equal(env.node('bookBtn').disabled, false);
    assert.equal(env.calls.payments.length, 0);
    assert.equal(env.node('cartHold').hidden, true);
  });
}

test('held chairs display the server expiry and countdown before opening payment; retry reuses hold IDs', async () => {
  const env = setup({ response: { data: held } });
  await env.click('timeGrid', env.node('firstSlot'));
  await env.click('bookBtn');
  assert.equal(env.node('cartHold').dataset.expiresAt, held.hold_expires_at);
  assert.deepEqual(env.calls.countdowns, [{ expiry: held.hold_expires_at, visible: true }]);
  assert.deepEqual(env.calls.payments, [{ ids: [7, 8], visible: true, countdownStarted: true }]);
  assert.deepEqual(env.calls.counts, [0]);
  assert.equal(env.node('bookBtn').hidden, true);
  assert.equal(env.node('quantity').disabled, true);
  assert.equal(env.node('payBtn').disabled, false);
  await env.click('payBtn');
  assert.equal(env.calls.requests.length, 1);
  assert.deepEqual(env.calls.payments[1].ids, [7, 8]);
  env.advance(600);
  await env.click('payBtn');
  assert.equal(env.calls.payments.length, 2);
  assert.equal(env.node('payBtn').disabled, true);
  assert.equal(env.calls.toasts.at(-1)[1], 'error');
});

test('successful payment retains the existing redirect to the selected cart date', async () => {
  const env = setup({ response: { data: held }, paid: true });
  await env.click('timeGrid', env.node('firstSlot'));
  await env.click('bookBtn');
  assert.equal(env.timers.length, 1);
  env.timers[0]();
  assert.equal(env.window.location.href, 'https://royal-barber.test/cart?date=2026-12-07');
});

test('choosing a day lands at the time picker', async () => {
  const env = setup();
  const day = env.node('nextDay');
  day.dataset.date = '2026-12-08';
  await env.click('calendarStrip', day);
  assert.equal(env.window.location.href, 'https://royal-barber.test/cart?date=2026-12-08#pick-time');
});

test('landing on the time picker focuses its heading', () => {
  const env = setup({ hash: '#pick-time' });
  assert.equal(env.node('time-title').focused, true);
});
