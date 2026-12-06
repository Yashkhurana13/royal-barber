// No dependencies: exercise the payment boundary and timer with a minimal DOM.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('../../static/js/site.js', import.meta.url), 'utf8');

function setup(responses = [], { mobile = false, stored = null, demo = false, storageError = false } = {}) {
  const nodes = new Map();
  const intervals = new Map();
  const calls = [];
  let now = Date.parse('2026-12-06T10:00:00Z');
  let nextTimer = 0;
  let checkoutOptions;
  class Element extends EventTarget {
    constructor() {
      super();
      this.style = {};
      this.dataset = {};
      this.attributes = {};
      this.children = [];
      this.textContent = '';
      this.classList = { remove() {}, toggle: () => true };
    }
    setAttribute(key, value) { this.attributes[key] = value; }
    appendChild(node) { this.children.push(node); }
    querySelector() { return new Element(); }
    querySelectorAll() { return []; }
    focus() {}
    remove() {}
    showModal() { this.open = true; }
  }
  const document = {
    cookie: 'other=1; csrftoken=csrf%2Btoken',
    body: new Element(),
    head: new Element(),
    activeElement: new Element(),
    createElement: () => new Element(),
    getElementById: id => {
      if (!nodes.has(id)) nodes.set(id, new Element());
      return nodes.get(id);
    },
    querySelector: () => document.getElementById('cart-link'),
    querySelectorAll: () => []
  };
  const badge = new Element();
  document.getElementById('cart-link').querySelector = () => badge;
  // Test pages without a demo banner; browser-only persistence is not needed here.
  const getElement = document.getElementById;
  document.getElementById = id => id === 'demo-toggle' && !demo ? null : getElement(id);
  const window = {
    matchMedia: () => ({ matches: mobile }),
    Razorpay: class {
      constructor(options) { checkoutOptions = options; }
      open() {}
    }
  };
  vm.runInNewContext(source, {
    window, document,
    localStorage: {
      getItem() { if (storageError) throw new Error('Disabled'); return stored; },
      setItem(key, value) { stored = value; }
    },
    Date: class extends Date { static now() { return now; } },
    setTimeout() {},
    setInterval: callback => { intervals.set(++nextTimer, callback); return nextTimer; },
    clearInterval: id => intervals.delete(id),
    fetch: async (url, options) => {
      calls.push({ url, ...options });
      const response = responses.shift();
      if (response instanceof Error) throw response;
      return { ok: response.ok ?? true, json: async () => response.data };
    }
  });
  return {
    RB: window.RB, document, badge, calls, nodes, intervals,
    options: () => checkoutOptions,
    advance: seconds => { now += seconds * 1000; [...intervals.values()].forEach(tick => tick()); },
    nextCheckout: async () => {
      // Payment creation and checkout loading each cross a microtask boundary.
      for (let i = 0; i < 10 && !checkoutOptions; i++) await Promise.resolve();
      assert.ok(checkoutOptions, 'Checkout opened');
      return checkoutOptions;
    }
  };
}

const order = { success: true, key: 'rzp_test', order_id: 'order_test', amount_paise: 39800, currency: 'INR', name: 'Royal Barber', description: 'Bookings 1, 2' };
const razorpayResponse = { razorpay_order_id: 'order_test', razorpay_payment_id: 'pay_test', razorpay_signature: 'signature' };

test('CSRF decoding, safe toast text and live cart label', () => {
  const { RB, document, badge } = setup();
  assert.equal(RB.csrf(), 'csrf+token');
  document.cookie = '';
  assert.equal(RB.csrf(), null);
  const toast = RB.toast('<img src=x onerror=alert(1)>', 'error');
  assert.equal(toast.textContent, '<img src=x onerror=alert(1)>');
  assert.equal(toast.className, 'toast toast--error');
  assert.equal(document.getElementById('toast-region').children[0], toast);
  RB.setCartCount(5);
  assert.equal(badge.textContent, 5);
  assert.equal(badge.hidden, false);
  assert.equal(document.getElementById('cart-link').attributes['aria-label'], 'Cart, 5 items');
  RB.setCartCount(-1);
  assert.equal(badge.textContent, 0);
  assert.equal(badge.hidden, true);
  assert.equal(document.getElementById('cart-link').attributes['aria-label'], 'Cart, 0 items');
});

