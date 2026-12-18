// Only inspect the local, self-contained preview. No served content, trace, DOM dump or screenshot.
import { readFile, realpath, stat } from 'node:fs/promises';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright';

let browser;
let step = 'private file permissions';
const check = ok => { if (!ok) throw new Error(); };
try {
  const [, , filename, directory] = process.argv;
  const path = await realpath(filename);
  const executablePath = process.env.CHROMIUM_EXECUTABLE;
  check(executablePath && !path.startsWith(await realpath('../..') + '/'));
  check(((await stat(path)).mode & 0o777) === 0o600);
  const data = JSON.parse(await readFile(join(directory, 'roster.json'), 'utf8'));
  const pins = data.plan.pins.length;
  const lights = data.devices.filter(d => !d.audio).length;
  const url = pathToFileURL(path).href;
  let failed = false;
  step = 'browser launch';
  browser = await chromium.launch({ executablePath, args: ['--disable-webgl', '--host-resolver-rules=MAP * ~NOTFOUND'] });
  const context = await browser.newContext({ offline: true, hasTouch: true, reducedMotion: 'reduce', serviceWorkers: 'block' });
  context.setDefaultTimeout(3500);
  await context.route('**/*', route => {
    if (route.request().url().split('#')[0] === url) return route.continue();
    failed = true;
    return route.abort();
  });
  const page = await context.newPage();
  page.on('pageerror', () => { failed = true; });
  page.on('websocket', () => { failed = true; });
  const view = key => page.locator(`#stage[data-view="${key}"]`).waitFor();
  const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1 &&
    [...document.querySelectorAll('a,button,select')].every(el => {
      const r = el.getBoundingClientRect();

      return !r.width || (r.width >= 47.9 && r.height >= 47.9 && r.left >= -1 && r.right <= innerWidth + 1);
    }));
  const art = page.locator('.drawing img');
  const home = async () => {
    await page.goto(url);
    await view('overview');
    check(await page.title() === 'Display ready' && await fits());
    check(await page.locator('[data-room]').count() === data.rooms.length);
  };
  for (const colorScheme of ['light', 'dark']) {
    for (const [width, height] of [[1920,1080], [1920,1007], [1440,900], [1280,720], [390,844], [320,660]]) {
      step = `${colorScheme} ${width} overview`;
      await page.setViewportSize({ width, height });
      await home();
      await page.getByRole('combobox', { name: 'Appearance' }).selectOption(colorScheme);
      check(await page.locator('html').getAttribute('data-theme') === (colorScheme === 'light' ? 'day' : 'night'));
      step = `${colorScheme} ${width} plan`;
      await page.locator('[data-room]').first().tap();
      await view('plan');
      await art.waitFor();
      check(await art.evaluate(el => el.complete && el.naturalWidth > 0 && el.src.startsWith('data:image/svg+xml;base64,')));
      check(await page.locator('[data-pin]').count() === pins && await fits());
      if (width === 1920 && height === 1080) {
        step = `${colorScheme} desktop pin selection`;
        check(await page.locator('[data-pin]:visible').count() === pins);
        for (let i = 0; i < pins; i++) {
          const pin = page.locator('[data-pin]').nth(i);
          await pin.tap();
          await view('device');
          check(await page.evaluate(() => location.hash.startsWith('#device/')));
          await page.keyboard.press('Escape');
          await view('plan');
        }
      }
      step = `${colorScheme} ${width} device list`;
      await page.locator('a[href="#devices"]').first().tap();
      await view('devices');
      const rows = page.locator('[data-device]');
      check(await rows.count() === data.devices.length && await fits());
      const n = width === 390 ? data.devices.length : 1;
      for (let i = 0; i < n; i++) {
        const row = rows.nth(i);
        await row.focus();
        await page.keyboard.press('Enter');
        await view('device');
        check(await fits());
        await page.getByRole('button', { name: 'Close', exact: true }).tap();
        await view('devices');
        check(await row.evaluate(el => el === document.activeElement));
      }
      check(!failed);
    }
  }
  step = 'list access after artwork loss';
  await page.addInitScript(() => {
    const descriptor = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'src');
    Object.defineProperty(HTMLImageElement.prototype, 'src', {
      ...descriptor, set() { descriptor.set.call(this, 'data:image/svg+xml,not-svg'); },
    });
  });
  await home();
  await page.locator('[data-room]').first().tap();
  await view('plan');
  check(!await art.isVisible());
  await page.locator('a[href="#devices"]').first().tap();
  await view('devices');
  check(await page.locator('[data-device]').count() === data.devices.length && !failed);
  console.log(`PASS: sealed offline review, 12 layouts, ${pins} mapped and ${lights - pins} list-only lights, keyboard, touch, missing art, no network`);
} catch {
  console.error(`Offline review failed: ${step}`);
  process.exitCode = 1;
} finally {
  await browser?.close();
}
