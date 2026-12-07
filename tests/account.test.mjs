import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const account = await import('../static/account.mjs').catch(error => {
  if (error.code === 'ERR_MODULE_NOT_FOUND') return {};
  throw error;
});
const approved = { email: 'reader@example.com', status: 'approved', admin: false };
const flush = () => new Promise(resolve => setImmediate(resolve));
const response = (status, body) => ({ status, ok: status < 300, json: async () => body });

test('account-enabled pages describe approval without private pilot wording', async () => {
  const page = name => readFile(new URL(`../static/${name}.html`, import.meta.url), 'utf8');
  const login = await page('login');
  assert.doesNotMatch(login, />Your words</i);
  assert.doesNotMatch(login, /private pilot/i);
  assert.match(login, /approval required/i);
  for (const name of ['index', 'profiles', 'admin']) {
    const html = await page(name);
    const notice = html.match(/<p id="pilot-access-note"[^>]*>(.*?)<\/p>/)?.[1];
    assert.ok(notice, name);
    assert.doesNotMatch(notice, /private tailnet pilot|do not expose/i, name);
    assert.match(html, /<p id="legacy-access-note"[^>]*>.*Do not expose/, name);
  }
});

async function harness(page, search, reply) {
  const html = await readFile(new URL(`../static/${page}.html`, import.meta.url), 'utf8');
  const elements = new Map();
  function element() {
    const handlers = new Map();
    return {
      value: '', textContent: '', hidden: false, disabled: false, children: [],
      addEventListener: (event, fn) => handlers.set(event, fn),
      fire: event => handlers.get(event)?.({ preventDefault() {} }),
      append(...nodes) { this.children.push(...nodes); },
      replaceChildren(...nodes) { this.children = nodes; },
      focus() {},
    };
  }
  for (const match of html.matchAll(/<[^>]+\bid="([^"]+)"[^>]*>/g)) {
    const node = element();
    node.hidden = /\bhidden\b/.test(match[0]);
    elements.set(match[1], node);
  }
  const calls = [], navigations = [], windowEvents = new Map();
  const get = id => {
    assert.ok(elements.has(id), `Missing ${id} in ${page}.html`);
    return elements.get(id);
  };
  const env = {
    location: { search, replace: url => navigations.push(url) },
    fetch: async (url, options) => {
      calls.push([url, options]);
      return reply(url, options);
    },
    confirm: () => true,
    addEventListener: (name, fn) => windowEvents.set(name, fn),
  };
  account.mountAccount({ body: { dataset: { accountPage: page } }, getElementById: get, createElement: element }, env);
  await flush();
  return { get, calls, navigations, fireWindow: name => windowEvents.get(name)?.() };
}

test('email sign-in preserves device consent and only approves on an explicit click', async () => {
  const h = await harness('login', '?device=ABCD1234EF', (url) => {
    if (url.endsWith('/session')) return response(401);
    if (url.endsWith('/verify')) return response(200, approved);
    return response(204);
  });
  assert.equal(h.get('account-email-form').hidden, false);
  h.get('account-email').value = ' reader@example.com ';
  await h.get('account-email-form').fire('submit');
  assert.equal(h.get('account-code-form').hidden, false);
  h.get('account-code').value = '012345';
  await h.get('account-code-form').fire('submit');
  assert.equal(h.get('account-device').hidden, false);
  assert.equal(h.get('account-device-code').textContent, 'ABCD1234EF');
  assert.equal(h.navigations.length, 0);
  assert.equal(h.calls.length, 3);
  await h.get('account-device-approve').fire('click');
  assert.match(h.get('account-status').textContent, /approved/i);
  assert.deepEqual(h.calls.slice(1).map(([url, options]) => [url, options.method, options.headers['X-Requested-With'], JSON.parse(options.body)]), [
    ['./api/account/code', 'POST', 'voicepad', { email: 'reader@example.com' }],
    ['./api/account/verify', 'POST', 'voicepad', { email: 'reader@example.com', code: '012345' }],
    ['./api/account/device/approve', 'POST', 'voicepad', { user_code: 'ABCD1234EF' }],
  ]);
});

test('failed verification keeps the login code form and retry available', async () => {
  const h = await harness('login', '', url => response(url.endsWith('/session') ? 401 : url.endsWith('/verify') ? 400 : 204));
  h.get('account-email').value = 'reader@example.com';
  await h.get('account-email-form').fire('submit');
  h.get('account-code').value = '123456';
  await h.get('account-code-form').fire('submit');
  assert.equal(h.get('account-code-form').hidden, false);
  assert.equal(h.get('account-code-submit').disabled, false);
  assert.match(h.get('account-error').textContent, /code/i);
});

