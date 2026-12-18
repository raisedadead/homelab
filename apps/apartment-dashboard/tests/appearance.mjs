import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE, args: ['--disable-webgl'] });

try {
  const page = await browser.newPage({ viewport: { width: 320, height: 660 }, hasTouch: true, colorScheme: 'dark' });
  page.setDefaultTimeout(4000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const origin = 'https://display.invalid';
  await page.route('**/*', route => {
    const { origin: host, pathname } = new URL(route.request().url());

    if (host !== origin) return route.abort();

    if (pathname === '/') return route.fulfill({ contentType: 'text/html', body: `<!doctype html>
      <html lang="en" data-theme="night"><meta name="viewport" content="width=device-width, initial-scale=1">
      <link rel="stylesheet" href="/display/view.css"><main id="stage"></main>
      <script type="module">
        import { createView } from '/display/view.js';
        import { parseRoster } from '/display/feed.js';
        createView(document.querySelector('#stage'), parseRoster({ version: 1,
          rooms: [{ id: 'one', name: 'Gallery' }],
          devices: [{ id: 'lamp', room: 'one', name: 'Lamp', audio: false }],
        }));
      </script>` });

    if (/^\/(display|shared)\/[\w-]+\.(js|css)$/.test(pathname)) return route.fulfill({ path: pathname.slice(1) });

    return route.abort();
  });

  const session = await page.context().newCDPSession(page);
  const zone = timezoneId => session.send('Emulation.setTimezoneOverride', { timezoneId });
  await zone('Asia/Kolkata');
  const local = time => new Date(`2026-06-01T${time}+05:30`);
  await page.clock.install({ time: local('06:55:00') });
  await page.clock.pauseAt(local('06:59:59'));
  await page.goto(origin);
  const picker = page.getByRole('combobox', { name: 'Appearance' });

  async function check(mode, theme) {
    assert.equal(await picker.inputValue(), mode);
    assert.equal(await page.locator('html').getAttribute('data-theme'), theme);
  }

  async function resume(time) {
    await page.clock.setSystemTime(local(time));
    await page.evaluate(() => window.dispatchEvent(new Event('pageshow')));
  }

  for (const view of ['overview', 'plan']) {
    if (view === 'plan') await page.locator('.primary').tap();
    assert.ok(await picker.evaluate(el => {
      const box = el.getBoundingClientRect();

      return box.width >= 48 && box.height >= 48 && box.x >= 0 && box.right <= innerWidth &&
        document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2) === el;
    }));

    for (const [time, before, after] of [['06:59:59', 'night', 'day'], ['21:59:59', 'day', 'night']]) {
      await resume(time);
      await check('auto', before);
      await page.clock.runFor(1000);
      await check('auto', after);
      assert.equal(await page.locator('#stage').getAttribute('data-view'), view);
    }
  }

  await picker.selectOption({ label: 'Light' });
  await check('light', 'day');
  await page.reload();
  await check('light', 'day');
  await resume('21:59:59');
  await page.clock.runFor(1000);
  await check('light', 'day');
  await picker.selectOption({ label: 'Dark' });
  await resume('06:59:59');
  await page.clock.runFor(1000);
  await check('dark', 'night');
  await page.reload();
  await check('dark', 'night');
  await picker.selectOption({ label: 'Auto' });
  await page.reload();
  await check('auto', 'day');
  await zone('UTC');
  await page.clock.runFor(60000);
  await check('auto', 'night');
  await page.clock.setSystemTime(local('16:00:00'));
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await check('auto', 'day');

  await page.addInitScript(() => Object.defineProperty(window, 'localStorage', {
    get() { throw new DOMException('Storage blocked', 'SecurityError'); },
  }));
  await page.reload();
  await check('auto', 'day');
  await picker.selectOption('dark');
  await check('dark', 'night');
  await picker.selectOption('auto');
  await check('auto', 'day');
  assert.deepEqual(errors, []);
  console.log('PASS: Clock and Home time boundaries, resume, zone change, manual modes, reload and blocked storage at 320px');
} finally {
  await browser.close();
}
