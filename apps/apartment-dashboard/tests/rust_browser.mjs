import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { isAbsolute, join } from 'node:path';
import { createInterface } from 'node:readline';
import { isDeepStrictEqual } from 'node:util';
import { chromium } from 'playwright';

const executablePath = process.env.CHROMIUM_EXECUTABLE;
const binary = process.argv[2];
const sidebar = process.argv[3] === '--sidebar';
assert.ok(process.argv.length === (sidebar ? 4 : 3) && isAbsolute(binary), 'Supply an absolute binary path [--sidebar]');
assert.ok(executablePath === '/Applications/Brave Origin.app/Contents/MacOS/Brave Origin', 'Use Brave Origin');
assert.ok(!process.env.DEBUG && !process.env.PWDEBUG && !process.env.NODE_DEBUG, 'Disable debug and protocol logging');

const profile = await mkdtemp(join(tmpdir(), 'rust-browser-'));
const lab = spawn('ansible/.venv/bin/python', ['-B', 'ansible/tests/lan/browser.py', ...process.argv.slice(2)], {
  stdio: ['pipe', 'ignore', 'inherit', 'pipe'],
});
const lines = createInterface({ input: lab.stdio[3] });
const replies = lines[Symbol.asyncIterator]();
const exited = new Promise(resolve => lab.once('close', resolve));
let step = 'starting isolated lab';
let context;
let pipeFailed = false;
function disconnected() {
  pipeFailed = true;
  lines.close();
}
lab.on('error', disconnected);
lab.stdin.on('error', disconnected);
lines.on('error', disconnected);

async function change(event) {
  step = event;
  lab.stdin.write(`${event}\n`);
  assert.ok((await replies.next()).value === 'ok');
}

const host = 'display.lan.example.test';
const origin = `https://${host}`;
const parent = 'https://ha.lan.example.test';
const sibling = 'https://other.lan.example.test';
const allowed = new Set([
  '/', '/pair.js', '/pair', '/roster.json', '/plan.svg', '/view.css', '/client.js', '/viewer.js', '/feed.js',
  '/view.js', '/pages.js', '/illumination.js', '/symbols.js', '/tones.js', '/shared/ui.js', '/shared/lake.js',
  '/shared/light-color.js', '/shared/snapshots.js',
].map(path => origin + path));
allowed.add(parent + '/');
allowed.add(sibling + '/');
const laptop = { width: 1440, height: 900 };
const phone = { width: 320, height: 660 };

const errors = new Set();
const frames = [];
let streams = 0;
let pairings = 0;
let blockedPage;

function framing(response, ancestor) {
  const headers = response.headers();
  const directives = headers['content-security-policy'].split(';').map(value => value.trim());
  assert.deepEqual(directives.filter(value => value.startsWith('frame-ancestors')),
    [`frame-ancestors ${ancestor ?? "'none'"}`]);
  assert.equal(headers['x-frame-options'], ancestor ? undefined : 'DENY');
}

