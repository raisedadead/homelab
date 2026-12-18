import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { chromium } from 'playwright';

// Use the shipped interactive composition with its fictional roster and no server.
const body = execFileSync('.venv/bin/python', ['-B', '-c',
  'from scripts.display_offline import compose; print(compose(None, interactive=True))']);

const executablePath = process.env.CHROMIUM_EXECUTABLE;

assert.ok(executablePath, 'Set CHROMIUM_EXECUTABLE to the local review browser');

const browser = await chromium.launch({ executablePath, args: ['--disable-webgl', '--host-resolver-rules=MAP * ~NOTFOUND'] });

try {
  const page = await browser.newPage({ offline: true, serviceWorkers: 'block', hasTouch: true,
    reducedMotion: 'reduce', viewport: { width: 320, height: 660 } });

  page.setDefaultTimeout(4000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('websocket', () => errors.push('Unexpected socket'));
  const url = 'https://review.invalid/';
  await page.route('**/*', route => {
    if (route.request().url() === url) return route.fulfill({ contentType: 'text/html', body });
    errors.push('Unexpected request');

    return route.abort();
  });
  await page.clock.install({ time: new Date('2026-06-01T12:00Z') });
  await page.clock.pauseAt(new Date('2026-06-01T12:01Z'));
  await page.goto(url);
  const loft = page.getByRole('link', { name: /Loft/ });
  await loft.tap();
  const room = page.locator('[data-room-power]');
  const rows = page.locator('.light-row');
  const powers = rows.locator('[data-power]');
  const first = powers.first();
  const states = () => powers.evaluateAll(nodes => nodes.map(node => node.getAttribute('aria-pressed')));
  const scenario = kind => page.locator('.scenarios select').selectOption(kind);
  const status = page.locator('.scenario-message');

  const fit = async () => {
    assert.ok(await room.evaluate(node => {
      const rect = node.getBoundingClientRect();
      const notice = document.querySelector('#connection');

      return rect.width >= 48 && rect.height >= 48 && rect.left >= 0 && rect.right <= innerWidth &&
        node.scrollWidth <= node.clientWidth && node.scrollHeight <= node.clientHeight &&
        notice.scrollHeight <= notice.clientHeight && document.querySelector('#stage').scrollWidth <= innerWidth;
    }), 'Room button and feedback must fit');
  };

  await room.focus();
  const rowTop = () => rows.first().evaluate(node => node.getBoundingClientRect().top);
  const top = await rowTop();
  const initial = await states();
  await page.keyboard.down('Enter');
  assert.match(await status.innerText(), /Pending.*off/);
  assert.equal(await room.getAttribute('aria-disabled'), 'true');
  assert.deepEqual(await states(), initial, 'Pending is not a confirmed reading');
  await room.dispatchEvent('click');
  await page.clock.runFor(350);
  await page.keyboard.down('Enter'); // Native auto-repeat must not reverse the action.
  await page.keyboard.up('Enter');
  await page.clock.runFor(350);
  assert.deepEqual(await states(), ['false', 'false']);
  assert.match(await status.innerText(), /2 of 2 confirmed/);
  assert.equal(await rowTop(), top);
  assert.ok(await room.evaluate(node => node === document.activeElement));

  await scenario('timeout');
  await room.tap();
  await page.clock.runFor(350);
  assert.equal(await room.getAttribute('aria-busy'), 'true');
  assert.equal(await first.getAttribute('aria-busy'), 'true');
  assert.equal(await powers.nth(1).getAttribute('aria-busy'), 'false');
  assert.deepEqual(await states(), ['false', 'true'], 'A slow light must not hide confirmed neighbours');
  await page.clock.runFor(1500);
  assert.match(await status.innerText(), /1 of 2 confirmed.*timed out/);
  assert.equal(await room.getAttribute('aria-busy'), 'false');
  await fit();
  await scenario('unavailable');
  assert.ok(await first.isDisabled());
  assert.match(await room.getAttribute('aria-label'), /Turn 1 light off.*Loft/);
  await room.tap();
  await page.clock.runFor(350);
  assert.deepEqual(await states(), [null, 'false']);
  assert.match(await status.innerText(), /1 of 2 confirmed.*1 skipped/);
  await fit();

  await rows.nth(1).locator('[data-device]').tap();
  await scenario('unavailable');
  await page.getByRole('button', { name: 'Close', exact: true }).tap();
  await page.locator('[data-view=plan]').waitFor();
  assert.ok(await room.isVisible() && await room.isDisabled());
  assert.equal(await rows.locator('[data-device][data-state=unavailable]').count(), 2);
  await fit();
  await scenario('recover');
  assert.ok(await room.isEnabled());
  await page.setViewportSize({ width: 1280, height: 720 });
  await scenario('deny');
  await first.tap();
  assert.match(await status.innerText(), /denied/);
  assert.deepEqual(await states(), ['false', 'false']);
  await first.press('Space');
  assert.equal(await first.getAttribute('aria-busy'), 'true');
  await scenario('external');
  await page.clock.runFor(2000);
  assert.match(await status.innerText(), /elsewhere/);
  assert.deepEqual(await states(), ['true', 'false']);
  await fit();

  const slider = rows.first().locator('[data-setting=brightness]');
  const before = await slider.inputValue();
  await slider.evaluate(input => {
    input.value = '21';
    input.dispatchEvent(new Event('input'));
    input.dispatchEvent(new PointerEvent('pointercancel'));
    input.dispatchEvent(new Event('change'));
  });
  assert.equal(await slider.inputValue(), before);
  assert.equal(await first.getAttribute('aria-busy'), 'false', 'A cancelled drag must not issue a change');
  await scenario('timeout');
  await slider.press('Home');
  assert.match(await status.innerText(), /Pending.*1%/);
  await page.clock.runFor(2000);
  assert.equal(await slider.inputValue(), before);
  assert.match(await status.innerText(), /timed out/);

  await room.tap();
  await page.locator('.clock').tap();
  await page.clock.runFor(2000);
  await loft.tap();
  assert.deepEqual(await states(), ['true', 'false'], 'Clock cancelled the room change');
  assert.doesNotMatch(await status.innerText(), /Pending|confirmed/i);
  assert.deepEqual(errors, []);
  console.log('PASS: fictional room power, pending, partial, missing, keyboard, recovery and cancellation offline');
} finally {
  await browser.close();
}
