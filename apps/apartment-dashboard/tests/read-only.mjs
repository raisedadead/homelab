import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createInterface } from 'node:readline';
import { chromium } from 'playwright';
import { parseRoster } from '../display/feed.js';

const fixture = {
  version: 1,
  rooms: [{ id: 'one', name: 'Gallery' }, { id: 'two', name: 'Workshop' }],
  devices: [
    { id: 'a', room: 'one', name: '<b>Reading lamp</b>', audio: false },
    { id: 'b', room: 'one', name: 'Window', audio: false },
    { id: 'c', room: 'two', name: 'Shelf', audio: false },
  ],
  plan: { pins: [{ id: 'a', x: 0.17, y: 0.28 }] },
};
const light = { id: 'a', availability: 'available', on: true, brightness: 61 };
const unknownPin = { id: 'extra', x: 0, y: 1 };
const duplicate = fixture.plan.pins[0];
for (const patch of [
  { version: 2 }, { rooms: [] }, { rooms: [...fixture.rooms, fixture.rooms[0]] },
  { devices: [...fixture.devices, fixture.devices[0]] },
  { devices: [{ ...fixture.devices[0], room: 'missing' }] },
  { devices: [{ ...fixture.devices[0], id: 'bad/route' }] },
]) assert.equal(parseRoster({ ...fixture, ...patch }), null);
const fallback = parseRoster({ ...fixture, plan: { pins: [duplicate, duplicate, unknownPin, { id: 'b', x: -1, y: 0 }] } });
assert.equal(fallback.plan, null);
assert.equal(fallback.devices.length, 3);

async function targets(page, description) {
  const failures = await page.evaluate(() => {
    const stage = document.querySelector('#stage');
    const failures = [];
    const surface = stage.querySelector('dialog[open]') ?? stage;
    const scroll = [stage, ...stage.querySelectorAll('.panel')].map(el => [el, el.scrollTop]);
    if (document.documentElement.scrollWidth > innerWidth + 1 || stage.scrollWidth > stage.clientWidth + 1) {
      failures.push('horizontal overflow');
    }

    for (const el of surface.querySelectorAll('button, a, summary, select')) {
      if (!el.getClientRects().length) continue;
      el.scrollIntoView({ block: 'center' });
      const b = el.getBoundingClientRect();
      const hit = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2);

      if (b.width < 47.9 || b.height < 47.9 || b.left < -1 || b.right > innerWidth + 1 || !el.contains(hit)) {
        failures.push(el.className || el.tagName);
      }
    }
    for (const [el, top] of scroll) el.scrollTop = top;
    return failures;
  });
  assert.deepEqual(failures, [], description);
}

const focused = locator => locator.evaluate(el => el === document.activeElement);
const screensaver = scope => scope.getByRole('link', { name: 'Back to screensaver', exact: true });

async function daylight(page) {
  assert.equal(await page.locator('#stage a[href="#overview"]').count(), 1);
  assert.equal(await page.getByRole('link', { name: 'Back', exact: true }).count(), 0);
  await screensaver(page).tap();
  await page.locator('[data-view=overview]').waitFor();
  assert.equal(new URL(page.url()).hash, '#overview');
  assert.ok(await focused(page.locator('.page')));
}