async function launch({ origin: announced, port, pins, code }) {
  assert.ok(announced === origin && Number.isInteger(port) && port > 0 && port <= 65535);
  assert.ok(pins.length === 3 && pins.every(pin => /^[A-Za-z0-9+/]{43}=$/.test(pin)));
  assert.ok(/^[A-Za-z0-9_-]{22}$/.test(code));
  const rules = [origin, parent, sibling].map(url => `MAP ${new URL(url).hostname}:443 127.0.0.1:${port}`);
  context = await chromium.launchPersistentContext(profile, {
    // Brave Origin replaces the default about:blank with its own startup page,
    // whose load event can stall Playwright before we can install routing.
    // Start without a default tab; only drive newPage() after attaching guards.
    executablePath, timeout: 12000, ignoreDefaultArgs: true, args: [
      `--user-data-dir=${profile}`, '--remote-debugging-pipe', '--headless', '--no-startup-window',
      '--enable-automation', '--no-first-run', '--use-mock-keychain', '--password-store=basic',
      '--disable-background-networking', '--disable-component-update', '--disable-extensions',
      '--disable-sync', '--disable-default-apps', '--disable-back-forward-cache',
      '--no-proxy-server', '--disable-quic', '--disable-webgl', `--ignore-certificate-errors-spki-list=${pins.join(',')}`,
      `--host-resolver-rules=${rules.join(', ')}, MAP * ~NOTFOUND`,
    ],
    viewport: laptop, hasTouch: true, reducedMotion: 'reduce', serviceWorkers: 'block',
  });
  context.setDefaultTimeout(12000);
  let successfulPair;
  await context.route('**/*', route => {
    const request = route.request();
    if (request.method() !== 'GET' || !allowed.has(request.url()) || request.url().includes(code)) {
      errors.add('unexpected request');
      return route.abort();
    }
    return route.continue();
  });
  context.on('requestfailed', request => {
    const failure = request.failure()?.errorText;
    // pair.js calls location.replace('/') on successful headers. That navigation
    // can abort the unread body of this request after Chromium accepts the cookie.
    if (request === successfulPair && failure === 'net::ERR_ABORTED') return;
    const url = request.url();
    if (blockedPage && url === origin + '/' && request.isNavigationRequest() &&
        request.frame().parentFrame() === blockedPage.mainFrame() && failure === 'net::ERR_BLOCKED_BY_RESPONSE') return;
    const path = allowed.has(url) ? url.slice(origin.length) : '<unexpected>';
    const reason = failure?.match(/^net::ERR_[A-Z_]+\b/)?.[0] ?? 'unknown';
    errors.add(`failed request ${path} (${reason} during ${step})`);
  });
  context.on('response', response => {
    if (response.url() === `${origin}/pair` && response.ok()) {
      pairings++;
      successfulPair = response.request();
    }
    if (response.status() === 401 && [origin + '/roster.json', origin + '/plan.svg'].includes(response.url())) return;
    if (response.status() === 403 && response.url() === origin + '/pair') return;
    if (!response.ok()) errors.add('unexpected response');
  });
  context.on('page', page => {
    page.on('pageerror', () => errors.add('page error'));
    page.on('console', message => {
      if (message.type() !== 'error') return;
      if (page === blockedPage && message.text().includes(origin) && message.text().includes('frame-ancestors')) return;
      // Chromium reports our deliberate anonymous requests and grant replay as resource errors.
      const url = message.location().url;
      if ([origin + '/roster.json', origin + '/plan.svg'].includes(url) &&
          message.text().startsWith('Failed to load resource: the server responded with a status of 401')) return;
      if (url === origin + '/pair' &&
          message.text().startsWith('Failed to load resource: the server responded with a status of 403')) return;
      errors.add('console error');
    });
    page.on('websocket', socket => {
      if (socket.url() !== `wss://${host}/v1`) errors.add('unexpected socket');
      streams++;
      socket.on('socketerror', () => errors.add('socket error'));
      socket.on('framesent', () => errors.add('client command'));
      socket.on('framereceived', ({ payload }) => {
        try {
          assert.ok(typeof payload === 'string');
          frames.push(JSON.parse(payload));
        } catch {
          errors.add('invalid frame');
        }
      });
    });
  });
}

async function closeBrowser() {
  if (!context) return;
  const browser = context.browser();
  context = undefined;
  await browser.close();
}

async function denied(page, ancestor, policy) {
  const before = streams;
  blockedPage = page;
  const violation = page.waitForEvent('console', message => message.type() === 'error' &&
    message.text().includes(origin) && message.text().includes(`frame-ancestors ${policy}`));
  await Promise.all([violation, page.goto(ancestor)]);
  const child = page.locator('iframe').contentFrame();
  assert.equal(await child.locator('input, #stage, [data-device]').count(), 0);
  assert.equal(streams, before);
  blockedPage = undefined;
}

