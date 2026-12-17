// Optional physical smoke test. The new WebView receives only the local demo over ADB.
// No LAN listener, HA session, persistent app install, input injection into other tabs or settings changes.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { once } from 'node:events';
import { readFile, writeFile } from 'node:fs/promises';
import { setTimeout as delay } from 'node:timers/promises';
import { serve } from '../scripts/serve.mjs';

const validation = JSON.parse(await readFile('output/validation.json'));

assert.ok(validation.synthetic && validation.browser, 'Run make build before testing hardware');

const adb = (...args) => execFileSync('adb', args, { encoding: 'utf8', timeout: 12000 }).trim();

assert.equal(adb('get-state'), 'device');

assert.equal(adb('shell', 'pm list packages net.frameo.frame'), 'package:net.frameo.frame');

const token = randomUUID();
const start = `data:text/html;base64,${Buffer.from('<title>Studio preview</title>').toString('base64')}#${token}`;
const pkg = 'org.chromium.webview_shell';

adb('shell', `am start -W -a android.intent.action.VIEW -n ${pkg}/.WebViewBrowserActivity -d '${start}'`);

const pid = adb('shell', 'pidof', pkg);

assert.match(pid, /^\d+$/);

const port = adb('forward', 'tcp:0', `localabstract:webview_devtools_remote_${pid}`);
const { url, server } = await serve();
const origin = `http://127.0.0.1:${port}`;
const entry = `${url}/#${token}`;
let socket;

async function attach() {
  const deadline = Date.now() + 6000;

  do {
    const targets = await (await fetch(`${origin}/json/list`)).json();

    for (const target of targets) {
      if (target.url !== start) continue;
      const surface = JSON.parse(target.description);

      if (surface.attached && surface.visible) {
        const ws = new WebSocket(`ws://127.0.0.1:${port}/devtools/page/${target.id}`);
        await once(ws, 'open', { signal: AbortSignal.timeout(5000) });

        return ws;
      }
    }

    await delay(150);
  } while (Date.now() < deadline);

  throw new Error('Fresh WebView not found');
}

let seq = 0;
const pending = new Map();

function send(method, params = {}) {
  const id = ++seq;
  const { promise, resolve, reject } = Promise.withResolvers();
  const timer = setTimeout(() => reject(new Error(`Timeout: ${method}`)), 30000);
  pending.set(id, msg => msg.error ? reject(new Error(`${method}: ${msg.error.message}`)) : resolve(msg.result));
  socket.send(JSON.stringify({ id, method, params }));

  return promise.finally(() => { clearTimeout(timer); pending.delete(id); });
}

async function fulfill({ request, requestId }) {
  const endpoint = new URL(request.url);

  if (endpoint.origin !== url || request.method !== 'GET') {
    return send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' });
  }

  const response = await fetch(endpoint);

  const responseHeaders = [];

  for (const name of ['content-type', 'content-security-policy', 'cache-control']) {
    const value = response.headers.get(name);

    if (value !== null) responseHeaders.push({ name, value });
  }

  return send('Fetch.fulfillRequest', { requestId, responseCode: response.status, responseHeaders,
    body: Buffer.from(await response.arrayBuffer()).toString('base64') });
}

async function evaluate(expression) {
  const { result, exceptionDetails } = await send('Runtime.evaluate', {
    expression: `location.href === ${JSON.stringify(entry)} && !document.hidden && (${expression})`,
    awaitPromise: true, returnByValue: true,
  });

  if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);

  return result.value;
}

async function measure() {
  // Sample actual WebGL frame counter advances during one simulated orbit, not screen refresh rate.
  const point = await evaluate(`(() => {
    const rect = document.querySelector('#floorplan')._modelViewer.container.getBoundingClientRect();
    return { x: rect.x + rect.width * 0.3, y: rect.y + rect.height * 0.7 };
  })()`);

  assert.ok(point);

  const touch = (type, dx) => send('Input.dispatchTouchEvent', { type,
    touchPoints: dx == null ? [] : [{ x: point.x + dx, y: point.y }] });

  await touch('touchStart', 0);

  const sample = evaluate(`new Promise(resolve => {
    const { renderer } = document.querySelector('#floorplan')._modelViewer;
    const info = renderer.info.render, start = performance.now(), frame = info.frame;
    const tick = () => {
      const ms = performance.now() - start;
      if (ms < 1250) requestAnimationFrame(tick);
      else resolve({frames: info.frame - frame, ms: Math.round(ms), calls: info.calls,
        canvas: [renderer.domElement.width, renderer.domElement.height]});
    };
    requestAnimationFrame(tick);
  })`);

  try {
    // Input cadence must not wait for a wireless round trip per sample.
    const moves = [];

    for (let i = 1; i <= 80; i++) {
      moves.push(touch('touchMove', Math.round(150 * Math.sin(i * Math.PI / 80))));
      await delay(17);
    }

    await Promise.all(moves);
  } finally {
    await touch('touchEnd');
  }

  const data = await sample;
  assert.ok(data.frames > 0, 'Orbit did not redraw the scene');

  return { ...data, redrawsPerSecond: Math.round(data.frames * 1000 / data.ms) };
}

try {
  socket = await attach();
  socket.onmessage = ({ data }) => {
    const msg = JSON.parse(data);

    if (msg.id) pending.get(msg.id)?.(msg);
    else if (msg.method === 'Fetch.requestPaused') fulfill(msg.params).catch(error => socket.close(1000, error.name));
  };

  await send('Fetch.enable');
  const started = performance.now();
  await send('Page.navigate', { url: entry });
  const deadline = Date.now() + 25000;
  let ready;

  do {
    ready = await evaluate(`(() => {
      const card = document.querySelector('#floorplan');
      const error = document.querySelector('#error')?.textContent || (card?._modelLoadFailedUrl && card.shadowRoot.querySelector('[data-model-status]')?.textContent);
      if (error) return { error };
      if (!card?._modelViewer?.renderer.info.render.calls) return null;
      return { viewport: [innerWidth, innerHeight], dpr: devicePixelRatio,
        fits: document.documentElement.scrollWidth <= innerWidth && document.documentElement.scrollHeight <= innerHeight };
    })()`);

    if (ready) break;
    await delay(200);
  } while (Date.now() < deadline);

  assert.ok(ready, '3D preview not ready');

  if (ready.error) throw new Error(ready.error);
  const loadViaAdbMs = Math.round(performance.now() - started);
  console.log({ ...ready, loadViaAdbMs });
  const orbit = await measure();
  console.log({ orbit });
  validation.framePerformance = { ...ready, loadViaAdbMs, orbit };
  await writeFile('output/validation.json', JSON.stringify(validation, null, 2) + '\n');
  assert.ok(ready.fits, 'Panel overflow');
} finally {
  socket?.close();
  server.close();
  adb('forward', '--remove', `tcp:${port}`);
}
