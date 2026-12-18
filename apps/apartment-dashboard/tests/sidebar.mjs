import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createInterface } from 'node:readline';
import { chromium } from 'playwright';

const executablePath = process.env.CHROMIUM_EXECUTABLE;

assert.ok(executablePath, 'Set CHROMIUM_EXECUTABLE to Brave Origin');

assert.ok(!process.env.DEBUG && !process.env.PWDEBUG, 'Run without browser debugging or protocol logs');

const lab = spawn('.venv/bin/python', ['-B', '-m', 'tests.sidebar_lab'], {
  stdio: ['pipe', 'ignore', 'inherit', 'pipe'], timeout: 130000,
});

const exited = once(lab, 'exit');
const lines = createInterface({ input: lab.stdio[3] })[Symbol.asyncIterator]();
let browser;
let step = 'starting isolated HA';

async function change(event) {
  step = event;
  lab.stdin.write(`${event}\n`);
  assert.ok((await lines.next()).value === 'ok');
}

try {
  const { origin, parent, pin, token, code } = JSON.parse((await lines.next()).value);
  step = 'launching browser';
  browser = await chromium.launch({ executablePath, timeout: 12000, args: [
    '--no-proxy-server', '--disable-webgl', `--ignore-certificate-errors-spki-list=${pin}`,
    '--host-resolver-rules=MAP ha.example.test 127.0.0.1, MAP display.example.test 127.0.0.1, MAP * ~NOTFOUND',
  ] });
  // Pre-authenticate only HA's origin in an ephemeral context. HA validates its
  // own read-only account; the display still requires first-party pairing.
  const session = JSON.stringify({ hassUrl: parent, access_token: token, expires: Date.now() + 120000 });

  // HA expects a real ServiceWorkerRegistration on HTTPS. Playwright's
  // 'block' mode returns undefined instead, breaking HA's update listener.
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 }, hasTouch: true, reducedMotion: 'reduce',
    storageState: { cookies: [], origins: [{ origin: parent, localStorage: [{ name: 'hassTokens', value: session }] }] },
  });

  context.setDefaultTimeout(10000);
  const errors = [];
  context.on('serviceworker', worker => {
    if (worker.url() !== `${parent}/sw-modern.js`) errors.push('Unexpected service worker');
  });
  await context.route('**/*', route => {
    const url = new URL(route.request().url());

    if ((url.origin !== origin && url.origin !== parent) || (url.origin === origin && url.search) ||
        url.href.includes(code) || url.href.includes(token)) {
      errors.push('Unexpected request');

      return route.abort();
    }

    return route.continue();
  });
  context.on('page', page => {
    page.on('pageerror', error => errors.push(error.name));
    page.on('websocket', socket => {
      if (socket.url() === `${parent.replace('https:', 'wss:')}/api/websocket`) return;

      if (socket.url() !== `${origin.replace('https:', 'wss:')}/v1`) errors.push('Unexpected socket');
      socket.on('framesent', () => errors.push('Command on read-only socket'));
      socket.on('framereceived', ({ payload }) => {
        if (/light\.|entity_id|registry_id|access_token/.test(payload.toString())) errors.push('Raw HA record');
      });
    });
  });

  const page = await context.newPage();
  const iframe = page.locator('hui-iframe-card iframe');
  const display = iframe.contentFrame();
  const connected = state => display.locator(`#connection[data-state="${state}"]`).waitFor();
  const view = name => display.locator(`#stage[data-view="${name}"]`).waitFor();
  const card = display.getByRole('dialog', { name: 'Arc', exact: true });
  const screensaver = surface => surface.getByRole('link', { name: 'Back to screensaver', exact: true });
  const native = page.locator('hui-entities-card').getByText('Native lamp', { exact: true });
  const direct = display.getByRole('link', { name: 'Open display directly' });
  const picker = display.getByRole('combobox', { name: 'Appearance' });
  const row = display.locator('[data-device]').filter({ hasText: 'Arc' });
  const press = target => page.viewportSize().width === 320 ? target.tap() : target.click();

  async function sidebar(id) {
    step = `opening ${id} at ${page.viewportSize().width}px`;

    if (page.viewportSize().width === 320) await page.locator('ha-menu-button ha-icon-button').tap();
    await press(page.locator(`#sidebar-panel-${id}`));

    if (id === 'native-room') await native.waitFor();
    else await iframe.waitFor();
    assert.ok(new URL(page.url()).pathname.startsWith(`/${id}`));
  }

  step = 'loading native dashboard';
  await page.goto(`${parent}/native-room`);
  await native.waitFor();
  await sidebar('wall-display');
  await direct.waitFor();
  assert.ok(await iframe.evaluate(frame => frame.hasAttribute('sandbox') && frame.sandbox.contains('allow-scripts') &&
    frame.sandbox.contains('allow-same-origin') && !frame.sandbox.contains('allow-top-navigation')));
  assert.equal(await display.locator('form').isVisible(), false);
  step = 'first-party pairing';
  const [pair] = await Promise.all([context.waitForEvent('page'), direct.click()]);
  await pair.getByLabel('One-time code').fill(code);
  await pair.getByRole('button', { name: 'Pair this browser' }).click();
  await pair.locator('#connection[data-state="connected"]').waitFor();
  const cookies = await context.cookies(origin);
  assert.ok(cookies.length === 1 && cookies[0].secure && cookies[0].httpOnly && cookies[0].sameSite === 'Strict');
  assert.ok(!(await context.cookies(parent)).some(cookie => cookie.name === cookies[0].name));
  await pair.close();

  for (const viewport of [{ width: 1440, height: 900 }, { width: 320, height: 660 }]) {
    await sidebar('native-room');
    await page.setViewportSize(viewport);
    await sidebar('wall-display');
    await connected('connected');
    step = `device deep link and X at ${viewport.width}px`;
    await card.waitFor();
    assert.equal(await display.locator('[data-power], [data-setting]').count(), 0);
    await press(card.getByRole('button', { name: 'Close', exact: true }));
    await view('plan');

    if (viewport.width === 1440) await picker.selectOption('dark');
    else assert.equal(await picker.inputValue(), 'dark');
    assert.equal(await display.locator('html').getAttribute('data-theme'), 'night');

    step = `screensaver, room and browser Back at ${viewport.width}px`;
    await press(screensaver(display));
    await view('overview');
    await press(display.locator('[data-room="one"]'));
    await view('plan');
    await press(row);
    await card.waitFor();
    // A child-only history entry does not fire a parent navigation event.
    const outer = page.url();
    await page.evaluate(() => history.back());
    await view('plan');
    assert.ok(page.url() === outer && await row.evaluate(node => document.activeElement === node));
    await press(display.getByRole('link', { name: 'All devices' }));
    await view('devices');
    await press(row);
    await press(screensaver(card));
    await view('overview');
    await press(display.getByRole('link', { name: 'Home', exact: true }));
    await display.locator('[data-pin]:visible').waitFor();
    await press(display.locator('[data-room="one"]'));
    await row.filter({ hasText: '80%' }).waitFor();
  }

  await change('change');
  await row.filter({ hasText: 'Off' }).waitFor();
  await change('loss');
  await connected('stale');
  await row.filter({ hasText: 'Off' }).waitFor();
  await change('recover');
  await connected('connected');
  await row.filter({ hasText: '40%' }).waitFor();
  await press(row);
  await card.waitFor();
  await change('revoke');
  await connected('denied');
  assert.equal(await display.locator('#stage').textContent(), '');
  assert.equal(await display.locator('dialog, [data-device], [data-pin], img').count(), 0);
  await sidebar('native-room');
  await sidebar('wall-display');
  await direct.waitFor();
  assert.equal(await display.locator('#stage').count(), 0);
  await sidebar('native-room');
  step = `browser integrity: ${errors.join(', ')}`;
  assert.deepEqual(errors, []);
} catch (error) {
  // Browser call logs can include form values. Report the step and line only.
  const line = error.stack?.match(/sidebar\.mjs:(\d+)/)?.[1];
  throw new Error(`Sidebar failed: ${step} (${error.name}, line ${line})`);
} finally {
  await browser?.close();
  lab.stdin.end();
  const [status] = await exited;
  assert.equal(status, 0, 'HA sidebar lab did not stop cleanly');
}

console.log('PASS: isolated HA Webpage sidebar, pairing, laptop and phone screensaver, X, Back, appearance, live HA, loss, recovery, revocation and independent native navigation');
