import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const template = readFileSync(new URL('../../templates/admin.html', import.meta.url), 'utf8');
const source = template.match(/<script>([\s\S]*?)<\/script>/)[1];

function setup(confirm) {
  class Form {
    dataset = {
      confirmTitle: 'Cancel booking?',
      confirmBody: 'Cancel this booking? The customer gets a full refund of ₹199.',
      confirmLabel: 'Cancel booking', confirmCancelLabel: 'Keep booking', confirmDanger: 'true'
    };
    posts = 0;
    submit() { this.posts++; }
    addEventListener(name, listener) { this.listener = listener; }
  }
  const form = new Form();
  const RB = confirm ? { confirm } : undefined;
  vm.runInNewContext(source, {
    window: { RB }, RB, HTMLFormElement: Form,
    document: {
      addEventListener: (name, listener) => listener(),
      querySelectorAll: () => [form]
    }
  });
  const event = { defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
  return { form, event, submit: () => form.listener(event) };
}

test('booking POST waits for confirmation, ignores repeats and submits once after approval', async () => {
  let resolve, options;
  const { form, event, submit } = setup(value => {
    options = value;
    return new Promise(done => { resolve = done; });
  });
  const pending = submit();
  assert.equal(event.defaultPrevented, true);
  assert.equal(form.posts, 0);
  assert.equal(options.title, 'Cancel booking?');
  assert.equal(options.body, 'Cancel this booking? The customer gets a full refund of ₹199.');
  assert.equal(options.confirmLabel, 'Cancel booking');
  assert.equal(options.cancelLabel, 'Keep booking');
  assert.equal(options.danger, true);
  await submit();
  assert.equal(form.posts, 0);
  resolve(true);
  await pending;
  assert.equal(form.posts, 1);
});

test('dismissing the dialog leaves the booking untouched and permits a retry', async () => {
  let approved = false;
  const { form, submit } = setup(async () => approved);
  await submit();
  assert.equal(form.posts, 0);
  assert.equal(form.dataset.confirmPending, undefined);
  approved = true;
  await submit();
  assert.equal(form.posts, 1);
});

test('missing shared JavaScript leaves the native POST fallback available', async () => {
  const { event, submit } = setup();
  await submit();
  assert.equal(event.defaultPrevented, false);
});

test('completion dialog passes its Not yet dismiss label', async () => {
  let options;
  const env = setup(async value => { options = value; return false; });
  env.form.dataset.confirmLabel = 'Complete';
  env.form.dataset.confirmCancelLabel = 'Not yet';
  await env.submit();
  assert.equal(options.cancelLabel, 'Not yet');
  assert.equal(env.form.posts, 0);
});
