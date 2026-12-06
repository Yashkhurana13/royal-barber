import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const template = readFileSync(new URL('../../templates/my_booking.html', import.meta.url), 'utf8');
const source = template.match(/<script>([\s\S]*?)<\/script>/)[1];

function setup({ payment = false, confirmed = false, expired = false, ids = [42] } = {}) {
  const events = new Map();
  const paidIds = [];
  const confirmations = [];
  let reloads = 0;
  let submissions = 0;
  const button = {
    dataset: { pay: JSON.stringify(ids) }, disabled: false,
    addEventListener: (name, handler) => events.set(`pay:${name}`, handler),
    closest: () => ({ dataset: { expiresAt: expired ? '2000-01-01T00:00:00Z' : '2099-01-01T00:00:00Z' } })
  };
  const form = {
    dataset: { refundText: "You'll get a full refund of ₹199 to your original payment method." },
    addEventListener: (name, handler) => events.set(`cancel:${name}`, handler),
    submit: () => submissions++
  };
  const document = {
    addEventListener: (name, handler) => events.set(name, handler),
    querySelectorAll: selector => selector.includes('[data-pay]') ? [button] : [form]
  };
  vm.runInNewContext(source, {
    document,
    window: {
      RB: {
        payBookings: async ids => {
          assert.equal(button.disabled, true, 'Prevent a second payment while checkout is open');
          paidIds.push(...ids);
          return payment;
        },
        confirm: async options => { confirmations.push(options); return confirmed; }
      },
      location: { reload: () => reloads++ }
    }
  });
  events.get('DOMContentLoaded')();
  return {
    button, form, paidIds, confirmations,
    pay: () => events.get('pay:click')(),
    cancel: () => events.get('cancel:submit')({ preventDefault() {} }),
    reloads: () => reloads,
    submissions: () => submissions
  };
}

test('Pay now sends this booking ID and reloads after successful payment', async () => {
  const page = setup({ payment: { success: true } });
  await page.pay();
  assert.deepEqual(page.paidIds, [42]);
  assert.equal(page.reloads(), 1);
});

for (const expired of [false, true]) {
  test(`Unsuccessful payment allows retry only while the hold is live (expired=${expired})`, async () => {
    const page = setup({ expired });
    await page.pay();
    assert.equal(page.reloads(), 0);
    assert.equal(page.button.disabled, expired);
  });
}

for (const confirmed of [false, true]) {
  test(`Cancellation posts only after accepting the refund confirmation (accepted=${confirmed})`, async () => {
    const page = setup({ confirmed });
    await page.cancel();
    assert.equal(page.confirmations.length, 1);
    assert.equal(page.confirmations[0].title, 'Cancel this booking?');
    assert.equal(page.confirmations[0].body, page.form.dataset.refundText);
    assert.equal(page.confirmations[0].confirmLabel, 'Cancel booking');
    assert.equal(page.confirmations[0].cancelLabel, 'Keep booking');
    assert.equal(page.confirmations[0].danger, true);
    assert.equal(page.submissions(), Number(confirmed));
  });
}

test('Pay now sends every booking in the checkout group', async () => {
  const page = setup({ payment: { success: true }, ids: [42, 43] });
  await page.pay();
  assert.deepEqual(page.paidIds, [42, 43]);
  assert.equal(page.reloads(), 1);
});
