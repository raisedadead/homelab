import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { serve } from '../scripts/serve.mjs';

const executablePath = process.env.CHROMIUM_EXECUTABLE;
const browser = await chromium.launch(executablePath ? { executablePath } : { channel: 'chrome' });
const { server, url } = await serve();
try {
  const page = await browser.newPage({ hasTouch: true, reducedMotion: 'reduce' });
  const errors = [];
  page.setDefaultTimeout(3000);
  page.on('pageerror', e => errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  await page.route('**/*', route => {
    if (new URL(route.request().url()).origin === url && route.request().method() === 'GET') return route.continue();
    errors.push('Unexpected request');
    return route.abort();
  });
  const click = selector => page.locator(selector).tap();
  const scenario = async key => {
    await click('[data-open="demo"]');
    await click(`[data-sim="${key}"]`);
    await page.waitForFunction(() => !document.querySelector('dialog').childElementCount);
  };
  await page.clock.install();
  await page.goto(url + '/display');
  assert.equal(await page.locator('.proto-picker').count(), 0);
  const overview = page.locator('.daylight');
  const room = page.locator('#at-title');
  const dialog = page.locator('dialog');
  for (const [width, height] of [[1920,1080], [1920,1007], [1440,900], [1280,720], [820,1024], [390,844], [320,660]]) {
    await page.setViewportSize({ width, height });
    for (const view of ['daylight', 'atlas']) {
      await page.locator(`.${view}`).waitFor();
      const problems = await page.evaluate(() => {
        const issues = [];
        if (document.querySelector('main').scrollWidth > innerWidth || (innerWidth >= 1280 && document.documentElement.scrollHeight > innerHeight + 1)) issues.push('overflow');
        for (const control of document.querySelectorAll('main button,main input')) {
          if (!control.getClientRects().length) continue;
          control.scrollIntoView({ block: 'center', behavior: 'instant' });
          const { x, y, width, height } = control.getBoundingClientRect();
          if (width < 43.9 || height < 43.9 || !control.contains(document.elementFromPoint(x + width / 2, y + height / 2))) issues.push(control.outerHTML.slice(0, 90));
        }
        scrollTo(0, 0);
        return issues;
      });
      assert.deepEqual(problems, [], `${view} ${width}×${height}: ${JSON.stringify(problems)}`);
      if (width === 390) await page.screenshot({ path: `output/preview/display-${view}-390.png` });
      await click(view === 'daylight' ? '[data-enter="kitchen"]' : '[data-rest]');
      if (view === 'daylight') assert.equal(await room.textContent(), 'Kitchen');
    }
  }
  await page.setViewportSize({ width: 1920, height: 1007 });
  await page.locator('[data-enter="living"]').press('Enter');
  assert.ok(await room.evaluate(node => document.activeElement === node));
  await click('[data-toggle="pendant"]');
  await page.clock.fastForward(80_000);
  await click('[data-room="office"]');
  await page.clock.fastForward(20_000);
  assert.equal(await room.textContent(), 'Office');
  await page.clock.fastForward(90_000);
  await overview.waitFor();
  await click('[data-enter="living"]');
  assert.equal(await page.locator('[data-toggle="pendant"]').getAttribute('aria-label'), 'Turn on Pendant');
  await page.keyboard.press('Escape');
  await scenario('failure');
  await click('[data-open="shopping"]');
  const field = dialog.locator('input');
  await field.fill('Apricots');
  await field.press('Enter');
  assert.match(await dialog.innerText(), /Not saved/);
  assert.equal(await field.inputValue(), 'Apricots');
  await page.clock.fastForward(91_000);
  await overview.waitFor();
  await page.waitForFunction(() => !document.querySelector('dialog').childElementCount);
  assert.doesNotMatch(await page.locator('body').innerText(), /Apricots|Sourdough|Pottery/);
  await click('[data-open="shopping"]');
  assert.equal(await field.inputValue(), 'Apricots');
  await field.press('Enter');
  assert.match(await dialog.innerText(), /Apricots/);
  await page.keyboard.press('Escape');
  await scenario('offline');
  await click('[data-enter="living"]');
  assert.match(await page.locator('#feedback').innerText(), /Offline/);
  assert.equal(await page.locator('#stage :is([data-scene],[data-preset],[data-toggle],[data-dim]):enabled').count(), 0);
  await click('[data-rest]');
  await scenario('loading');
  await page.locator('progress').waitFor();
  await page.clock.fastForward(1600);
  await overview.waitFor();
  await click('[data-enter=""]');
  assert.ok(await page.locator('[data-toggle="pendant"]').isEnabled());
  await click('[data-open="camera"]');
  await dialog.locator('.still').waitFor();
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pagehide')));
  await overview.waitFor();
  assert.equal(await page.locator('dialog .still').count(), 0);
  assert.deepEqual(errors, []);
  console.log('Display: 14 layouts, focus, room state, idle privacy, draft recovery, offline lockout and reconnect passed');
} finally {
  server.close();
  await browser.close();
}
