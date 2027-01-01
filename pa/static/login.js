/* The login page. It never knows which password is for what: the server answers with the app to open. */
'use strict';
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var form = $('login-form'), input = $('password'), button = $('login-button'), error = $('login-error');

  function open(role) { location.replace((role === 'chat' ? '/chat' : '/office') + location.search); }

  function show(message, lock) {
    $('login').classList.remove('hidden');
    error.textContent = message || '';
    input.disabled = button.disabled = !!lock;
    if (!lock) setTimeout(function () { input.focus(); }, 60);
  }

  function api(path, body) {
    var init = { credentials: 'same-origin' };
    if (body) { init.method = 'POST'; init.headers = { 'Content-Type': 'application/json' }; init.body = JSON.stringify(body); }
    return fetch(path, init).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (data) {
        if (res.ok && data) return data;
        throw new Error(data && typeof data.detail === 'string' ? data.detail : 'Server error (' + res.status + '). Please try again.');
      });
    }, function () { throw new Error('Couldn\u2019t connect to the server. Please check your internet.'); });
  }

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var password = input.value.trim();
    if (!password || button.disabled) return;
    error.textContent = '';
    button.disabled = true;
    api('/api/login', { password: password }).then(function (r) { input.value = ''; open(r.role); }, function (err) {
      button.disabled = false;
      error.textContent = err.message;
      input.select();
    });
  });

  api('/api/session').then(function (s) {
    if (s.misconfigured) show('No password is set on the server. Add OFFICE_PASSWORD_HASH in the Environment settings on Render.', true);
    else if (s.logged_in) open(s.role);
    else show('');
  }, function (err) { show(err.message); });
})();
