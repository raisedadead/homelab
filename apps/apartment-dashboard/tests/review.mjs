// Pass only an owner-private, local interactive file. Never emit device data,
// screenshots, browser diagnostics or assertion values from a household review.
import { realpath, stat } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright';

const check = condition => { if (!condition) throw new Error(); };
let step = 'protected file';
let browser;
try {
  const path = await realpath(process.argv[2]);
  const url = pathToFileURL(path).href;
  check(!path.startsWith(await realpath('../..') + '/'));
  check(((await stat(path)).mode & 0o777) === 0o600);
  const executablePath = process.env.CHROMIUM_EXECUTABLE;
  check(executablePath);
  step = 'isolated browser';
  browser = await chromium.launch({ executablePath, args: ['--disable-webgl', '--host-resolver-rules=MAP * ~NOTFOUND'] });
  const page = await browser.newPage({ offline: true, hasTouch: true, reducedMotion: 'reduce',
    serviceWorkers: 'block', viewport: { width: 1920, height: 1080 } });
  page.setDefaultTimeout(4000);
  let failed = false;
  page.on('pageerror', () => { failed = true; });
  page.on('websocket', () => { failed = true; });
  await page.route('**/*', route => {
    if (route.request().url().split('#')[0] === url) return route.continue();
    failed = true;
    return route.abort();
  });
  const view = name => page.locator(`[data-view=${name}]`).waitFor();
  const stage = page.locator('#stage');
  const status = page.locator('#connection');
  const scenario = kind => page.locator('.scenarios select').selectOption(kind);
  const pins = page.locator('[data-pin]');
  const current = page.locator('.pin.selected:visible').first();
  const selected = page.locator('[data-room][aria-current]');
  const power = page.locator('.detail [data-power]');
  const level = page.locator('.detail [data-setting=brightness]');
  const temperature = page.locator('.detail [data-setting=kelvin]');
  const color = page.locator('.detail [data-setting=rgb]');
  const fit = async () => check(await stage.evaluate(root => {
    if (root.scrollWidth > root.clientWidth + 1) return false;
    for (const el of root.querySelectorAll('a,button,input,select')) {
      const r = el.getBoundingClientRect();
      if (!r.width || getComputedStyle(el).visibility === 'hidden') continue;
      if (r.left < -1 || r.right > innerWidth + 1) return false;
      if (el.matches('a,button') && (r.height < 43.9 || r.width < 43.9)) return false;
    }
    return true;
  }));
  const changed = async (locator, attr, old) => {
    await page.waitForFunction(([node, key, previous]) => node.isConnected && node.getAttribute(key) !== previous,
      [await locator.elementHandle(), attr, old]);
  };
  const update = async (slider, value) => {
    await slider.evaluate((input, target) => {
      input.value = target;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
    }, value);
  };
  step = 'first paint and network isolation';
  await page.goto(url);
  await view('plan');
  await current.waitFor();
  check((await status.innerText()).includes('Simulated') && !failed);
  check(await page.evaluate(() => document.querySelector('meta[http-equiv="Content-Security-Policy"]').content.includes("connect-src 'none'")));
  const mapped = await pins.evaluateAll(nodes => nodes.map(n => n.dataset.pin));
  const count = mapped.length;
  check(count > 1 && count === await page.locator('.pool').count());
  const first = await current.getAttribute('data-pin');
  const pin = page.locator(`[data-pin="${first}"]`);
  const pool = page.locator('.pool').nth(await pin.evaluate(el => [...document.querySelectorAll('.pin')].indexOf(el)));
  const shade = page.locator('.shade');
  const mask = () => shade.evaluate(el => getComputedStyle(el).clipPath);
  const base = await mask();
  check(base !== 'none');
  step = 'room masks and clear';
  await page.locator('.focus-room').tap();
  check(!await shade.isVisible());
  await page.locator('.focus-room').tap();
  check(await shade.isVisible() && await mask() === base);
  const another = page.locator('.pin:not(.selected):visible').first();
  const other = page.locator(`[data-pin="${await another.getAttribute('data-pin')}"]`);
  const previous = await other.getAttribute('aria-pressed');
  await other.tap();
  check(await mask() !== base);
  await changed(other, 'aria-pressed', previous);
  step = 'pin power and confirmation';
  const before = await pin.getAttribute('aria-pressed');
  await pin.tap();
  check(await pin.getAttribute('aria-busy') === 'true' && await pin.getAttribute('aria-pressed') === before);
  await changed(pin, 'aria-pressed', before);
  check(await mask() === base && (await pool.isVisible()) === (before !== 'true'));
  if (before === 'true') {
    await pin.tap();
    await changed(pin, 'aria-pressed', 'false');
  }
  const open = async () => {
    await page.locator(`[data-device="${first}"]`).tap();
    await view('device');
  };
  const back = async () => {
    await page.locator('[data-back]').tap();
    await view('plan');
  };
  await open();
  const symbol = page.locator('.detail .symbol');
  const expectStyle = async (node, key, value) => page.waitForFunction(([el, k, expected]) =>
    el.style.getPropertyValue(k).trim().toLowerCase() === expected, [await node.elementHandle(), key, value]);
  step = 'brightness with committed feedback';
  for (const value of [8, 50, 100]) {
    await update(level, value);
    await expectStyle(symbol, '--power', String(value / 100));
  }
  step = 'native slider drag commits on release';
  const box = await level.boundingBox();
  const start = box.x + box.width * .9;
  const y = box.y + box.height / 2;
  await page.mouse.move(start, y);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * .26, y, { steps: 5 });
  check(await power.getAttribute('aria-busy') === 'false');
  await page.mouse.up();
  await expectStyle(symbol, '--power', String(Number(await level.inputValue()) / 100));
  step = 'warm and cool whites';
  await temperature.press('Home');
  await expectStyle(symbol, '--light', '#ff9e49');
  await temperature.press('End');
  await expectStyle(symbol, '--light', '#d0e7ff');
  step = 'color across detail, list, marker and light spill';
  const swatch = page.locator('[data-swatch]').last();
  await swatch.tap();
  await expectStyle(symbol, '--light', await swatch.getAttribute('data-swatch'));
  check(await swatch.getAttribute('aria-pressed') === 'true');
  await update(color, '#307ce5');
  await expectStyle(symbol, '--light', '#307ce5');
  await back();
  await expectStyle(pin, '--light', '#307ce5');
  await expectStyle(pool, '--light', '#307ce5');
  await expectStyle(page.locator(`[data-device="${first}"]`), '--light', '#307ce5');
  check(await pool.evaluate(el => getComputedStyle(el.firstElementChild).clipPath !== 'none' &&
    getComputedStyle(el.firstElementChild).backgroundImage.includes('radial-gradient') && !el.getAnimations({ subtree: true }).length));
  step = 'stale light and recovery';
  await scenario('offline');
  check(!await pool.isVisible() && await pin.getAttribute('aria-disabled') === 'true');
  await scenario('recover');
  check(await pool.isVisible());
  await open();
  step = 'external change and rejected command';
  const on = await power.getAttribute('aria-pressed');
  await scenario('external');
  await changed(power, 'aria-pressed', on);
  await scenario('deny');
  await power.tap();
  await page.waitForFunction(() => /denied/i.test(document.querySelector('#connection').textContent));
  check(await power.getAttribute('aria-pressed') !== on);
  await scenario('timeout');
  await power.tap();
  await page.waitForFunction(() => /timed out/i.test(document.querySelector('#connection').textContent));
  check(await power.getAttribute('aria-pressed') !== on);
  await scenario('recover');
  await scenario('unavailable');
  await back();
  check(await pin.getAttribute('data-state') === 'unavailable' && !await pool.isVisible());
  await scenario('recover');
  step = 'room power and independent pins';
  const room = page.locator('[data-room-power]');
  const others = () => page.locator('.pin:not(.selected)').evaluateAll(nodes => nodes.map(n => n.dataset.state).join(','));
  const othersBefore = await others();
  for (let i = 0; i < 2; i++) {
    const anyOn = await page.locator('.light-row [data-power][aria-pressed=true]').count();
    await room.tap();
    await page.waitForFunction(on => [...document.querySelectorAll('.pin.selected')].every(el =>
      el.getAttribute('aria-busy') === 'false' && el.dataset.state === (on ? 'off' : 'on')), anyOn > 0);
  }
  check(othersBefore === await others());
  const sizes = [[1920, 1080], [1440, 900], [1280, 720], [768, 1024], [390, 844], [320, 660]];
  for (let theme = 0; theme < 2; theme++) {
    await page.locator('[data-theme-toggle]').tap();
    for (const [width, height] of sizes) {
      await page.setViewportSize({ width, height });
      step = `plan fit ${width}`;
      await selected.waitFor();
      await fit();
      check(await shade.isVisible());
      step = `device fit ${width}`;
      await open();
      await fit();
      await back();
      step = `list fit ${width}`;
      await page.locator('a[href="#devices"]').first().tap();
      await view('devices');
      await fit();
      check(await page.locator('[data-power]').count() > count);
      await page.keyboard.press('Escape');
      await view('plan');
    }
  }
  step = 'list-only control and back';
  await page.locator('a[href="#devices"]').first().tap();
  await view('devices');
  const missing = await page.locator('.list [data-power]').evaluateAll((nodes, keys) =>
    nodes.find(n => !keys.includes(n.dataset.power)).dataset.power, mapped);
  const extra = page.locator(`[data-power="${missing}"]`);
  const old = await extra.getAttribute('aria-pressed');
  await extra.press('Space');
  await changed(extra, 'aria-pressed', old);
  await page.locator('.clock').tap();
  await view('overview');
  await fit();
  check(!failed);
  console.log(`PASS: interactive lights, ${count} mapped, list-only, room focus, power, dimming, whites, RGB, stale, external, denied, recovery, 12 layouts, offline only`);
} catch {
  console.error(`Interactive review failed: ${step}`);
  process.exitCode = 1;
} finally {
  await browser?.close();
}
