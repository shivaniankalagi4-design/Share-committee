/* Share Committee front-end helpers:
   1) Show / Hide password on EVERY password input
   2) Safe confirm dialogs (data-confirm), Copy buttons (data-copy) + auto-submit selects (data-autosubmit)
   3) Rent + payment dialog: borrower enters DAYS only -> auto return date, live rent, Cash / Online UPI */
(function () {
  'use strict';

  // ---------------- 1. Show / Hide password ----------------
  function setupPasswordToggle(button) {
    if (button.dataset.bound === '1') return;
    var input = null;
    var targetId = button.getAttribute('data-target');
    if (targetId) input = document.getElementById(targetId);
    if (!input && button.closest) {
      var wrap = button.closest('.password-wrap');
      if (wrap) input = wrap.querySelector('input');
    }
    if (!input) return;
    button.dataset.bound = '1';
    button.addEventListener('click', function () {
      var reveal = input.type === 'password';
      input.type = reveal ? 'text' : 'password';
      button.textContent = reveal ? 'Hide' : 'Show';
      button.setAttribute('aria-pressed', reveal ? 'true' : 'false');
      button.setAttribute('aria-label', (reveal ? 'Hide' : 'Show') + ' password');
    });
  }

  function enhancePasswordInputs() {
    document.querySelectorAll('.password-toggle').forEach(setupPasswordToggle);
    document.querySelectorAll('input[type="password"]').forEach(function (input, index) {
      if (input.closest && input.closest('.password-wrap')) return;
      if (!input.id) input.id = 'password-field-' + (index + 1);
      var wrap = document.createElement('div');
      wrap.className = 'password-wrap';
      input.parentNode.insertBefore(wrap, input);
      wrap.appendChild(input);
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'password-toggle';
      btn.textContent = 'Show';
      btn.setAttribute('data-target', input.id);
      btn.setAttribute('aria-pressed', 'false');
      btn.setAttribute('aria-controls', input.id);
      btn.setAttribute('aria-label', 'Show password');
      wrap.appendChild(btn);
      setupPasswordToggle(btn);
    });
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', enhancePasswordInputs);
  } else {
    enhancePasswordInputs();
  }

  // ---------------- 2. Confirm dialogs, Copy buttons & auto-submit (all pages) ----------------
  function fallbackCopy(text, done) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (err) { ok = false; }
    document.body.removeChild(ta);
    done(ok);
  }
  function copyText(text, done) {
    if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, function () { fallbackCopy(text, done); });
    } else {
      fallbackCopy(text, done);
    }
  }
  document.addEventListener('click', function (e) {
    var copyBtn = e.target && e.target.closest ? e.target.closest('[data-copy]') : null;
    if (!copyBtn) return;
    e.preventDefault();
    var text = copyBtn.getAttribute('data-copy') || '';
    if (!text) return;
    var original = copyBtn.getAttribute('data-label') || copyBtn.textContent;
    copyBtn.setAttribute('data-label', original);
    copyText(text, function (ok) {
      copyBtn.textContent = ok ? 'Copied!' : 'Select & copy';
      if (copyBtn._timer) clearTimeout(copyBtn._timer);
      copyBtn._timer = setTimeout(function () { copyBtn.textContent = original; }, 1500);
    });
  });

  var lastSubmitBtn = null;
  document.addEventListener('click', function (e) {
    var btn = e.target && e.target.closest ? e.target.closest('button[type="submit"], input[type="submit"]') : null;
    lastSubmitBtn = btn;
  });
  document.addEventListener('submit', function (e) {
    if (e.defaultPrevented) return;
    var formEl = e.target;
    if (!formEl || !formEl.getAttribute) return;
    var submitter = e.submitter || lastSubmitBtn;
    lastSubmitBtn = null;
    var msg = (submitter && submitter.getAttribute('data-confirm')) || formEl.getAttribute('data-confirm');
    if (msg && !window.confirm(msg)) {
      e.preventDefault();
    }
  });
  document.querySelectorAll('select[data-autosubmit]').forEach(function (sel) {
    sel.addEventListener('change', function () {
      if (sel.form) sel.form.submit();
    });
  });

  // ---------------- 3. Rent + payment modal: DAYS ONLY (catalogue page) ----------------
  var modal = document.getElementById('borrow-modal');
  var form = document.getElementById('borrow-form');
  var daysInput = document.getElementById('days');
  if (!modal || !form || !daysInput) return;

  var idInput = document.getElementById('equipment_id');
  var qtyInput = document.getElementById('quantity');
  var purposeInput = document.getElementById('purpose');
  var refInput = document.getElementById('payment_ref');
  var title = document.getElementById('modal-title');
  var errorBox = document.getElementById('borrow-error');
  var cancelBtn = document.getElementById('cancel-borrow');
  var rentBox = document.getElementById('rent-summary');
  var autoDue = document.getElementById('auto-due-date');
  var onlineBox = document.getElementById('online-pay-box');
  var cashNote = document.getElementById('cash-pay-note');
  var upiLink = document.getElementById('upi-pay-link');
  var upiAmount = document.getElementById('upi-amount');
  var currentRate = 0;
  var currentName = '';
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  function isoDate(d) {
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  }
  var MAX_DAYS = parseInt(modal.getAttribute('data-max-days') || daysInput.max || '30', 10) || 30;
  var startIso = modal.getAttribute('data-today') || isoDate(new Date());

  function inr(n) {
    return '₹' + Number(n || 0).toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 2 });
  }
  function wholeNumber(raw) {
    var text = String(raw === undefined || raw === null ? '' : raw).trim();
    var n = Number(text);
    if (!text || !isFinite(n) || Math.floor(n) !== n) return NaN;
    return n;
  }
  function readDays() {
    return wholeNumber(daysInput.value);
  }
  function returnDateText(days) {
    var p = String(startIso).slice(0, 10).split('-');
    var d = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
    d.setDate(d.getDate() + days);
    var dd = d.getDate();
    return (dd < 10 ? '0' + dd : String(dd)) + ' ' + MONTHS[d.getMonth()] + ' ' + d.getFullYear();
  }
  function selectedMethod() {
    var checked = form.querySelector('input[name="payment_method"]:checked');
    return checked ? checked.value : 'cash';
  }
  function syncPayBox() {
    var online = selectedMethod() === 'online';
    if (onlineBox) onlineBox.classList.toggle('hidden', !online);
    if (cashNote) cashNote.classList.toggle('hidden', online);
  }
  function updateRent() {
    var qty = Math.max(1, parseInt(qtyInput.value || '1', 10) || 1);
    var days = readDays();
    if (isNaN(days) || days < 1 || days > MAX_DAYS) {
      if (rentBox) rentBox.textContent = 'Enter whole days between 1 and ' + MAX_DAYS + ' to see total rent.';
      if (autoDue) autoDue.textContent = '-';
      return;
    }
    var total = Math.round(qty * currentRate * days * 100) / 100;
    if (autoDue) autoDue.textContent = returnDateText(days);
    if (rentBox) {
      rentBox.textContent = 'Total rent: ' + inr(total) + ' (' + days + ' day(s) × ' + qty + ' × ' + inr(currentRate) + '/day)';
    }
    if (upiAmount) upiAmount.textContent = inr(total);
    if (upiLink) {
      upiLink.href = 'upi://pay?pa=' + encodeURIComponent(modal.dataset.upiId || '') +
        '&pn=' + encodeURIComponent(modal.dataset.upiName || 'Admin') +
        '&am=' + total.toFixed(2) + '&cu=INR&tn=' + encodeURIComponent(('Rent ' + currentName).slice(0, 40));
    }
  }

  function openModal(btn) {
    currentRate = parseFloat(btn.getAttribute('data-rent') || '0') || 0;
    currentName = btn.getAttribute('data-name') || '';
    idInput.value = btn.getAttribute('data-id');
    title.textContent = 'Request: ' + currentName;
    qtyInput.max = btn.getAttribute('data-max') || '1';
    qtyInput.value = '1';
    daysInput.max = String(MAX_DAYS);
    daysInput.value = String(Math.min(7, MAX_DAYS));
    purposeInput.value = '';
    if (refInput) refInput.value = '';
    errorBox.textContent = '';
    var cashRadio = form.querySelector('input[name="payment_method"][value="cash"]');
    if (cashRadio) cashRadio.checked = true;

    syncPayBox();
    updateRent();
    modal.classList.remove('hidden');
    daysInput.focus();
  }
  function closeModal() { modal.classList.add('hidden'); }

  document.querySelectorAll('.borrow-btn').forEach(function (btn) {
    btn.addEventListener('click', function () { openModal(btn); });
  });
  qtyInput.addEventListener('input', updateRent);
  daysInput.addEventListener('input', updateRent);
  daysInput.addEventListener('change', updateRent);
  form.querySelectorAll('input[name="payment_method"]').forEach(function (r) {
    r.addEventListener('change', syncPayBox);
  });
  if (cancelBtn) cancelBtn.addEventListener('click', closeModal);
  modal.addEventListener('click', function (e) { if (e.target === modal) closeModal(); });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !modal.classList.contains('hidden')) closeModal();
  });

  form.addEventListener('submit', function (e) {
    var qty = wholeNumber(qtyInput.value);
    var max = parseInt(qtyInput.max || '1', 10);
    if (isNaN(qty) || qty < 1 || qty > max) {
      e.preventDefault();
      errorBox.textContent = 'Quantity must be a whole number between 1 and ' + max + '.';
      return;
    }
    var days = readDays();
    if (isNaN(days) || days < 1 || days > MAX_DAYS) {
      e.preventDefault();
      errorBox.textContent = 'Enter the number of days as a whole number between 1 and ' + MAX_DAYS + '.';
      return;
    }
    errorBox.textContent = '';
  });
})();