const proc = spawn('.venv/bin/python', ['-B', '-c', `
from scripts.display_preview import preview
with preview(interval=0.4) as port:
    print(port, flush=True)
    input()
`], { stdio: ['pipe', 'pipe', 'inherit'] });
const exit = once(proc, 'exit');
let browser;
try {
  const lines = createInterface({ input: proc.stdout });
  const { value: port } = await lines[Symbol.asyncIterator]().next();
  assert.match(port, /^\d+$/);
  const origin = `http://127.0.0.1:${port}`;
  const executablePath = process.env.CHROMIUM_EXECUTABLE;
  browser = await chromium.launch({ ...(executablePath ? { executablePath } : { channel: 'chrome' }), args: ['--disable-webgl'] });
  const errors = [];
  async function open() {
    const page = await browser.newPage({ hasTouch: true, reducedMotion: 'reduce', colorScheme: 'light' });
    page.setDefaultTimeout(4000);
    page.on('pageerror', error => errors.push(error.message));
    page.on('websocket', socket => {
      assert.equal(socket.url(), `ws://127.0.0.1:${port}/v1`);
      socket.on('framesent', () => errors.push('Unexpected browser message'));
    });
    await page.route('**/*', route => {
      const request = route.request();
      if (new URL(request.url()).origin === origin && request.method() === 'GET') return route.continue();
      errors.push('Unexpected HTTP request');
      return route.abort();
    });
    return page;
  }
  const real = await open();
  await real.goto(origin);
  await real.locator('#connection[data-state=connected]').waitFor();
  assert.match(await real.locator('#connection').innerText(), /Preview/);
  const roster = await real.evaluate(async () => (await fetch('/roster.json')).json());
  const room = roster.rooms[0].id;
  await real.locator(`[data-room="${room}"]`).first().tap();
  await real.locator('[data-view=plan]').waitFor();
  const globe = real.locator(`[data-device="${roster.devices[1].id}"]`).first();
  const before = await globe.innerText();
  await globe.focus();
  await real.waitForFunction(({ id, before }) => {
    const el = document.querySelector(`[data-device="${id}"]`);
    return el === document.activeElement && el.innerText !== before;
  }, { id: roster.devices[1].id, before });
  assert.equal(await real.locator('input, [data-toggle], [data-preset], [data-scene], dialog').count(), 0);
  const sizes = [[1920,1080], [1920,1007], [1440,900], [1280,720], [960,720], [768,1024], [390,844], [320,660]];
  const view = name => real.locator(`[data-view="${name}"]`).waitFor();
  await daylight(real);
  for (const theme of ['day', 'night']) {
    await real.getByRole('combobox', { name: 'Appearance' }).selectOption(theme === 'day' ? 'light' : 'dark');
    for (const [width, height] of sizes) {
      await real.setViewportSize({ width, height });
      const size = `${theme} ${width}×${height}`;
      assert.equal(await real.locator('html').getAttribute('data-theme'), theme);
      await targets(real, `Daylight · ${size}`);
      await real.locator(`[data-room="${room}"]`).tap();
      await view('plan');
      const pin = real.locator(`[data-pin="${roster.plan.pins[0].id}"]`);
      await pin.waitFor();
      await pin.tap();
      await view('device');
      assert.equal(await real.locator('dialog[open] h2').textContent(), roster.devices[0].name);
      await targets(real, `Device · ${size}`);
      const close = real.getByRole('dialog').getByRole('button', { name: 'Close', exact: true });
      assert.equal(await close.innerText(), '');
      assert.ok(await close.locator('svg').isVisible(), `Visible close icon · ${size}`);
      await close.tap();
      await view('plan');
      assert.ok(await focused(pin), `Back to map pin · ${size}`);
      for (const area of roster.rooms) {
        await real.locator('.primary').tap();
        await real.locator(`[data-room="${area.id}"]`).tap();
        const rows = real.locator('[data-device]');
        assert.deepEqual(await rows.evaluateAll(nodes => nodes.map(n => n.dataset.device)),
          roster.devices.filter(d => d.room === area.id).map(d => d.id));
        await targets(real, `Atlas · ${size}`);
      }

      await daylight(real);
    }
  }
  const unmapped = roster.devices.at(-1).id;
  await real.locator(`[data-room="${roster.devices.at(-1).room}"]`).tap();
  assert.equal(await real.locator(`[data-pin="${unmapped}"]`).count(), 0);
  await real.locator(`[data-device="${unmapped}"]`).first().tap();
  await real.locator('[data-view=device]').waitFor();
  await real.getByRole('button', { name: 'Close', exact: true }).press('Enter');
  await real.locator('[data-view=plan]').waitFor();
  await real.goForward();
  await real.locator('[data-view=device]').waitFor();
  await real.keyboard.press('Escape');
  await view('plan');
  assert.ok(await focused(real.locator(`[data-device="${unmapped}"]`)));
  await real.getByRole('link', { name: 'All devices' }).tap();
  await view('devices');
  await targets(real, 'Grouped device list on a narrow screen');
  assert.equal(await real.locator('[data-device]').count(), roster.devices.length);
  const speaker = real.locator(`[data-device="${roster.devices.find(d => d.audio).id}"]`);
  await speaker.focus();
  await real.keyboard.press('Enter');
  await view('device');
  assert.match(await real.locator('.detail').innerText(), /Playing[\s\S]*Volume[\s\S]*35%[\s\S]*Unmuted/);
  await real.keyboard.press('Escape');
  await view('devices');
  assert.ok(await focused(speaker));
  await real.locator('.section-link').first().tap();
  await view('plan');
  await real.goBack();
  await view('devices');
  assert.ok(await focused(real.locator('.section-link').first()));
  await daylight(real);
  await real.goBack();
  await view('devices');
  assert.ok(await focused(screensaver(real)));
  const active = await real.evaluate(() => window.displayHealth());
  assert.ok(Number.isInteger(active.ageSeconds) && active.ageSeconds >= 0);
  assert.deepEqual(active, { version: 1, route: 'devices', connection: 'connected', ageSeconds: active.ageSeconds });
  await real.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  assert.deepEqual(await real.evaluate(() => window.displayHealth()),
    { version: 1, route: 'hidden', connection: 'suspended', ageSeconds: null });
  assert.equal(await real.locator('#stage').innerText(), '');
  assert.equal(new URL(real.url()).hash, '#overview');
  await real.evaluate(() => {
    delete document.hidden;
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await real.locator('#connection[data-state=connected]').waitFor();
  await view('overview');
  await real.goBack();
  await view('overview');
  await real.close();

  // Exercise the same renderer with an alternate offline artwork URL, crowded
  // pins, more than a single rail of rooms and a list longer than the panel.
  const longName = 'Window'.repeat(18);
  const crowded = {
    ...fixture,
    rooms: [...fixture.rooms, ...Array.from({ length: 8 }, (_, i) => ({ id: `r${i}`, name: `${i} ${longName}` }))],
    devices: [...fixture.devices, ...Array.from({ length: 16 }, (_, i) => ({
      id: `d${i}`, room: 'one', name: `${longName} ${i}`, audio: false,
    }))],
    plan: { pins: [duplicate, { ...duplicate, id: 'c' }, { id: 'b', x: .24, y: duplicate.y }] },
  };
  const offline = await open();
  await offline.clock.install();
  await offline.route(`${origin}/`, route => route.fulfill({
    contentType: 'text/html',
    body: '<!doctype html><title>Offline</title><link rel="stylesheet" href="/view.css"><main id="stage"></main>',
  }));
  await offline.route('**/plan.svg', route => route.fulfill({ status: 404 }));
  await offline.goto(`${origin}/#device/a`);
  await offline.evaluate(async source => {
    const { createView } = await import('/view.js');
    const { parseRoster } = await import('/feed.js');
    const art = '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500"><rect width="800" height="500"/></svg>';
    window.render = createView(document.querySelector('#stage'), parseRoster(source),
      `data:image/svg+xml,${encodeURIComponent(art)}`);
  }, crowded);
  assert.equal(await offline.locator('.detail h2').textContent(), fixture.devices[0].name);
  assert.equal(await offline.locator('.detail b').count(), 0);
  const detail = offline.getByRole('dialog');
  assert.ok(await focused(detail.getByRole('button', { name: 'Close' })));
  await offline.keyboard.press('Shift+Tab');
  assert.ok(await focused(screensaver(detail)));
  await offline.keyboard.press('Enter');
  await offline.locator('[data-view=overview]').waitFor();
  await offline.keyboard.press('Escape');
  await offline.goBack();
  await detail.waitFor();
  assert.ok(await focused(screensaver(detail)));
  assert.equal(await offline.locator('[data-active-room]').getAttribute('data-active-room'), 'one');
  await offline.keyboard.press('Escape');
  await offline.locator('[data-view=plan]').waitFor();
  assert.ok(await focused(offline.locator('[data-device=a]')));
  await offline.setViewportSize({ width: 1920, height: 1007 });
  await offline.locator('[data-pin=b]').waitFor();
  assert.ok(await offline.locator('[data-pin=c]').isHidden());
  for (const [width, height] of [[1920,1007], [390,844], [320,660]]) {
    await offline.setViewportSize({ width, height });
    if (width < 400) await offline.locator('[data-pin=b]').waitFor({ state: 'hidden' });
    await targets(offline, `Long labels and crowded pins · ${width}`);
    const last = offline.locator('[data-device=d15]');
    // A resize can move scrolling from the side panel to the page without
    // changing focus. Calling focus() on the same link won't scroll it again.
    await last.scrollIntoViewIfNeeded();
    await last.focus();
    const scroll = () => offline.evaluate(() => [document.querySelector('#stage').scrollTop, document.querySelector('.panel').scrollTop]);
    const position = await scroll();
    assert.ok(position.some(value => value > 0));
    await offline.keyboard.press('Enter');
    await offline.locator('[data-view=device]').waitFor();
    assert.equal(await offline.locator('[role=status]').textContent(), `Gallery · ${longName} 15`);
    await targets(offline, `Long device title · ${width}`);
    await offline.keyboard.press('Escape');
    await offline.locator('[data-view=plan]').waitFor();
    assert.deepEqual(await scroll(), position);
    assert.ok(await focused(last));
  }

  await offline.locator('.primary').tap();
  await offline.locator('[data-room=two]').tap();
  await offline.locator('[data-pin=c]').waitFor();
  assert.ok(await offline.locator('[data-pin=a]').isHidden());
  await offline.locator('.primary').tap();
  await offline.locator('[data-room=r7]').tap();
  assert.equal(await offline.locator('h1').textContent(), `7 ${longName}`);
  assert.equal(await offline.locator('.summary').textContent(), 'No devices');
  await offline.keyboard.press('Escape');
  await offline.locator('.directory').waitFor();
  await daylight(offline);
  await targets(offline, 'Daylight long room names');
  await offline.locator('.devices').tap();
  await offline.locator('[data-device=c]').tap();
  await daylight(offline);
  await offline.goBack();
  await detail.waitFor();
  assert.ok(await offline.locator('.catalog').isVisible());
  await offline.goForward();
  await offline.locator('[data-view=overview]').waitFor();
  await offline.clock.fastForward(91000);
  await offline.goBack();
  await offline.locator('[data-view=overview]').waitFor();
  assert.equal(await offline.locator('.detail, .catalog, [data-device]').count(), 0);
  await offline.locator('[data-room=one]').tap();
  await offline.locator('[data-device=a]').tap();
  await offline.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
    document.dispatchEvent(new Event('visibilitychange'));
    delete document.hidden;
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await offline.goBack();
  await offline.locator('[data-view=overview]').waitFor();
  assert.equal(await offline.locator('.detail, .atlas, [data-device], [data-pin]').count(), 0);
  await offline.evaluate(() => window.render.destroy());
  assert.equal(await offline.locator('#stage').innerText(), '');
  await offline.close();

  // Use a controlled upstream to check failures without waiting for a real timeout.
  const page = await open();
  await page.clock.install();
  const sockets = [];
  let nextSocket = Promise.withResolvers();
  await page.routeWebSocket('**/v1', ws => {
    ws.onMessage(() => errors.push('Unexpected command'));
    sockets.push(ws);
    nextSocket.resolve(ws);
  });
  let config = fixture;
  await page.route('**/roster.json', route => route.fulfill({ json: config }));
  await page.route('**/plan.svg', route => route.fulfill({ status: 404 }));
  const status = name => page.locator(`#connection[data-state="${name}"]`).waitFor();
  const waitForSocket = async count => {
    const timeout = AbortSignal.timeout(4000);
    const socket = await Promise.race([nextSocket.promise, new Promise((_, reject) => {
      timeout.addEventListener('abort', () => reject(timeout.reason), { once: true });
    })]);
    nextSocket = Promise.withResolvers();
    assert.equal(sockets.length, count);
    return socket;
  };
  await page.goto(origin);
  await page.locator('[data-view=overview]').waitFor();
  let socket = await waitForSocket(1);
  socket.send('null');await status('empty');
  socket.send(JSON.stringify([light]));await status('connected');
  await page.locator('[data-room=one]').first().tap();
  const lamp = page.locator('[data-device=a]').first();
  assert.ok(await page.locator('.map').isHidden());
  await targets(page, 'List-only access with broken artwork');
  await lamp.focus();
  assert.match(await lamp.innerText(), /<b>Reading lamp<\/b>/);
  const reading = text => page.waitForFunction(text => document.querySelector('[data-device=a]')?.innerText.toLowerCase().includes(text), text);
  await reading('61%');
  socket.send(JSON.stringify([light, light]));await reading('unknown');
  socket.send(JSON.stringify([{ id: 'a', availability: 'unavailable' }]));await reading('unavailable');
  socket.send(JSON.stringify([{ ...light, brightness: 0 }]));await reading('0%');
  socket.send(JSON.stringify([light]));await reading('61%');
  socket.send('null');await status('stale');await reading('61%');
  socket.send(JSON.stringify([light]));await status('connected');
  await page.clock.fastForward(46000);await status('stale');
  await page.clock.fastForward(1100);socket = await waitForSocket(2);
  await status('stale');await reading('61%');
  socket.send(JSON.stringify([{ ...light, brightness: 18 }]));await status('connected');await reading('18%');
  assert.ok(await focused(lamp));
  assert.equal(await page.locator('.panel[data-active-room]').getAttribute('data-active-room'), 'one');
  socket.send('{');await status('stale');await reading('18%');
  await page.clock.fastForward(1100);socket = await waitForSocket(3);
  socket.send(JSON.stringify([light]));await status('connected');
  await lamp.tap();await page.locator('[data-view=device]').waitFor();
  await page.clock.fastForward(91000);await page.locator('[data-view=overview]').waitFor();
  await page.goBack();await page.locator('[data-view=overview]').waitFor();
  await page.clock.fastForward(1100);socket = await waitForSocket(4);
  await socket.close({ code: 4403 });await status('denied');
  assert.equal(await page.locator('#stage').innerText(), '');
  await page.getByRole('link', { name: 'Pair again' }).tap({ trial: true });
  await page.clock.fastForward(90000);assert.equal(sockets.length, 4);
  config = { ...fixture, version: 2 };
  await page.reload();await status('invalid');
  assert.equal(sockets.length, 4);
  assert.deepEqual(errors, []);
  console.log('PASS: fictional HA → browser, both themes, eight viewports, room and device journeys, pin fallback, focus, privacy, stale recovery, revocation');
} finally {
  proc.stdin.end('\n');
  await browser?.close();
  await exit;
}
