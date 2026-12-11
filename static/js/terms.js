/* A fresh, unchecked agreement is required for each rental request. */
(function () {
  'use strict';
  var form = document.getElementById('borrow-form');
  var checkbox = document.getElementById('terms_accepted');
  if (!form || !checkbox) return;
  var address = document.getElementById('borrower_address');
  var phone = document.getElementById('borrower_phone');
  var errorBox = document.getElementById('borrow-error');

  document.querySelectorAll('.borrow-btn').forEach(function (button) {
    button.addEventListener('click', function () {
      checkbox.checked = false;
      checkbox.setCustomValidity('');
      if (address) address.value = '';
      if (phone) phone.value = phone.getAttribute('data-original') || '';
    });
  });

  checkbox.addEventListener('change', function () {
    checkbox.setCustomValidity('');
  });
  checkbox.addEventListener('invalid', function () {
    if (!checkbox.checked) {
      checkbox.setCustomValidity('Please accept all five Terms and Conditions.');
    }
  });
  form.addEventListener('submit', function (event) {
    if (!checkbox.checked) {
      event.preventDefault();
      if (errorBox) errorBox.textContent = 'Accept the Terms and Conditions before sending your request.';
      checkbox.focus();
    }
  });
})();