async function journey(config) {
  const { code } = config;
  step = 'launching isolated browser';
  await launch(config);
  const page = await context.newPage();
  const field = page.getByLabel('One-time code');
  const submit = page.getByRole('button', { name: 'Pair this browser' });
  const connected = state => page.locator(`#connection[data-state="${state}"]`).waitFor();
  const view = name => page.locator(`#stage[data-view="${name}"]`).waitFor();
  const room = page.locator('[data-room="one"]');
  const row = page.locator('[data-device]').filter({ hasText: 'Arc' });
  const unplaced = page.locator('[data-device]').filter({ hasText: 'Unplaced' });
  const marker = page.locator('[data-pin]');
  const card = page.getByRole('dialog', { name: 'Arc', exact: true });
  const link = name => page.getByRole('link', { name, exact: true });
  const press = target => page.viewportSize().width === phone.width ? target.tap() : target.click();
  const noControls = async () => assert.equal(await page.locator(
    'input, [data-power], [data-setting], [data-toggle], [data-preset], [data-scene], button[data-pin]',
  ).count(), 0);

  async function unpaired(target) {
    await target.getByLabel('One-time code').waitFor();
    assert.equal(await target.locator('#stage, dialog, [data-device], [data-pin], img').count(), 0);
    for (const path of ['/roster.json', '/plan.svg']) {
      const status = await target.evaluate(async path => {
        const response = await fetch(path, { redirect: 'error' });
        await response.arrayBuffer();
        return response.status;
      }, path);
      assert.equal(status, 401);
    }
  }

  async function cleared(target) {
    assert.equal(await target.locator('#stage').textContent(), '');
    assert.equal(await target.locator('dialog, [data-room], [data-device], [data-pin], img').count(), 0);
    assert.equal(await target.evaluate(() => location.hash), '#overview');
    assert.equal((await target.evaluate(() => window.displayHealth())).ageSeconds, null);
  }

  async function fresh(start) {
    const before = streams;
    const [roster] = await Promise.all([page.waitForResponse(origin + '/roster.json'), start()]);
    assert.equal(roster.status(), 200);
    await connected('connected');
    await view('overview');
    assert.equal(streams, before + 1);
    return roster.json();
  }

  step = 'anonymous pairing frame denied';
  await denied(page, parent, "'none'");
  step = 'anonymous denial';
  framing(await page.goto(origin), null);
  await unpaired(page);
  assert.equal(streams, 0);
  assert.equal((await context.cookies()).length, 0);
  step = 'first-party pairing';
  await field.fill(code);
  // The map is detached on Clock. Verify the authenticated image response once,
  // not as a prerequisite for receiving a fresh snapshot on visibility changes.
  const [artwork, paired, roster] = await Promise.all([
    page.waitForResponse(origin + '/plan.svg'), page.waitForResponse(origin + '/'), fresh(() => submit.click()),
  ]);
  framing(paired, sidebar ? parent : null);
  assert.equal(artwork.status(), 200);
  assert.match(artwork.headers()['content-type'], /^image\/svg\+xml\b/);
  assert.equal(artwork.headers()['cache-control'], 'no-store');
  const cookies = await context.cookies();
  const session = cookies[0];
  assert.ok(cookies.length === 1 && session.name === '__Host-display' && session.domain === host &&
    session.path === '/' && session.httpOnly && session.secure && session.sameSite === 'Strict');
  const remaining = session.expires - Date.now() / 1000;
  assert.ok(remaining > 0 && remaining <= 61);
  assert.ok(await page.evaluate(() => document.cookie === '' && window.isSecureContext && self === top));

  // Validate the entire public projection, not just the labels that happen to be rendered.
  const [arc, missing] = roster.devices.map(device => device.id);
  assert.ok(arc !== missing && [arc, missing].every(id => /^d[a-f0-9]{12}$/.test(id)));
  assert.deepEqual(roster, {
    version: 1, rooms: [{ id: 'one', name: 'Gallery' }],
    devices: [{ id: arc, room: 'one', name: 'Arc', audio: false },
      { id: missing, room: 'one', name: 'Unplaced', audio: false }],
    plan: { pins: [{ id: arc, x: 0.24, y: 0.31 }] },
  });
  const unknown = { id: missing, availability: 'unknown' };
  const on = [{ id: arc, availability: 'available', on: true, brightness: 80 }, unknown];
  const unavailable = [{ id: arc, availability: 'unavailable' }, unknown];
  const off = [{ id: arc, availability: 'available', on: false, brightness: null }, unknown];

  for (const viewport of [laptop, phone]) {
    step = `map and list at ${viewport.width}px`;
    await page.setViewportSize(viewport);
    await press(link('Home'));
    await view('plan');
    const image = page.getByRole('img', { name: 'Floor plan' });
    await image.waitFor();
    assert.ok(await image.evaluate(node => node.complete && node.naturalWidth > 0 && node.naturalHeight > 0 &&
      node.currentSrc === location.origin + '/plan.svg'));
    await press(room);
    await row.filter({ hasText: '80%' }).waitFor();
    await unplaced.filter({ hasText: 'Unknown' }).waitFor();
    assert.equal(await page.locator('[data-device]').count(), 2);
    assert.equal(await marker.getAttribute('data-pin'), arc);
    await noControls();
    step = `pin detail, Back and screensaver at ${viewport.width}px`;
    await press(marker);
    await card.getByText('80%', { exact: true }).waitFor();
    await noControls();
    await page.goBack();
    await view('plan');
    assert.ok(await marker.evaluate(node => node === document.activeElement));
    await press(link('All devices'));
    await view('devices');
    await press(unplaced);
    const other = page.getByRole('dialog', { name: 'Unplaced' });
    await other.getByText('Unknown', { exact: true }).waitFor();
    await press(other.getByRole('button', { name: 'Close', exact: true }));
    await view('devices');
    await press(row);
    await card.waitFor();
    await press(link('Back to screensaver'));
    await view('overview');
  }

  step = 'opening private detail before hide';
  await press(room);
  await press(row);
  await card.waitFor();
  step = 'dispatching hidden visibility';
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  step = 'clearing hidden detail and readings';
  assert.deepEqual(await page.evaluate(() => window.displayHealth()),
    { version: 1, route: 'hidden', connection: 'suspended', ageSeconds: null });
  await cleared(page);
  step = 'resuming with fresh roster and socket';
  const resumed = await fresh(() => page.evaluate(() => {
    delete document.hidden;
    document.dispatchEvent(new Event('visibilitychange'));
  }));
  step = 'checking fresh projection after resume';
  assert.deepEqual(resumed, roster);
  await press(room);
  await row.filter({ hasText: '80%' }).waitFor();
  assert.deepEqual(frames.at(-1), on);

  await change('change');
  await row.filter({ hasText: 'Unavailable' }).waitFor();
  await connected('connected');
  assert.deepEqual(frames.at(-1), unavailable);
  await change('drop');
  await connected('stale');
  await row.filter({ hasText: 'Unavailable' }).waitFor();
  assert.equal(frames.at(-1), null);
  await change('restore');
  await connected('connected');
  await row.filter({ hasText: 'Off' }).waitFor();
  assert.deepEqual(frames.at(-1), off);
  assert.ok((await context.cookies(origin))[0].value === session.value);
  await press(row);
  await card.getByText('Off', { exact: true }).waitFor();
  await noControls();
  assert.equal(streams, 2);

  step = 'closing paired browser';
  // Close the direct tab first. Brave can restore open tabs on startup, which
  // would subscribe in the background before the sandbox navigation.
  await page.close();
  await closeBrowser();
  step = 'reopening paired profile';
  await launch(config);
  step = 'checking persisted cookie';
  const restored = (await context.cookies(origin))[0];
  assert.ok(restored && restored.value === session.value && Math.abs(restored.expires - session.expires) < 1);
  assert.equal((await context.cookies([parent, sibling])).length, 0);
  const reopened = await context.newPage();
  step = 'paired frame denied';
  await denied(reopened, sidebar ? sibling : parent, sidebar ? parent : "'none'");
  step = sidebar ? 'paired Webpage sandbox' : 'paired standalone';
  const [root, projection] = await Promise.all([
    reopened.waitForResponse(origin + '/'), reopened.waitForResponse(origin + '/roster.json'),
    reopened.goto(sidebar ? parent : origin),
  ]);
  framing(root, sidebar ? parent : null);
  assert.deepEqual(await projection.json(), roster);
  const viewer = sidebar ? reopened.frame({ url: url => url.origin === origin }) : reopened.mainFrame();
  assert.ok(viewer);
  assert.ok(await viewer.evaluate(() => window.isSecureContext && document.cookie === ''));
  assert.equal(await viewer.evaluate(() => self !== top), sidebar);
  await viewer.locator('#connection[data-state="connected"]').waitFor();
  assert.equal(streams, 3);
  assert.deepEqual(frames.at(-1), off);
  for (const viewport of [laptop, phone]) {
    await reopened.setViewportSize(viewport);
    const press = target => viewport === phone ? target.tap() : target.click();
    await press(viewer.locator('[data-room="one"]'));
    const device = viewer.locator('[data-device]').filter({ hasText: 'Arc' });
    await press(device);
    const detail = viewer.getByRole('dialog', { name: 'Arc', exact: true });
    await detail.getByText('Off', { exact: true }).waitFor();
    if (viewport === laptop) {
      step = 'keyboard close and return to device';
      const close = detail.getByRole('button', { name: 'Close', exact: true });
      assert.ok(await close.evaluate(node => node === document.activeElement));
      await reopened.keyboard.press('Enter');
      await viewer.locator('#stage[data-view="plan"]').waitFor();
      assert.ok(await device.evaluate(node => node === document.activeElement));
      await reopened.keyboard.press('Enter');
      await detail.waitFor();
      await press(viewer.getByRole('link', { name: 'Back to screensaver', exact: true }));
    }
  }
  await change('revoke');
  await viewer.locator('#connection[data-state="denied"]').waitFor();
  await cleared(viewer);
  step = 'unpaired reload and spent grant';
  framing(await reopened.goto(origin), null);
  await unpaired(reopened);
  await reopened.getByLabel('One-time code').fill(code);
  const [replay] = await Promise.all([reopened.waitForResponse(origin + '/pair'),
    reopened.getByRole('button', { name: 'Pair this browser' }).tap()]);
  assert.equal(replay.status(), 403);
  await reopened.getByText('Request a new code.', { exact: true }).waitFor();
  assert.equal(pairings, 1);
  assert.equal(streams, 3);
  step = 'read-only projection integrity';
  assert.ok(frames.every(frame => [null, on, unavailable, off].some(expected => isDeepStrictEqual(frame, expected))));
  step = `browser integrity: ${[...errors].join(', ')}`;
  assert.equal(errors.size, 0);
}

try {
  try {
    await journey(JSON.parse((await replies.next()).value));
  } finally {
    lab.stdin.end();
    try {
      await closeBrowser();
    } finally {
      await rm(profile, { recursive: true, force: true, maxRetries: 5 });
      assert.ok(await exited === 0 && !pipeFailed);
    }
  }
} catch (error) {
  // Browser errors and assertion diffs can contain the grant, cookie or raw records.
  const line = error.stack?.match(/rust_browser\.mjs:(\d+)/)?.[1] ?? 'unknown';
  const type = ['AssertionError', 'TimeoutError', 'TypeError', 'SyntaxError'].includes(error.name) ? error.name : 'Error';
  throw new Error(`Rust browser rehearsal failed: ${step} (${type}, line ${line})`);
}
console.log('PASS: isolated Rust HTTPS/WSS, direct pairing, profile restart, laptop and touch, privacy, HA loss, rename recovery, revocation,',
  sidebar ? 'synthetic Webpage sandbox and sibling denial' : 'standalone frame denial');
