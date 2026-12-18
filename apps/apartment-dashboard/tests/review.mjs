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
  const status = page.locator('.scenario-message');
  const scenario = kind => page.locator('.scenarios select').selectOption(kind);
  const pins = page.locator('[data-pin]');
  const current = page.locator('.pin.selected:visible').first();
  const selected = page.locator('[data-active-room]');
  const home = page.getByRole('link', { name: 'Home', exact: true });
  const directory = page.locator('.directory');
  const card = page.locator('.detail[open]');
  const power = page.locator('.detail [data-power]');
  const level = page.locator('.detail [data-setting=brightness]');
  const brightness = card.locator('.light-brightness .light-value');
  // Capture the pending reading in the page, even if confirmation beats the next round trip.
  const observePending = target => target.evaluateHandle(node => {
    const sample = {};
    const observer = new MutationObserver(() => {
      if (node.getAttribute('aria-busy') !== 'true') return;
      sample.pressed = node.getAttribute('aria-pressed');
      observer.disconnect();
    });
    observer.observe(node, { attributeFilter: ['aria-busy'] });
    return sample;
  });
  const checkPending = async (sample, expected) => {
    const { pressed } = await sample.jsonValue();
    await sample.dispose();
    check(pressed === expected);
  };
  const expectLevel = async (value, pending) => {
    await card.locator('[data-power][aria-busy=false]').waitFor();
    await checkPending(pending, 'true');
    check(await brightness.isVisible() && await brightness.innerText() === `${value}%`);
  };
  const temperature = page.locator('.detail [data-setting=kelvin]');
  const color = page.locator('.detail [data-setting=rgb]');
  const fit = async () => check(await stage.evaluate(root => {
    if (root.scrollWidth > root.clientWidth + 1) return false;

    for (const el of document.querySelectorAll('a,button,input,select,summary')) {
      const r = el.getBoundingClientRect();
      if (!r.width || getComputedStyle(el).visibility === 'hidden') continue;
      if (r.left < -1 || r.right > innerWidth + 1) return false;

      if (r.height < 47.9 || r.width < 47.9) return false;

      if (el.matches('.frame-preview button, [data-room-power]') &&
          (el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1)) return false;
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
  await directory.waitFor();
  await pins.first().waitFor();
  check(await home.isVisible() && !await page.locator('.shade').isVisible());
  const states = () => pins.evaluateAll(nodes => nodes.map(node => node.dataset.state).join());
  const roomIcons = () => page.locator('[data-room]').evaluateAll(nodes => nodes.map(n => n.querySelector('svg').innerHTML));
  const icons = await roomIcons();
  check(new Set(icons).size === icons.length);
  const initial = await states();
  const firstRoom = page.locator('[data-room]').first();
  await firstRoom.tap();
  await selected.waitFor();
  check(initial === await states());
  check(!await page.getByRole('link', { name: 'Back', exact: true }).count());
  await page.goBack();
  await directory.waitFor();
  check(await firstRoom.evaluate(el => el === document.activeElement));
  await firstRoom.tap();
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
  const back = async () => {
    await card.getByRole('button', { name: 'Close', exact: true }).tap();
    await view('plan');
  };
  step = 'tap opens only the pin’s card';
  await home.tap();
  check(!await shade.isVisible() && initial === await states());
  const directoryUrl = page.url();
  const marker = page.locator('.pin:visible').first();
  const id = await marker.getAttribute('data-pin');
  await marker.tap();
  await view('device');
  check(await power.getAttribute('data-power') === id && await power.getAttribute('aria-busy') === 'false');
  await back();
  check(page.url() === directoryUrl && await directory.isVisible() && initial === await states());
  await firstRoom.tap();
  check(await shade.isVisible() && await mask() === base);
  const roomUrl = page.url();
  const roomId = await selected.getAttribute('data-active-room');
  const sameRoom = async () => check(page.url() === roomUrl && !await card.isVisible() &&
    await selected.getAttribute('data-active-room') === roomId && await mask() === base);
  const pressPin = async target => {
    const { x, y, width, height } = await target.boundingBox();
    await page.mouse.move(x + width / 2, y + height / 2);
    await page.mouse.down();
  };
  const hold = async target => {
    const before = await target.getAttribute('aria-pressed');
    const pending = await observePending(target);
    await pressPin(target);
    await page.waitForTimeout(550); // Cross the 500 ms hold threshold without releasing.
    await sameRoom();
    check(await target.getAttribute('aria-busy') === 'false' && await target.getAttribute('aria-pressed') === before);
    await page.mouse.up();
    await changed(target, 'aria-pressed', before);
    await checkPending(pending, before);
    await sameRoom();
  };
  step = 'drag cancels pin action';
  await pressPin(pin);
  await page.mouse.move(4, 4);
  await page.mouse.up();
  await sameRoom();
  check(await pin.getAttribute('aria-busy') === 'false' && initial === await states());
  step = 'hold toggles on release without changing rooms';
  const other = page.locator('.pin:not(.selected):visible').first();
  await hold(other);
  const before = await pin.getAttribute('aria-pressed');
  await hold(pin);
  check((await pool.isVisible()) === (before !== 'true'));
  if (before === 'true') await hold(pin);
  const row = page.locator(`[data-device="${first}"]`);
  const open = async () => {
    await row.tap();
    await view('device');
    check(await card.isVisible() && await selected.isVisible());
    check(await card.evaluate(el => el.matches(':modal') && el.contains(document.activeElement)));
  };
  await open();
  const expectStyle = async (node, key, value) => page.waitForFunction(([el, k, expected]) =>
    el.style.getPropertyValue(k).trim().toLowerCase() === expected, [await node.elementHandle(), key, value]);
  step = 'brightness with committed feedback';
  for (const value of [8, 50, 100]) {
    const pending = await observePending(power);
    await update(level, value);
    await expectLevel(value, pending);
  }
  step = 'native slider drag commits on release';
  const box = await level.boundingBox();
  const start = box.x + box.width * .9;
  const y = box.y + box.height / 2;
  await page.mouse.move(start, y);
  const dragPending = await observePending(power);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * .26, y, { steps: 5 });
  check(await power.getAttribute('aria-busy') === 'false');
  const dragged = await level.inputValue();
  await page.mouse.up();
  await expectLevel(dragged, dragPending);
  step = 'warm and cool whites';
  await temperature.press('Home');
  await expectStyle(level, '--light', '#ff9e49');
  await temperature.press('End');
  await expectStyle(level, '--light', '#d0e7ff');
  check(!/\d{4} K/.test(await card.innerText()));
  await card.locator('summary').tap();
  check(/\d{4} K/.test(await card.innerText()));
  await card.locator('summary').tap();
  step = 'color across detail, list, marker and light spill';
  const swatch = page.locator('[data-swatch]').last();
  await swatch.tap();
  await expectStyle(level, '--light', await swatch.getAttribute('data-swatch'));
  check(await swatch.getAttribute('aria-pressed') === 'true' && await swatch.locator('svg').isVisible());
  await update(color, '#307ce5');
  await expectStyle(level, '--light', '#307ce5');
  check(!/#[a-f0-9]{6}/i.test(await card.innerText()));
  await card.locator('summary').tap();
  check(/#307ce5/i.test(await card.innerText()));
  await back();
  await expectStyle(selected.locator('.light-row').filter({ has: row }).locator('[data-setting=brightness]'), '--light', '#307ce5');
  check(!/#[a-f0-9]{6}/i.test(await stage.innerText()));
  await open();
  check(!await card.locator('details').evaluate(el => el.open));
  await page.mouse.click(4, 4);
  await view('plan');
  await expectStyle(pin, '--light', '#307ce5');
  await expectStyle(pool, '--light', '#307ce5');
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
  await page.waitForFunction(() => /denied/i.test(document.querySelector('.scenario-message').textContent));
  check(await power.getAttribute('aria-pressed') !== on);
  await scenario('timeout');
  await power.tap();
  await page.waitForFunction(() => /timed out/i.test(document.querySelector('.scenario-message').textContent));
  check(await power.getAttribute('aria-pressed') !== on);
  await scenario('recover');
  await scenario('unavailable');
  await back();
  check(await pin.getAttribute('data-state') === 'unavailable' && !await pool.isVisible());
  await scenario('recover');
  step = 'room power and independent pins';
  const room = page.locator('[data-room-power]');
  const others = () => page.locator('.pin:not(.selected)').evaluateAll(nodes => nodes.map(n => n.dataset.state).join(','));

  if (!await room.isVisible()) {
    check(await selected.locator('[data-power]').count() === 1);
    const rooms = icons.length;

    for (let n = 1; n < rooms; n++) {
      await home.tap();
      await directory.locator('[data-room]').nth(n).tap();

      if (await room.isVisible()) break;
    }
  }

  check(await room.isVisible());
  const othersBefore = await others();
  for (let i = 0; i < 2; i++) {
    const anyOn = await page.locator('.light-row [data-power][aria-pressed=true]').count();
    await room.tap();
    await page.waitForFunction(on => [...document.querySelectorAll('.pin.selected')].every(el =>
      el.getAttribute('aria-busy') === 'false' && el.dataset.state === (on ? 'off' : 'on')), anyOn > 0);
  }
  check(othersBefore === await others());
  await home.tap();
  await firstRoom.tap();
  const sizes = [[1920, 1080], [1440, 900], [1280, 720], [768, 1024], [390, 844], [320, 660]];

  for (const theme of ['light', 'dark']) {
    await page.getByRole('combobox', { name: 'Appearance' }).selectOption(theme);
    check(await page.locator('html').getAttribute('data-theme') === (theme === 'light' ? 'day' : 'night'));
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
      await page.getByRole('link', { name: 'All devices' }).tap();
      await view('devices');
      await fit();
      check(await page.locator('[data-power]').count() > count);
      await page.keyboard.press('Escape');
      await view('plan');
    }
  }

  step = 'list-only control and direct screensaver shortcut';
  await page.locator('a[href="#devices"]').first().tap();
  await view('devices');
  const missing = await page.locator('.list [data-power]').evaluateAll((nodes, keys) =>
    nodes.find(n => !keys.includes(n.dataset.power)).dataset.power, mapped);
  const extra = page.locator(`[data-power="${missing}"]`);
  const old = await extra.getAttribute('aria-pressed');
  await extra.press('Space');
  await changed(extra, 'aria-pressed', old);
  await page.locator(`[data-device="${missing}"]`).tap();
  await card.getByRole('link', { name: 'Back to screensaver', exact: true }).tap();
  await view('overview');
  check(!await card.isVisible() && await page.locator('#connection .scenarios').isVisible());
  await page.goBack();
  await card.waitFor();
  await page.keyboard.press('Escape');
  await view('devices');
  check(await extra.getAttribute('aria-pressed') !== old);
  await page.getByRole('link', { name: 'Back to screensaver', exact: true }).tap();
  await view('overview');
  check(JSON.stringify(await roomIcons()) === JSON.stringify(icons));
  check(await page.locator('.rooms .room').evaluateAll(nodes => nodes.every(node => {
    const name = node.querySelector('strong').getBoundingClientRect();
    const icon = node.querySelector('svg').getBoundingClientRect();

    return name.width >= 80 && name.left >= icon.right && name.right <= node.getBoundingClientRect().right + 1;
  })));
  await fit();
  await home.tap();
  await directory.waitFor();
  step = 'frame brightness and recovery rehearsal';
  const frame = page.locator('[data-frame-menu]');
  const preview = page.locator('.frame-preview[open]');
  const setting = preview.locator('[data-frame-brightness]');
  const original = await states();
  await frame.tap();
  await fit();
  await update(setting, 68);
  check(await setting.inputValue() === '68' && await page.locator('.frame-shade').evaluate(el => el.style.opacity === '0.32'));
  await preview.locator('[data-frame-recovery]').tap();
  await fit();
  await preview.getByRole('button', { name: 'Open Frameo' }).tap();
  check((await preview.locator('h2').innerText()).includes('Open Frameo'));
  await preview.locator('.frame-return').tap();
  await preview.locator('.frame-return').tap();
  const dim = preview.locator('[data-frame-dim]');

  for (const [name, percent] of [['Normal', '5'], ['Dim now', '68']]) {
    await dim.tap();
    check(await setting.inputValue() === percent);
    const action = preview.getByRole('button', { name, exact: true });
    check((await action.innerText()).trim() === name && await action.locator('svg').isVisible());
  }
  await preview.locator('[data-frame-sleep]').tap();
  await page.locator('[data-frame-wake]').tap();
  await frame.tap();
  check(await setting.inputValue() === '5');
  await preview.locator('[data-frame-system]').tap();
  check(await setting.inputValue() === '100');
  await page.keyboard.press('Escape');
  await directory.waitFor();
  check(await frame.evaluate(el => el === document.activeElement));
  await frame.tap();
  const close = preview.getByRole('button', { name: 'Close', exact: true });
  check(!await close.innerText() && await close.locator('svg').isVisible());
  await close.tap();
  await preview.waitFor({ state: 'hidden' });
  check(original === await states() && await frame.evaluate(el => el === document.activeElement));
  check(!failed);
  console.log(`PASS: interactive lights, ${count} mapped, list-only, room focus, power, dimming, whites, RGB, stale, external, denied, recovery, 12 layouts, offline only`);
} catch {
  console.error(`Interactive review failed: ${step}`);
  process.exitCode = 1;
} finally {
  await browser?.close();
}
