const API = './api/account/';
const states = new Map([
  ['pending', 'Pending approval'], ['approved', 'Approved'], ['suspended', 'Suspended'],
]);

class AccountError extends Error {
  constructor(status) { super(`Account request failed (${status}).`); this.status = status; }
}

async function request(env, path, { method = 'GET', body, read = false } = {}) {
  const options = { method, credentials: 'same-origin', cache: 'no-store', redirect: 'error' };
  if (method !== 'GET') options.headers = { 'X-Requested-With': 'voicepad' };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await env.fetch(API + path, options);
  if (!response.ok) throw new AccountError(response.status);
  if (read) return response.json();
}

function readIdentity(data) {
  if (typeof data?.email !== 'string' || !data.email || !states.has(data.status) || typeof data.admin !== 'boolean') {
    throw new Error('Invalid account response');
  }
  return data;
}

export async function mountAccountNavigation(doc, env = window) {
  const link = doc.getElementById('account-nav-link');
  if (!link) return;
  try {
    const config = await request(env, 'config', { read: true });
    if (config?.enabled !== true) return;
  } catch { return; }
  const legacyNote = doc.getElementById('legacy-access-note');
  const pilotNote = doc.getElementById('pilot-access-note');
  const providerLink = doc.getElementById('provider-nav-link');
  link.hidden = false;
  if (legacyNote) legacyNote.hidden = true;
  if (pilotNote) pilotNote.hidden = false;
  if (providerLink) {
    providerLink.hidden = true;
    try {
      const identity = readIdentity(await request(env, 'session', { read: true }));
      providerLink.hidden = identity.status !== 'approved' || !identity.admin;
    } catch { /* The provider link stays hidden without a confirmed role. */ }
  }
}