test('keys are listed for approved users, and a new secret is dismissed and never rendered in the list', async () => {
  let keys = [];
  const h = await harness('account', '', (url, options) => {
    if (url.endsWith('/session')) return response(200, approved);
    if (options.method === 'POST') {
      keys = [{ id: 'abc', name: '<Desktop>' }];
      return response(201, { ...keys[0], token: 'example-secret' });
    }
    if (options.method === 'DELETE') { keys = []; return response(204); }
    return response(200, { keys });
  });
  assert.equal(h.get('account-keys').hidden, false);
  assert.equal(h.get('account-users').hidden, true);
  h.get('account-key-name').value = '<Desktop>';
  await h.get('account-key-form').fire('submit');
  assert.equal(h.get('account-new-token').textContent, 'example-secret');
  assert.equal(h.get('account-key-list').children[0].children[0].textContent, '<Desktop>');
  h.get('account-token-dismiss').fire('click');
  assert.equal(h.get('account-new-token').textContent, '');
  await h.get('account-key-list').children[0].children[1].fire('click');
  assert.equal(h.get('account-key-list').children.length, 0);
  assert.deepEqual(h.calls.find(([url]) => url.endsWith('/abc')).slice(0, 1), ['./api/account/keys/abc']);
});

test('an unapproved account shows its status and does not fetch keys or users', async () => {
  const h = await harness('account', '', () => response(200, { ...approved, status: 'pending' }));
  assert.equal(h.get('account-state').textContent, 'Pending approval');
  assert.equal(h.get('account-keys').hidden, true);
  assert.equal(h.get('account-users').hidden, true);
  assert.equal(h.calls.length, 1);
});

test('an approved administrator can save a user status; provider administration stays separate', async () => {
  let status = 'pending';
  const h = await harness('account', '', (url, options) => {
    if (url.endsWith('/session')) return response(200, { ...approved, admin: true });
    if (url.endsWith('/keys')) return response(200, { keys: [] });
    if (options.method === 'PUT') { status = JSON.parse(options.body).status; return response(204); }
    return response(200, { users: [{ id: 3, email: 'guest@example.com', status }] });
  });
  assert.equal(h.get('account-provider-admin').hidden, false);
  assert.equal(h.get('account-users').hidden, false);
  const form = h.get('account-user-list').children[0].children[1];
  form.children[0].value = 'approved';
  await form.fire('submit');
  assert.equal(status, 'approved');
  const [url, options] = h.calls.find(([, request]) => request.method === 'PUT');
  assert.equal(url, './api/account/users/3');
  assert.equal(options.headers['X-Requested-With'], 'voicepad');
});

test('workspace links are shown only to approved accounts', async () => {
  for (const status of [null, 'pending', 'suspended', 'approved']) {
    const h = await harness('account', '', url => url.endsWith('/session')
      ? (status ? response(200, { ...approved, status }) : response(401)) : response(200, { keys: [] }));
    assert.equal(h.get('account-workspace-nav').hidden, status !== 'approved');
  }
});

test('legacy 404 shows unavailable without submitting a sign-in', async () => {
  const h = await harness('login', '', () => response(404));
  assert.equal(h.get('account-email-form').hidden, true);
  assert.match(h.get('account-error').textContent, /not enabled/i);
  assert.equal(h.navigations.length, 0);
});

test('sign-out sends a JSON body and clears the account on success', async () => {
  const h = await harness('account', '', (url, options) => {
    if (url.endsWith('/session')) return response(200, { ...approved, status: 'pending' });
    return response(options.body === '{}' ? 200 : 400);
  });
  await h.get('account-logout').fire('click');
  assert.deepEqual(h.navigations, ['./login']);
  assert.equal(h.get('account-email-display').textContent, '');
});

test('pilot navigation is activated by config, with provider admin hidden for non-admins', async () => {
  for (const enabled of [false, true]) {
    const link = { hidden: true }, admin = { hidden: false }, note = { hidden: false };
    const elements = { 'account-nav-link': link, 'provider-nav-link': admin, 'legacy-access-note': note };
    const doc = { getElementById: id => elements[id] };
    const env = { fetch: async url => url.endsWith('/config') ? response(200, { enabled }) : response(200, approved) };
    await account.mountAccountNavigation(doc, env);
    assert.equal(link.hidden, !enabled);
    assert.equal(note.hidden, enabled);
    assert.equal(admin.hidden, enabled);
  }
});

test('a key creation response after leaving the page does not reveal its secret', async () => {
  let finish;
  const h = await harness('account', '', (url, options) => {
    if (url.endsWith('/session')) return response(200, approved);
    if (options.method === 'POST') return new Promise(resolve => { finish = resolve; });
    return response(200, { keys: [] });
  });
  h.get('account-key-name').value = 'Desktop';
  const pending = h.get('account-key-form').fire('submit');
  h.fireWindow('pagehide');
  finish(response(200, { token: 'test-only-secret' }));
  await pending;
  assert.equal(h.get('account-token').hidden, true);
  assert.equal(h.get('account-new-token').textContent, '');
});
