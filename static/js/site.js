(() => {
  'use strict';
  const RB = window.RB = {};

  RB.toast = (message, kind = 'info') => {
    const node = document.createElement('div');
    node.className = `toast toast--${['info', 'success', 'error'].includes(kind) ? kind : 'info'}`;
    node.textContent = message;
    document.getElementById('toast-region').appendChild(node);
    setTimeout(() => node.remove(), 5000);
    return node;
  };

  RB.csrf = () => {
    const cookie = document.cookie.split(';').map(part => part.trim()).find(part => part.startsWith('csrftoken='));
    return cookie ? decodeURIComponent(cookie.slice('csrftoken='.length)) : null;
  };

  RB.setCartCount = n => {
    const count = Math.max(0, Math.floor(Number(n) || 0));
    const link = document.querySelector('.cart-link');
    if (!link) return;
    const badge = link.querySelector('.cart-badge');
    badge.textContent = count;
    badge.hidden = count === 0;
    link.setAttribute('aria-label', `Cart, ${count} items`);
  };
  // Existing home-page scripts call these helpers until their redesign lands.
  window.updateCartBadge = RB.setCartCount;
  window.toast = RB.toast;

  RB.confirm = ({ title, body, confirmLabel = 'Confirm', cancelLabel = 'Cancel', danger = false }) => new Promise(resolve => {
    const dialog = document.getElementById('confirm-dialog');
    if (dialog.open) { resolve(false); return; }
    document.getElementById('confirm-title').textContent = title;
    document.getElementById('confirm-body').textContent = body;
    document.getElementById('confirm-cancel').textContent = cancelLabel;
    const submit = document.getElementById('confirm-submit');
    submit.textContent = confirmLabel;
    submit.className = `btn ${danger ? 'btn--danger' : 'btn--primary'}`;
    dialog.returnValue = '';
    dialog.addEventListener('close', () => resolve(dialog.returnValue === 'confirm'), { once: true });
    dialog.showModal();
  });

  const countdowns = new WeakMap();
  RB.holdCountdown = element => {
    countdowns.get(element)?.();
    const expires = Date.parse(element.dataset.expiresAt);
    if (!Number.isFinite(expires)) return () => {};
    const duration = Number(element.dataset.holdSeconds || document.body.dataset.holdSeconds) || 600;
    let label = element.querySelector('[data-hold-time], [data-countdown], .hold-countdown');
    if (!label) {
      label = document.createElement('span');
      label.className = 'hold-countdown tabular-nums';
      element.prepend(label);
    }
    const bar = element.querySelector('.hold-bar__fill') || element.querySelector('.hold-bar');
    let timer;
    const stop = () => clearInterval(timer);
    const tick = () => {
      const seconds = Math.max(0, Math.ceil((expires - Date.now()) / 1000));
      label.textContent = seconds ? `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}` : 'Hold expired';
      if (bar) bar.style.width = `${Math.min(100, seconds / duration * 100)}%`;
      if (!seconds) {
        element.querySelectorAll('[data-pay]').forEach(button => { button.disabled = true; });
        stop();
      }
    };
    timer = setInterval(tick, 1000);
    countdowns.set(element, stop);
    tick();
    return stop;
  };

  let checkoutScript;
  function loadCheckout() {
    if (window.Razorpay) return Promise.resolve();
    if (checkoutScript) return checkoutScript;
    checkoutScript = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = 'https://checkout.razorpay.com/v1/checkout.js';
      script.onload = resolve;
      script.onerror = () => { checkoutScript = null; script.remove(); reject(new Error('Payment checkout could not be loaded. Please try again.')); };
      document.head.appendChild(script);
    });
    return checkoutScript;
  }

  async function paymentPost(url, payload) {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest', 'X-CSRFToken': RB.csrf() },
      body: JSON.stringify(payload)
    });
    const data = await response.json();
    if (!response.ok || !data.success) throw new Error(data.user_message || data.error || 'Payment failed. Please try again.');
    return data;
  }

  // Resolves with verify JSON on success, false on cancellation/failure (cart retry behaviour).
  RB.payBookings = async bookingIds => {
    try {
      const order = await paymentPost('/payments/create_multiple/', { booking_ids: bookingIds });
      await loadCheckout();
      return await new Promise(resolve => {
        let verifying = false;
        let settled = false;
        const finish = (result, message, kind) => {
          if (settled) return;
          settled = true;
          RB.toast(message, kind);
          resolve(result);
        };
        const checkout = new window.Razorpay({
          key: order.key,
          order_id: order.order_id,
          amount: order.amount_paise,
          currency: order.currency || 'INR',
          name: order.name || 'Payment',
          description: order.description || 'Salon Booking',
          handler: async response => {
            verifying = true;
            try {
              const verified = await paymentPost(`/payments/verify/${order.order_id}/`, {
                razorpay_order_id: response.razorpay_order_id,
                razorpay_payment_id: response.razorpay_payment_id,
                razorpay_signature: response.razorpay_signature
              });
              finish(verified, 'Payment successful, booking confirmed', 'success');
            } catch (error) {
              finish(false, error.message || 'Payment verification error', 'error');
            }
          },
          modal: { ondismiss: () => { if (!verifying) finish(false, 'Payment cancelled', 'error'); } },
          theme: { color: '#14342B' }
        });
        checkout.open();
      });
    } catch (error) {
      RB.toast(error.message || 'Payment creation failed', 'error');
      return false;
    }
  };

  const menuToggle = document.getElementById('menu-toggle');
  const menu = document.getElementById('nav-menu');
  const closeMenu = () => { menu.classList.remove('is-open'); menuToggle.setAttribute('aria-expanded', 'false'); };
  menuToggle.addEventListener('click', () => {
    const open = menu.classList.toggle('is-open');
    menuToggle.setAttribute('aria-expanded', String(open));
  });
  menu.addEventListener('click', event => { if (event.target.closest('a')) closeMenu(); });
  menu.addEventListener('keydown', event => { if (event.key === 'Escape') { closeMenu(); menuToggle.focus(); } });

  const demoToggle = document.getElementById('demo-toggle');
  if (demoToggle) {
    const details = document.getElementById('demo-details');
    const setCollapsed = collapsed => {
      details.hidden = collapsed;
      details.dataset.expanded = String(!collapsed);
      demoToggle.setAttribute('aria-expanded', String(!collapsed));
      demoToggle.textContent = collapsed ? 'Show demo details' : 'Hide demo details';
    };
    let collapsed = window.matchMedia('(max-width: 767px)').matches;
    try {
      const saved = localStorage.getItem('rb-demo-collapsed');
      if (saved !== null) collapsed = saved === 'true';
    } catch { /* Keep the responsive default when storage is disabled. */ }
    setCollapsed(collapsed);
    demoToggle.addEventListener('click', () => {
      setCollapsed(!details.hidden);
      try { localStorage.setItem('rb-demo-collapsed', String(details.hidden)); } catch { /* Collapse still works. */ }
    });
  }
  document.querySelectorAll('#toast-region .toast').forEach(node => setTimeout(() => node.remove(), 5000));
  document.querySelectorAll('[data-expires-at]').forEach(RB.holdCountdown);

  const modals = Object.fromEntries(['login', 'signup', 'otp'].map(name => [name, document.getElementById(`${name}-modal`)]));
  let authOpener;
  function closeAuth() {
    Object.values(modals).forEach(modal => { modal.style.display = 'none'; });
    authOpener?.focus();
  }
  function openAuth(name) {
    if (!Object.values(modals).some(modal => modal.style.display === 'block')) authOpener = document.activeElement;
    Object.values(modals).forEach(modal => { modal.style.display = 'none'; });
    modals[name].style.display = 'block';
    modals[name].querySelector('input:not([type="hidden"])').focus();
  }
  document.querySelectorAll('[data-auth-open]').forEach(button => button.addEventListener('click', () => openAuth(button.dataset.authOpen)));
  document.querySelectorAll('.auth-modal .close').forEach(button => button.addEventListener('click', closeAuth));
  Object.values(modals).forEach(modal => {
    modal.addEventListener('click', event => { if (event.target === modal) closeAuth(); });
    modal.addEventListener('keydown', event => {
      if (event.key === 'Escape') closeAuth();
      if (event.key !== 'Tab') return;
      const controls = [...modal.querySelectorAll('button, a, input:not([type="hidden"])')].filter(control => !control.disabled);
      const first = controls[0], last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    });
  });

  const authRequests = {
    signup: { url: '/user/signup', fallback: 'Signup failed.', success: (data, formData) => {
      if (!data.otp_required) return;
      openAuth('otp');
      RB.toast('OTP sent to your phone.', 'success');
      document.getElementById('otp-phone').value = formData.get('phone');
      document.getElementById('demo-otp-hint').textContent = data.demo_otp ? `Demo OTP: ${data.demo_otp}` : '';
    } },
    otp: { url: '/user/verify_otp', fallback: 'OTP verification failed.', success: () => {
      closeAuth(); RB.toast('Signup successful! You are logged in.', 'success');
      setTimeout(() => window.location.reload(), 800);
    } },
    login: { url: '/user/login', fallback: 'Login failed.', success: () => {
      closeAuth(); RB.toast('Login successful!', 'success');
      setTimeout(() => { window.location.href = '/'; }, 1000);
    } }
  };
  Object.entries(authRequests).forEach(([name, config]) => {
    const form = document.getElementById(`${name}-form`);
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const errorBox = document.getElementById(`${name}-error`);
      errorBox.textContent = '';
      const formData = new FormData(form);
      try {
        const response = await fetch(config.url, { method: 'POST', headers: { 'X-CSRFToken': RB.csrf() }, body: formData });
        const data = await response.json();
        if (data.success) config.success(data, formData);
        else errorBox.textContent = data.error || config.fallback;
      } catch { errorBox.textContent = 'Network error. Try again.'; }
    });
  });

  document.getElementById('logout-btn')?.addEventListener('click', async () => {
    if (!await RB.confirm({ title: 'Log out?', body: 'Are you sure you want to logout?', confirmLabel: 'Log out' })) return;
    try {
      const response = await fetch('/user/logout', {
        method: 'POST', headers: { 'X-CSRFToken': RB.csrf(), 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' }, body: '{}'
      });
      let data = {};
      try { data = await response.json(); } catch { /* Use the fallback error below. */ }
      if (response.ok && (data.success === true || data.status === 'success')) {
        RB.toast('Logged out successfully.', 'success');
        setTimeout(() => window.location.replace('/'), 600);
      } else RB.toast(data.message || 'Logout failed. Try again.', 'error');
    } catch { RB.toast('Network error. Try again.', 'error'); }
  });

  const panel = document.getElementById('rbChat');
  const openButton = document.getElementById('rbOpen');
  const chatBody = document.getElementById('rbBody');
  const input = document.getElementById('rbInput');
  const closeChat = () => { panel.style.display = 'none'; openButton.setAttribute('aria-expanded', 'false'); openButton.focus(); };
  openButton.addEventListener('click', () => { panel.style.display = 'flex'; openButton.setAttribute('aria-expanded', 'true'); input.focus(); });
  document.getElementById('rbClose').addEventListener('click', closeChat);
  panel.addEventListener('keydown', event => { if (event.key === 'Escape') closeChat(); });
  function addMsg(text, who = 'bot') {
    const div = document.createElement('div');
    div.className = `rb-msg rb-${who}`;
    div.textContent = text;
    chatBody.appendChild(div);
    chatBody.scrollTop = chatBody.scrollHeight;
    return div;
  }
  async function ask() {
    const message = input.value.trim();
    if (!message) return;
    addMsg(message, 'user'); input.value = '';
    const typing = addMsg('…');
    try {
      const response = await fetch('/ai/ask', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': RB.csrf() }, body: JSON.stringify({ message }) });
      const data = await response.json();
      typing.remove();
      addMsg(data.success ? data.answer : 'Sorry, something went wrong.');
    } catch { typing.remove(); addMsg('Network error. Please try again.'); }
  }
  document.getElementById('rbSend').addEventListener('click', ask);
  input.addEventListener('keydown', event => { if (event.key === 'Enter') ask(); });
})();