export function mountAccount(doc, env = window) {
  const $ = id => doc.getElementById(`account-${id}`);
  const on = (id, name, fn) => $(id).addEventListener(name, fn);
  const post = (path, body, read = false) => request(env, path, { method: 'POST', body, read });
  const login = doc.body.dataset.accountPage === 'login';
  const status = message => { $('status').textContent = message; };
  function error(message, id = 'error') {
    $(id).textContent = message;
    $(id).hidden = !message;
  }
  function problem(cause, fallback) {
    if (cause.status === 401) return 'Your session is no longer active. Sign in again.';
    if (cause.status === 403) return 'You don’t have access to do that. Check your account status.';
    if (cause.status === 429) return 'Too many attempts. Wait a little and try again.';
    return fallback;
  }
  function action(id, fn) {
    $(id).addEventListener('submit', event => { event.preventDefault(); return fn(); });
  }
  function make(tag, text, className) {
    const node = doc.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  function button(text) {
    const node = make('button', text, 'button quiet');
    node.type = 'button';
    return node;
  }
  let busy = false;
  const controls = (login ? ['email', 'email-submit', 'code', 'code-submit', 'code-back', 'device-approve', 'retry'] :
    ['logout', 'refresh', 'retry', 'key-name', 'key-create', 'token-copy', 'token-dismiss']).map($);
  let keyControls = [], userControls = [];
  let showingToken = false, deviceDone = false;
  function updateControls() {
    for (const node of [...controls, ...keyControls, ...userControls]) node.disabled = busy;
    if (login) $('device-approve').disabled = busy || deviceDone;
    else $('key-create').disabled = busy || showingToken;
  }
  async function run(fn) {
    if (busy) return;
    busy = true;
    updateControls();
    try { await fn(); }
    finally { busy = false; updateControls(); }
  }

  function sessionFailure(cause) {
    if (cause.status === 404) {
      status('');
      error('Account sign-in is not enabled on this Voicepad server.');
    } else {
      status('Session unavailable.');
      error('Could not check your session. Try again.');
      $('retry').hidden = false;
    }
  }

  if (login) {
    const codes = new URLSearchParams(env.location.search).getAll('device');
    const device = codes.length === 1 && /^[A-F0-9]{10}$/.test(codes[0]) ? codes[0] : '';
    let email = '';
    function showIdentity(identity) {
      $('email-form').hidden = $('code-form').hidden = true;
      if (!codes.length) { env.location.replace('./account'); return; }
      $('login-actions').hidden = false;
      if (!device) { status('Signed in.'); error('This device link is invalid. Reopen the link from your client.'); return; }
      if (identity.status !== 'approved') {
        status(`Signed in · ${states.get(identity.status)}. Only approved accounts can connect a device.`);
        return;
      }
      $('device-email').textContent = `Signed in as ${identity.email}.`;
      $('device-code').textContent = device;
      $('device').hidden = false;
      status('');
    }
    const check = () => run(async () => {
      $('retry').hidden = true;
      status('Checking your session…');
      error('');
      try { showIdentity(readIdentity(await request(env, 'session', { read: true }))); }
      catch (cause) {
        if (cause.status !== 401) { sessionFailure(cause); return; }
        $('email-form').hidden = false;
        status('');
      }
    });
    on('retry', 'click', check);
    action('email-form', async () => {
      const nextEmail = $('email').value.trim();
      if (!nextEmail) { error('Enter your email address.'); return; }
      await run(async () => {
        error('');
        status('Requesting a sign-in code…');
        try {
          await post('code', { email: nextEmail });
          email = nextEmail;
          $('code-email').textContent = `Check ${email} for your sign-in code.`;
          $('email-form').hidden = true;
          $('code-form').hidden = false;
          status('');
        } catch (cause) { status(''); error(problem(cause, 'Could not request a sign-in code. Try again.')); }
      });
      if (!$('code-form').hidden) $('code').focus();
    });
    on('code-back', 'click', () => {
      if (busy) return;
      $('code').value = '';
      $('code-form').hidden = true;
      $('email-form').hidden = false;
      error('');
      status('');
      $('email').focus();
    });
    action('code-form', async () => {
      const code = $('code').value.trim();
      if (!email || !/^\d{6}$/.test(code)) { error('Enter the six-digit sign-in code.'); return; }
      await run(async () => {
        error('');
        status('Verifying your code…');
        try {
          const account = readIdentity(await post('verify', { email, code }, true));
          $('code').value = '';
          showIdentity(account);
        } catch (cause) {
          status('');
          error(cause.status === 429 ? problem(cause) : 'Could not verify that code. Check your code or request a new one.');
        }
      });
    });
    on('device-approve', 'click', () => run(async () => {
      if ($('device').hidden || deviceDone) return;
      error('');
      status('Approving device…');
      try {
        await post('device/approve', { user_code: device });
        deviceDone = true;
        status('Device approved. Return to your client.');
      } catch (cause) { status(''); error(problem(cause, 'Could not approve this device. Check the code or restart sign-in on your client.')); }
    }));
    check();
    return;
  }

  function hideToken() {
    $('new-token').textContent = '';
    $('token').hidden = true;
    showingToken = false;
  }
  function resetAccount() {
    for (const id of ['state', 'email-display', 'session-actions', 'provider-admin', 'keys', 'users', 'sign-in']) $(id).hidden = true;
    const workspaceNav = $('workspace-nav');
    if (workspaceNav) workspaceNav.hidden = true;
    for (const id of ['state', 'email-display', 'keys-status', 'users-status']) $(id).textContent = '';
    for (const id of ['key-list', 'user-list']) $(id).replaceChildren();
    $('key-name').value = '';
    keyControls = []; userControls = [];
    hideToken();
  }
  // Invalidate pending secrets even when this page is restored from the back/forward cache.
  let pageGeneration = 0;
  env.addEventListener('pagehide', () => { pageGeneration++; hideToken(); updateControls(); });
  async function loadKeys() {
    error('', 'keys-error');
    $('keys-status').textContent = 'Loading keys…';
    try {
      const data = await request(env, 'keys', { read: true });
      const keys = Array.isArray(data) ? data : data?.keys;
      if (!Array.isArray(keys)) throw new Error('Invalid key list');
      const nextControls = [];
      const rows = keys.map(key => {
        if (!key || !validId(key.id) || typeof key.name !== 'string') throw new Error('Invalid key');
        const row = make('li');
        const revoke = button('Revoke key');
        revoke.setAttribute?.('aria-label', `Revoke key: ${key.name}`);
        nextControls.push(revoke);
        revoke.addEventListener('click', () => run(async () => {
          if (!env.confirm('Revoke this key? The client using it will lose access.')) return;
          error('', 'keys-error');
          try { await request(env, `keys/${encodeURIComponent(key.id)}`, { method: 'DELETE' }); }
          catch (cause) { error(problem(cause, 'Could not confirm revocation. Refresh before trying again.'), 'keys-error'); return; }
          await loadKeys();
        }));
        row.append(make('span', key.name), revoke);
        return row;
      });
      keyControls = nextControls;
      $('key-list').replaceChildren(...rows);
      $('keys-status').textContent = rows.length ? '' : 'No client keys yet.';
    } catch (cause) {
      keyControls = [];
      $('key-list').replaceChildren();
      $('keys-status').textContent = '';
      error(problem(cause, 'Could not load keys. Refresh your account to try again.'), 'keys-error');
    }
  }
  function validId(value) {
    return (typeof value === 'number' && Number.isSafeInteger(value)) ||
      (typeof value === 'string' && /^[a-z0-9_-]+$/i.test(value));
  }
  async function loadUsers() {
    error('', 'users-error');
    $('users-status').textContent = 'Loading user accounts…';
    try {
      const data = await request(env, 'users', { read: true });
      if (!Array.isArray(data?.users)) throw new Error('Invalid user list');
      const nextControls = [];
      const rows = data.users.map(user => {
        if (!user || !validId(user.id) || typeof user.email !== 'string' || !states.has(user.status)) throw new Error('Invalid user');
        const row = make('li');
        if (user.admin === true) {
          row.append(make('span', user.email), make('span', 'Administrator', 'badge'));
          return row;
        }
        const form = make('form', undefined, 'account-user-actions');
        const select = make('select');
        form.method = 'post';
        select.setAttribute?.('aria-label', `Access status for ${user.email}`);
        for (const [value, label] of states) { const option = make('option', label); option.value = value; select.append(option); }
        select.value = user.status;
        const save = button('Save status');
        save.type = 'submit';
        save.setAttribute?.('aria-label', `Save access status for ${user.email}`);
        nextControls.push(select, save);
        form.addEventListener('submit', event => {
          event.preventDefault();
          const selected = select.value;
          if (!states.has(selected) || selected === user.status) return;
          return run(async () => {
            error('', 'users-error');
            try { await request(env, `users/${encodeURIComponent(user.id)}`, { method: 'PUT', body: { status: selected } }); }
            catch (cause) { error(problem(cause, 'Could not confirm the status change. Refresh before trying again.'), 'users-error'); return; }
            await loadAccount(false);
            if ($('users-error').hidden && !$('users').hidden) $('users-status').textContent = `Status updated for ${user.email}.`;
          });
        });
        form.append(select, save);
        row.append(make('span', user.email), form);
        return row;
      });
      userControls = nextControls;
      $('user-list').replaceChildren(...rows);
      $('users-status').textContent = rows.length ? '' : 'No accounts found.';
    } catch (cause) {
      userControls = [];
      $('user-list').replaceChildren();
      $('users-status').textContent = '';
      error(problem(cause, 'Could not load accounts. Refresh your account to try again.'), 'users-error');
    }
  }
  async function loadAccount(reset = true) {
    if (reset) resetAccount();
    $('retry').hidden = true;
    status('Checking your session…');
    error('');
    let identity;
    try { identity = readIdentity(await request(env, 'session', { read: true })); }
    catch (cause) {
      resetAccount();
      if (cause.status !== 401) { sessionFailure(cause); return; }
      $('sign-in').hidden = false;
      status('Sign in to view your account.');
      return;
    }
    $('state').textContent = states.get(identity.status);
    $('email-display').textContent = identity.email;
    $('state').hidden = $('email-display').hidden = $('session-actions').hidden = false;
    const approved = identity.status === 'approved';
    const workspaceNav = $('workspace-nav');
    if (workspaceNav) workspaceNav.hidden = !approved;
    $('keys').hidden = !approved;
    $('users').hidden = $('provider-admin').hidden = !(approved && identity.admin);
    status(identity.status === 'pending' ? 'An administrator must approve your account before you can use Voicepad.' :
      identity.status === 'suspended' ? 'Your access is suspended. Contact an administrator if you need help.' : '');
    if (!approved) hideToken();
    await Promise.all([approved && loadKeys(), !$('users').hidden && loadUsers()]);
  }
  const refresh = () => run(() => loadAccount());
  on('retry', 'click', refresh);
  on('refresh', 'click', () => run(() => loadAccount(false)));
  on('logout', 'click', () => run(async () => {
    error('');
    try { await post('logout', {}); }
    catch (cause) {
      if (cause.status !== 401) { error(problem(cause, 'Could not confirm sign-out. Try again.')); return; }
    }
    resetAccount();
    env.location.replace('./login');
  }));
  action('key-form', () => run(async () => {
    if (showingToken || $('keys').hidden) return;
    const name = $('key-name').value.trim();
    if (!name || [...name].length > 60) { error('Enter a key name of up to 60 characters.', 'keys-error'); return; }
    error('', 'keys-error');
    $('keys-status').textContent = 'Creating key…';
    const generation = pageGeneration;
    try {
      const data = await post('keys', { name }, true);
      if (typeof data?.token !== 'string' || !data.token) throw new Error('Missing new key');
      $('key-name').value = '';
      if (generation === pageGeneration) {
        $('new-token').textContent = data.token;
        $('token').hidden = false;
        showingToken = true;
        $('new-token').focus();
      }
    } catch (cause) {
      $('keys-status').textContent = '';
      error(cause.status === 409 ? 'Revoke a key before creating another.' :
        problem(cause, 'Could not confirm key creation. Refresh before trying again.'), 'keys-error');
      return;
    }
    await loadKeys();
  }));
  on('token-copy', 'click', () => run(async () => {
    if (!showingToken) return;
    error('', 'keys-error');
    try { await env.navigator.clipboard.writeText($('new-token').textContent); $('keys-status').textContent = 'Key copied.'; }
    catch { error('Clipboard unavailable. Select the key and copy it manually.', 'keys-error'); }
  }));
  on('token-dismiss', 'click', () => {
    if (busy) return;
    hideToken();
    updateControls();
    $('key-name').focus();
  });
  refresh();
}

if (typeof document !== 'undefined') {
  if (document.body.dataset.accountPage) mountAccount(document);
  else mountAccountNavigation(document);
}
