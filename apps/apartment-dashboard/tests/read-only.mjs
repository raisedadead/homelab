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
    const page = await browser.newPage({ hasTouch: true, reducedMotion: 'reduce' });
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
  for (const [width, height] of [[1920,1080], [1920,1007], [1440,900], [1280,720], [390,844], [320,660]]) {
    await real.setViewportSize({ width, height });
    for (const area of roster.rooms) {
      await real.locator(`[data-room="${area.id}"]`).first().tap();
      for (const d of roster.devices.filter(d => d.room === area.id)) {
        await real.locator(`[data-device="${d.id}"]`).first().waitFor();
      }
      assert.ok(await real.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1 &&
        [...document.querySelectorAll('button,a')].every(el => {
          const b = el.getBoundingClientRect();
          return !b.width || (b.width >= 43.9 && b.height >= 43.9 && b.left >= -1 && b.right <= innerWidth + 1);
        })), `Navigation and hit areas at ${width}`);
    }
  }
  const unmapped = roster.devices.at(-1).id;
  assert.equal(await real.locator(`[data-pin="${unmapped}"]`).count(), 0);
  await real.locator(`[data-device="${unmapped}"]`).first().tap();
  await real.locator('[data-view=device]').waitFor();
  await real.locator('[data-back]').tap();
  await real.locator('[data-view=plan]').waitFor();
  await real.goForward();
  await real.locator('[data-view=device]').waitFor();
  await real.keyboard.press('Escape');
  await real.locator('[data-view=plan]').waitFor();
  await real.close();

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
  socket.send('{');await status('stale');await reading('18%');
  await page.clock.fastForward(1100);socket = await waitForSocket(3);
  socket.send(JSON.stringify([light]));await status('connected');
  await lamp.tap();await page.locator('[data-view=device]').waitFor();
  await page.clock.fastForward(91000);await page.locator('[data-view=overview]').waitFor();
  await page.goBack();await page.locator('[data-view=overview]').waitFor();
  await page.clock.fastForward(1100);socket = await waitForSocket(4);
  await socket.close({ code: 4403 });await status('denied');
  assert.equal(await page.locator('#stage').innerText(), '');
  await page.clock.fastForward(90000);assert.equal(sockets.length, 4);
  config = { ...fixture, version: 2 };
  await page.reload();await status('invalid');
  assert.equal(sockets.length, 4);
  assert.deepEqual(errors, []);
  console.log('PASS: fictional HA → browser, six viewports, read-only, stable focus and history, offline, stale, recovery, idle privacy, revocation');
} finally {
  proc.stdin.end('\n');
  await browser?.close();
  await exit;
}
