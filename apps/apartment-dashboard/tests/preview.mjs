import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';
import { chromium } from 'playwright';
import { PNG } from 'pngjs';
import { serve } from '../scripts/serve.mjs';

const report = JSON.parse(await readFile('output/validation.json'));
const { server, url } = await serve();
const errors = [];
const light = 'light.demo_pendant';
const sensor = 'sensor.demo_temperature';
const shot = name => `output/preview/${name}.png`;

const layouts = [
  ['landscape', 1920, 1080], ['webview', 1920, 1007], ['desktop', 1440, 900],
  ['tablet', 1080, 1847], ['phone', 390, 844], ['compact', 320, 640],
];

// Playwright's iframe hit test uses unscaled child coordinates. Tap the physical
// screen, accounting for both letterboxing and the wrapper's uniform scale.
async function tapOnFrame(page, control) {
  const box = await page.locator('iframe').boundingBox();

  const point = await control.evaluate(element => {
    const rect = element.getBoundingClientRect();

    return [(rect.x + rect.width / 2) / innerWidth, (rect.y + rect.height / 2) / innerHeight];
  });

  await page.touchscreen.tap(box.x + point[0] * box.width, box.y + point[1] * box.height);
}

// Read actual draw calls and projected node locations, not just the controls beside the card.
function inspectScene() {
  const viewer = document.querySelector('#floorplan')._modelViewer;
  const { renderer, scene, markerButtons, container, camera, THREE, zoneGroup } = viewer;
  const bounds = container.getBoundingClientRect();

  const markers = markerButtons.map(({ button }) => {
    const rect = button.getBoundingClientRect();
    const icon = button.querySelector('svg').getBoundingClientRect();
    const name = button.dataset.entity.startsWith('light.') ? 'pendant' : 'thermometer';
    const p = scene.getObjectByName(name).getWorldPosition(new THREE.Vector3()).project(camera);
    const x = bounds.left + (1 + p.x) * bounds.width / 2;
    const y = bounds.top + (1 - p.y) * bounds.height / 2;

    return { x: rect.x, y: rect.y, right: rect.right, bottom: rect.bottom,
      aligned: rect.left <= x && x <= rect.right && rect.top <= y && y <= rect.bottom &&
        Math.abs(icon.left + icon.right - rect.left - rect.right) < 2 &&
        Math.abs(icon.top + icon.bottom - rect.top - rect.bottom) < 2,
      visible: !button.hidden && rect.width > 0 && rect.height > 0 && rect.x >= bounds.x &&
        rect.right <= bounds.right && rect.top >= bounds.top && rect.bottom <= bounds.bottom };
  });

  const layers = [];
  zoneGroup.traverse(node => {
    const uniforms = node.material?.uniforms;

    if (!uniforms?.uBrightness || !node.parent.isGroup || node.parent === zoneGroup) return;
    const box = new THREE.Box3().setFromObject(node);
    layers.push({ min: box.min.toArray(), max: box.max.toArray(), brightness: uniforms.uBrightness.value });
  });

  return { markers, layers, calls: renderer.info.render.calls, triangles: renderer.info.render.triangles,
    overflow: document.documentElement.scrollWidth > innerWidth };
}

function meanColor(buffer) {
  const { data, width, height } = PNG.sync.read(buffer);
  const rgb = [0, 0, 0];

  for (let i = 0; i < data.length; i += 4) {
    for (let k = 0; k < 3; k++) rgb[k] += data[i + k];
  }

  return rgb.map(value => value / (width * height));
}

let browser;