test('hold countdown shrinks to zero and disables only its pay buttons', () => {
  const { RB, advance, intervals } = setup();
  const label = {}, bar = { style: {} }, button = { disabled: false };
  const element = {
    dataset: { expiresAt: '2026-12-06T10:00:02Z', holdSeconds: '10' },
    querySelector: selector => selector.includes('data-hold-time') ? label : selector === '.hold-bar' ? bar : null,
    querySelectorAll: () => [button]
  };
  RB.holdCountdown(element);
  assert.equal(label.textContent, '00:02');
  assert.equal(bar.style.width, '20%');
  RB.holdCountdown(element);
  assert.equal(intervals.size, 1, 'Reinitializing does not duplicate timers');
  advance(1);
  assert.equal(label.textContent, '00:01');
  assert.equal(bar.style.width, '10%');
  assert.equal(button.disabled, false);
  advance(1);
  assert.equal(label.textContent, 'Hold expired');
  assert.equal(bar.style.width, '0%');
  assert.equal(button.disabled, true);
  assert.equal(intervals.size, 0);
  RB.holdCountdown(element);
  assert.equal(intervals.size, 0, 'Already expired holds stop immediately');
});

test('payment posts exact booking IDs and signature payload, then returns verify JSON', async () => {
  const env = setup([{ data: order }, { data: { success: true, receipt: 'confirmed' } }]);
  const payment = env.RB.payBookings([1, 2]);
  const options = await env.nextCheckout();
  assert.equal(options.amount, 39800);
  assert.equal(options.order_id, 'order_test');
  assert.equal(options.key, 'rzp_test');
  assert.equal(options.currency, 'INR');
  assert.equal(options.name, 'Royal Barber');
  await options.handler(razorpayResponse);
  assert.equal((await payment).receipt, 'confirmed');
  assert.deepEqual(env.calls.map(call => [call.url, JSON.parse(call.body)]), [
    ['/payments/create_multiple/', { booking_ids: [1, 2] }],
    ['/payments/verify/order_test/', razorpayResponse]
  ]);
  for (const call of env.calls) {
    assert.equal(call.method, 'POST');
    assert.equal(call.headers['X-CSRFToken'], 'csrf+token');
    assert.equal(call.headers['Content-Type'], 'application/json');
  }
});

test('payment cancellation settles false without verification', async () => {
  const env = setup([{ data: order }]);
  const payment = env.RB.payBookings([1]);
  (await env.nextCheckout()).modal.ondismiss();
  assert.equal(await payment, false);
  assert.equal(env.calls.length, 1);
  assert.equal(env.nodes.get('toast-region').children[0].textContent, 'Payment cancelled');
});

for (const stage of ['create', 'verify', 'network']) {
  test(`payment ${stage} failure surfaces the error and lets the cart retry`, async () => {
    const failure = { ok: false, data: { success: false, user_message: 'Hold expired. Choose another slot.' } };
    const env = setup(stage === 'network' ? [new Error('Network error')] : stage === 'create' ? [failure] : [{ data: order }, failure]);
    const payment = env.RB.payBookings([1]);
    if (stage === 'verify') await (await env.nextCheckout()).handler(razorpayResponse);
    assert.equal(await payment, false);
    assert.equal(env.nodes.get('toast-region').children[0].textContent, stage === 'network' ? 'Network error' : failure.data.user_message);
  });
}

test('confirmation resolves from dialog close and clears stale return values', async () => {
  const { RB, document } = setup();
  const dialog = document.getElementById('confirm-dialog');
  dialog.returnValue = 'confirm';
  const cancelled = RB.confirm({ title: 'Cancel booking?', body: '₹199 refund', confirmLabel: 'Cancel booking', cancelLabel: 'Keep booking', danger: true });
  assert.equal(dialog.returnValue, '');
  assert.equal(document.getElementById('confirm-cancel').textContent, 'Keep booking');
  assert.equal(document.getElementById('confirm-submit').className, 'btn btn--danger');
  dialog.open = false;
  dialog.dispatchEvent(new Event('close'));
  assert.equal(await cancelled, false);
  const confirmed = RB.confirm({ title: 'Continue?', body: 'Confirm your choice.' });
  assert.equal(document.getElementById('confirm-cancel').textContent, 'Cancel');
  dialog.returnValue = 'confirm';
  dialog.open = false;
  dialog.dispatchEvent(new Event('close'));
  assert.equal(await confirmed, true);
});

for (const [mobile, stored, collapsed, storageError] of [
  [true, null, true, false], [false, null, false, false],
  [true, 'false', false, false], [false, 'true', true, false],
  [true, null, true, true],
]) {
  test(`demo default and saved preference (mobile=${mobile}, stored=${stored}, blocked=${storageError})`, () => {
    const { document } = setup([], { mobile, stored, demo: true, storageError });
    const details = document.getElementById('demo-details');
    const toggle = document.getElementById('demo-toggle');
    assert.equal(details.hidden, collapsed);
    assert.equal(toggle.attributes['aria-expanded'], String(!collapsed));
    toggle.dispatchEvent(new Event('click'));
    assert.equal(details.hidden, !collapsed);
  });
}
