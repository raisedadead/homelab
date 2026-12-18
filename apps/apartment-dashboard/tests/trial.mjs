import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdtemp, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { chromium } from 'playwright';

const executablePath = process.env.CHROMIUM_EXECUTABLE;

assert.ok(executablePath, 'Set CHROMIUM_EXECUTABLE to Brave Origin');

const capture = process.argv[2] === '--capture';

assert.equal(process.argv.length, capture ? 3 : 2, 'Usage: node tests/trial.mjs [--capture]');

const lab = spawn('.venv/bin/python', ['-B', '-m', 'tests.trial_lab'], { stdio: ['pipe', 'pipe', 'inherit'] });
const exited = once(lab, 'exit');
const lines = createInterface({ input: lab.stdout })[Symbol.asyncIterator]();

async function change(event) {
  lab.stdin.write(`${event}\n`);
  assert.equal((await lines.next()).value, 'ok', `HA fixture failed at ${event}`);
}

let browser;

try {
  const first = await lines.next();
  assert.ok(!first.done, 'Trial lab unavailable');
  const { origin, pin, code, passive, target, other } = JSON.parse(first.value);
  browser = await chromium.launch({ executablePath, args: [
    '--no-proxy-server', '--host-resolver-rules=MAP display.example.test 127.0.0.1, MAP * ~NOTFOUND',
    `--ignore-certificate-errors-spki-list=${pin}`, '--disable-webgl',
  ] });
  const errors = [];
  const commands = [];
  const confirmed = [];
  const sockets = origin.replace('https:', 'wss:');
  const ready = '#connection[data-state="connected"][data-control="ready"]';
  const power = `[data-power="${target}"]`;
  const reading = (page, id, state) => page.locator(`[data-device="${id}"][data-state="${state}"]`).waitFor();
  const pressed = (page, on) => page.locator(`${power}[aria-pressed="${on}"]:enabled:not([aria-busy=true])`).waitFor();

  async function pair(grant, writable) {
    const context = await browser.newContext({ hasTouch: true, reducedMotion: 'reduce', serviceWorkers: 'block' });
    context.setDefaultTimeout(7000);
    await context.route('**/*', route => {
      const url = new URL(route.request().url());

      if (url.origin !== origin || url.search || url.href.includes(code) || url.href.includes(passive)) {
        errors.push('Unexpected HTTP request');

        return route.abort();
      }

      return route.continue();
    });
    const page = await context.newPage();
    page.on('pageerror', error => errors.push(error.name));
    page.on('console', message => {
      if (message.type() === 'error') errors.push('Browser console error');
    });
    page.on('websocket', ws => {
      const control = writable && ws.url() === `${sockets}/control`;

      if (!control && ws.url() !== `${sockets}/v1`) errors.push('Unexpected socket');
      ws.on('framesent', ({ payload }) => {
        if (!control) errors.push('Read-only socket sent a command');
        else commands.push(JSON.parse(payload.toString()));
      });
      ws.on('framereceived', ({ payload }) => {
        const text = payload.toString();

        if (/light\.|entity_id|registry_id|access_token/.test(text)) errors.push('Unprojected HA frame');

        if (!control) return;
        const frame = JSON.parse(text);

        if (frame.type === 'state' && frame.record.id !== target) errors.push('Unexpected controllable light');

        if (frame.type === 'result' && frame.status === 'confirmed') confirmed.push(frame.requestId);
      });
    });
    await page.goto(origin);
    await page.getByLabel('One-time code').fill(grant);
    await page.getByRole('button', { name: 'Pair this browser' }).tap();
    await page.locator(writable ? ready : '#connection[data-state="connected"]:not([data-control])').waitFor();
    const cookies = await context.cookies(origin);
    assert.ok(cookies.length === 1 && cookies[0].secure && cookies[0].httpOnly && cookies[0].sameSite === 'Strict');
    await page.getByRole('link', { name: 'All devices' }).tap();
    await reading(page, target, 'off');
    await reading(page, other, 'off');
    assert.equal(await page.locator('[data-power]').count(), writable ? 1 : 0);
    assert.equal(await page.locator('[data-setting]').count(), 0);

    return page;
  }

  const viewer = await pair(passive, false);
  const page = await pair(code, true);
  await pressed(page, false);

  for (const on of [true, false]) {
    const state = on ? 'on' : 'off';
    await page.locator(power).tap();
    await change(`pending-${state}`);
    await page.locator(`${power}[aria-pressed="${!on}"][aria-busy=true][aria-disabled=true]`).waitFor();
    assert.equal(confirmed.length, commands.length - 1, 'Service acknowledgement is not device feedback');
    await change(state);
    await pressed(page, on);
    await reading(viewer, target, state);
    await reading(page, other, 'off');
  }

  assert.deepEqual(commands.map(({ id, change }) => ({ id, change })), [
    { id: target, change: { on: true } }, { id: target, change: { on: false } },
  ]);
  assert.deepEqual(confirmed, commands.map(request => request.requestId));

  // Lose only the command channel. The same page must keep its passive readings.
  await change('drop-control');
  await page.locator('#connection[data-state="connected"]:not([data-control])').waitFor();
  await reading(page, target, 'off');
  assert.equal(await page.locator('[data-power]').count(), 0);

  // Neither a visible neighbour nor the approved lamp's brightness is in scope.
  const refusals = await page.evaluate(({ target, other }) => new Promise((resolve, reject) => {
    const socket = new WebSocket(`wss://${location.host}/control`);
    const deadline = setTimeout(() => reject(new Error('No denial response')), 5000);
    const results = {};
    let sent = false;
    socket.onmessage = event => {
      const frame = JSON.parse(event.data);

      if (frame.type === 'state' && !sent) {
        sent = true;
        const common = { revision: frame.revision, expires: Date.now() + 3000 };
        socket.send(JSON.stringify({ ...common, requestId: 'other', id: other, change: { on: true } }));
        socket.send(JSON.stringify({ ...common, requestId: 'level', id: target, change: { brightness: 40 } }));
      } else if (frame.type === 'result') {
        results[frame.requestId] = frame.status;

        if (results.other && results.level) socket.close();
      }
    };

    socket.onclose = () => { clearTimeout(deadline); resolve(results); };
  }), { target, other });

  assert.deepEqual(refusals, { other: 'denied', level: 'denied' });
  await page.goto(origin);
  await page.locator(ready).waitFor();
  await page.locator('[data-room="one"]').first().tap();
  await pressed(page, false);
  await change('external-on');
  await pressed(page, true);
  await reading(viewer, target, 'on');
  const pinLink = page.locator(`[data-pin="${target}"][data-state="on"]`);
  await pinLink.waitFor();

  if (capture) {
    const path = join(await mkdtemp(join(tmpdir(), 'trial-')), 'synthetic.png');
    await writeFile(path, await page.screenshot(), { flag: 'wx', mode: 0o600 });
    console.log(`Synthetic control capture: ${path}`);
  }

  const room = page.locator('#stage[data-view="plan"] [data-active-room="one"]');
  const neighbour = room.locator(`[data-device="${other}"]`);
  const card = page.getByRole('dialog');

  for (const [link, id] of [[pinLink, target], [neighbour, other]]) {
    await link.tap();
    await card.waitFor();
    assert.equal(new URL(page.url()).hash, `#device/${id}`);

    if (id === target) await card.locator(`${power}[aria-pressed=true]:enabled`).waitFor();
    assert.equal(await card.locator('[data-power]').count(), id === target ? 1 : 0);
    assert.equal(await card.locator('[data-setting]').count(), 0);
    const close = card.getByRole('button', { name: 'Close', exact: true });
    assert.ok(await close.locator('svg').isVisible());
    await close.tap();
    await room.waitFor();
    assert.ok(await link.evaluate(node => node === document.activeElement));
    await pressed(page, true);
  }

  await pinLink.tap();
  await card.getByRole('link', { name: 'Back to screensaver', exact: true }).press('Enter');
  await page.locator('[data-view=overview]').waitFor();
  assert.deepEqual(commands.slice(2).map(request => request.requestId), ['other', 'level'],
    'Opening cards, closing them and returning to the screensaver must not send commands');
  await change('revoke');
  await page.locator('#connection[data-state="denied"]').waitFor();
  assert.equal(await page.locator('#stage').innerText(), '');
  await page.goto(origin);
  await page.getByLabel('One-time code').waitFor();
  await change('external-off');
  await reading(viewer, target, 'off');
  assert.equal(await viewer.locator('[data-power]').count(), 0);
  await change('finish');
  assert.deepEqual(errors, []);
} finally {
  await browser?.close();

  if (lab.exitCode === null) lab.stdin.end('exit\n');
  const [result] = await exited;
  assert.equal(result, 0, 'Trial lab failed');
}

console.log('PASS: isolated HA → paired TLS trial, explicit on and undo, delayed feedback, scope denial, external change, revocation and separate read-only viewer');