try {
  for (const path of ['/inputs/entities.yaml', '/STATUS.md', '/config/floorplan.json', '/.omp/mcp.json',
    '/output/private/scan.svg', '/inputs/scans/scan.usdz', '/frame/../STATUS.md', '/preview/index.html']) {
    assert.equal((await fetch(url + path)).status, 404);
  }

  const executablePath = process.env.CHROMIUM_EXECUTABLE;

  browser = await chromium.launch({
    ...executablePath ? { executablePath } : { channel: 'chrome' },
    args: ['--enable-unsafe-swiftshader'],
  });
  const page = await browser.newPage({ hasTouch: true });
  page.setDefaultTimeout(8000);
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', msg => {
    if (msg.type() === 'warning' && msg.text().includes('could not be loaded')) console.warn(msg.text());
  });
  await page.route('**/*', route => {
    if (new URL(route.request().url()).origin === url) return route.continue();
    errors.push('Unexpected external request');

    return route.abort();
  });

  const ready = async () => {
    await page.waitForFunction(() => document.querySelector('#floorplan')?._modelViewer?.renderer.info.render.triangles > 0);
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
    assert.deepEqual(errors, []);
  };

  const state = (id, value, attributes) => page.evaluate(args => window.mockHass.setState(...args), [id, value, attributes ?? {}]);
  const marker = id => page.locator(`#floorplan .model-marker[data-entity="${id}"]`);
  const metrics = {};

  for (const [route, height] of [['/frame', 1080], ['/frame?webview', 1007]]) {
    const response = await page.goto(url + route);

    assert.equal(response.headers()['x-frame-options'], 'DENY');

    const frame = page.frameLocator('iframe');
    const row = frame.getByRole('button', { name: 'Pendant', exact: true });

    await row.waitFor();

    for (const viewport of [{ width: 1280, height: 800 }, { width: 1100, height: 500 }]) {
      await page.setViewportSize(viewport);

      await page.waitForFunction(() => {
        const rect = document.querySelector('iframe').getBoundingClientRect();

        return Math.abs(rect.width - innerWidth) < 1 || Math.abs(rect.height - innerHeight) < 1;
      });

      const box = await page.locator('iframe').boundingBox();

      assert.ok(Math.abs(2 * box.x + box.width - viewport.width) < 1);
      assert.ok(Math.abs(2 * box.y + box.height - viewport.height) < 1);
      assert.deepEqual(await row.evaluate(() => [innerWidth, innerHeight]), [1920, height]);
    }

    await tapOnFrame(page, row);
    assert.equal(await row.getAttribute('aria-pressed'), 'false');
    await tapOnFrame(page, frame.getByRole('button', { name: 'Movie' }));
    assert.equal(await row.getAttribute('aria-pressed'), 'true');
    assert.equal(await frame.getByRole('slider', { name: 'Brightness' }).inputValue(), '20');
    assert.deepEqual(errors, []);
  }

  for (const [name, width, height] of layouts) {
    await page.setViewportSize({ width, height });
    await page.goto(url);
    await ready();
    await page.screenshot({ path: shot(name), fullPage: true });

    if (width >= 1440) assert.ok(await page.evaluate(() => document.documentElement.scrollHeight <= innerHeight),
      `${name} must fit the wide screen without scrolling`);
    const { markers, overflow, calls, triangles } = await page.evaluate(inspectScene);
    assert.ok(!overflow && markers.length === 2 && markers.every(m => m.visible && m.aligned), `${name}: ${JSON.stringify(markers)}`);
    const [a, b] = markers;
    assert.ok(a.right <= b.x || b.right <= a.x || a.bottom <= b.y || b.bottom <= a.y, `${name} markers overlap`);
    assert.ok(triangles >= report.asset.triangles && calls > 0);
    metrics[name] = { width, height, calls, triangles, underDrawCallTarget: calls < 100 };
  }

  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto(url);
  await ready();
  const toggle = page.locator('#light-toggle');
  await marker(light).tap();
  await page.waitForSelector('#light-toggle[aria-pressed="false"]');
  await ready();
  assert.equal((await page.evaluate(inspectScene)).layers.length, 0);
  const canvas = page.locator('#floorplan [data-model-viewer] canvas:not([data-axes-gizmo])');
  const sample = async name => meanColor(await canvas.screenshot({ path: shot(name) }));
  const levels = [await sample('off')];
  await toggle.tap();
  assert.equal(await toggle.getAttribute('aria-pressed'), 'true');

  for (const level of [10, 50, 100]) {
    await page.locator('#brightness').fill(String(level));
    await ready();
    const { layers, markers } = await page.evaluate(inspectScene);
    assert.ok(markers.every(m => m.visible && m.aligned), `Detached marker at ${level}%`);
    assert.ok(layers.length > 0, 'No rendered floor light');

    for (const { min, max, brightness } of layers) {
      // Rectangular fixture: the actual shader triangles must stay inside the room.
      assert.ok(min[0] >= -0.001 && max[0] <= 5.001 && min[2] >= -4.001 && max[2] <= 0.001 && brightness > 0);
    }

    const color = await sample(`brightness-${level}`);
    assert.ok(color[0] > levels.at(-1)[0], `No red-channel increase at ${level}%: ${JSON.stringify([...levels, color])}`);
    levels.push(color);
  }

  await page.locator('#color').fill('#2277ff');
  await ready();
  const blue = await sample('blue');
  assert.ok(blue[2] > levels.at(-1)[2] && blue[0] < levels.at(-1)[0], 'No visible blue shift');

  const current = page.locator('#presets [aria-current="true"]');

  for (const [name, level, hex] of [['Read', 100, '#ffffff'], ['Relax', 55, '#ffb256'], ['Movie', 20, '#ff5540']]) {
    const preset = page.getByRole('button', { name, exact: true });

    await preset.focus();
    await page.keyboard.press('Enter');
    await ready();
    assert.equal(await current.innerText(), name);
    assert.equal(await page.locator('#brightness').inputValue(), String(level));
    assert.equal(await page.locator('#color').inputValue(), hex);
    assert.ok((await page.evaluate(inspectScene)).layers.length > 0);
  }

  await page.locator('#brightness').fill('50');
  assert.equal(await current.count(), 0);
  await state(light, 'on', { brightness: 51 });
  assert.equal(await current.innerText(), 'Movie');
  await toggle.tap();
  assert.equal(await current.count(), 0);
  await state(sensor, '19.5');
  await marker(sensor).tap();
  await page.waitForSelector('#sensor:focus');
  assert.match(await page.locator('#temperature').innerText(), /19\.5/);

  for (const missing of ['unknown', 'unavailable']) {
    await state(light, missing);
    await state(sensor, missing);

    for (const id of ['light-toggle', 'brightness', 'color']) assert.ok(await page.locator('#' + id).isDisabled());
    assert.ok(await page.getByRole('button', { name: 'Relax' }).isDisabled());
    assert.equal(await current.count(), 0);
    assert.ok(!/19\.5/.test(await page.locator('#temperature').innerText()));
    assert.ok(await marker(sensor).evaluate(el => el.classList.contains('offline')));
  }

  await state(sensor, '21');
  await state(light, 'off');
  assert.ok(await toggle.isEnabled());
  await page.locator('#day').tap();
  await ready();
  assert.equal(await page.locator('body').getAttribute('data-theme'), 'day');
  await page.screenshot({ path: shot('daylight'), fullPage: true });
  await page.locator('#amber').tap();
  await ready();
  assert.equal(await page.locator('body').getAttribute('data-theme'), 'amber');
  report.browser = { chrome: browser.version(), layouts: metrics, meanRGB: { levels, blue },
    passed: ['scaled frame interaction', 'GLB load', 'anchor projection', 'marker tap', 'off/10/50/100%', 'floor clipping', 'color', 'presets',
      'external sensor', 'unknown/unavailable', 'day/night', 'no external requests', 'private paths excluded'] };
  await writeFile('output/validation.json', JSON.stringify(report, null, 2) + '\n');
  console.log('Browser proof:', report.browser.passed.join(', '), metrics);
} finally {
  await browser?.close();
  server.close();
}
