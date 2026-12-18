import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createInterface } from 'node:readline';
import { chromium } from 'playwright';

const lab = spawn('.venv/bin/python', ['-B', '-m', 'tests.gateway_lab'], { stdio: ['pipe', 'pipe', 'inherit'] });
const exited = once(lab, 'exit');
const lines = createInterface({ input: lab.stdout })[Symbol.asyncIterator]();
async function change(event) {
  lab.stdin.write(`${event}\n`);
  assert.equal((await lines.next()).value, 'ok');
}
let browser;
try {
  const first = await lines.next();
  assert.ok(!first.done, 'TLS rehearsal unavailable');
  const { origin, parent, denied, pin, code } = JSON.parse(first.value);
  const executablePath = process.env.CHROMIUM_EXECUTABLE;
  browser = await chromium.launch({ ...(executablePath ? { executablePath } : { channel: 'chrome' }), args: [
    '--no-proxy-server', '--host-resolver-rules=MAP *.example.test 127.0.0.1, MAP * ~NOTFOUND',
    `--ignore-certificate-errors-spki-list=${pin}`, '--disable-webgl',
  ] });
  const context = await browser.newContext({ hasTouch: true, reducedMotion: 'reduce' });
  context.setDefaultTimeout(5000);
  const errors = [];
  context.on('page', page => {
    page.on('pageerror', error => errors.push(error.name));
    page.on('websocket', ws => {
      if (ws.url() !== origin.replace('https:', 'wss:') + '/v1') errors.push('Wrong destination');
      ws.on('framesent', () => errors.push('Unexpected client command'));
    });
  });
  await context.route('**/*', route => {
    const url = new URL(route.request().url());
    if (![origin, parent, denied].includes(url.origin) || url.search || url.href.includes(code)) {
      errors.push('Unexpected request');
      return route.abort();
    }
    return route.continue();
  });
  const page = await context.newPage();
  const frame = page.frameLocator('iframe');
  const waitFor = (surface, state) => surface.locator(`#connection[data-state="${state}"]`).waitFor();
  await page.goto(parent);
  await frame.getByRole('link', { name: 'Open display directly' }).waitFor();
  assert.equal(await frame.locator('form').isVisible(), false);
  await page.goto(origin);
  await page.getByLabel('One-time code').fill(code);
  await page.getByRole('button', { name: 'Pair this browser' }).tap();
  await waitFor(page, 'empty');
  const cookies = await context.cookies(origin);
  assert.ok(cookies.length === 1 && cookies[0].secure && cookies[0].httpOnly && cookies[0].sameSite === 'Strict');
  assert.equal(await page.evaluate(() => document.cookie), '');
  await change('start');
  await waitFor(page, 'connected');
  const navigate = async surface => {
    await surface.locator('[data-room=one]').first().tap();
    await surface.locator('[data-view=plan]').waitFor();
    await surface.locator('[data-pin]:visible').first().waitFor();
    await surface.getByText('Arc', { exact: true }).first().waitFor();
  };
  await navigate(page);
  const reading = text => page.waitForFunction(text => document.querySelector('[data-device]')?.innerText.toLowerCase().includes(text), text);
  await reading('80%');
  await change('loss');
  await waitFor(page, 'stale');
  await reading('80%');
  const health = await page.evaluate(() => window.displayHealth());
  assert.deepEqual(health, { version: 1, route: 'plan', connection: 'stale', ageSeconds: health.ageSeconds });
  assert.ok(Number.isInteger(health.ageSeconds));
  await change('start');
  await waitFor(page, 'connected');
  await change('change');
  await reading('unavailable');
  await page.goto(denied);
  assert.equal(await frame.locator('#stage').count(), 0);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(parent);
  await waitFor(frame, 'connected');
  await navigate(frame);
  await frame.locator('[data-device]').first().tap();
  await frame.locator('[data-view=device]').waitFor();
  // Back changes only the child frame's history. No parent load event fires.
  await page.evaluate(() => history.back());
  await frame.locator('[data-view=plan]').waitFor();
  assert.ok(await frame.locator('[data-device]').first().evaluate(el => el === document.activeElement));
  await page.evaluate(() => history.forward());
  const card = frame.getByRole('dialog');
  await card.getByRole('link', { name: 'Back to screensaver', exact: true }).tap();
  await frame.locator('[data-view=overview]').waitFor();
  await page.evaluate(() => history.back());
  await card.waitFor();
  await card.getByRole('button', { name: 'Close', exact: true }).tap();
  await frame.locator('[data-view=plan]').waitFor();
  await page.reload();
  await waitFor(frame, 'connected');
  await change('revoke');
  await waitFor(frame, 'denied');
  assert.equal(await frame.locator('#stage').innerText(), '');
  await page.goto(origin);
  await page.getByLabel('One-time code').waitFor();
  await page.getByLabel('One-time code').fill(code);
  await page.getByRole('button').tap();
  await page.getByText('Request a new code.').waitFor();
  assert.deepEqual(errors, []);
  console.log('PASS: isolated HA → TLS gateway, pairing, expiry policy, command denial, stale and recovery, phone iframe, Back, denied parent, revocation');
} finally {
  await browser?.close();
  if (lab.exitCode === null) lab.stdin.end('exit\n');
  const [result] = await exited;
  assert.equal(result, 0, 'Gateway lab failed');
}
