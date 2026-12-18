import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { serve } from '../scripts/serve.mjs';
import { household, applyLighting } from '../preview/compare/demo.js';

const fixture = household();
const others = structuredClone(fixture.devices.filter(d => d.room !== 'living' || d.audio));
applyLighting(fixture, { preset: 'off' });
assert.deepEqual(fixture.devices.filter(d => d.room !== 'living' || d.audio), others);
assert.ok(fixture.devices.filter(d => d.room === 'living' && !d.audio).every(d => !d.on));
const unavailable = structuredClone(fixture.devices.find(d => d.unavailable));
applyLighting(fixture, { scene: 'morning' });
assert.deepEqual(fixture.devices.find(d => d.unavailable), unavailable);
assert.ok(fixture.devices.filter(d => !d.audio && !d.unavailable).every(d => d.on));
fixture.offline = true;
const frozen = structuredClone(fixture);
applyLighting(fixture, { scene: 'away' });
assert.deepEqual(fixture, frozen);

const executablePath = process.env.CHROMIUM_EXECUTABLE;
const browser = await chromium.launch(executablePath ? { executablePath } : { channel: 'chrome' });
const { server, url } = await serve();
try {
  const page = await browser.newPage({ hasTouch: true, reducedMotion: 'reduce' });
  page.setDefaultTimeout(3000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', msg => { if (msg.type() === 'error') errors.push(msg.text()); });
  await page.route('**/*', route => {
    const request = route.request();
    const target = new URL(request.url());
    const allowed = target.pathname.startsWith('/compare') || ['/shared/ui.js', '/shared/lake.js'].includes(target.pathname);
    if (target.origin === url && allowed && request.method() === 'GET') return route.continue();
    errors.push('Unexpected request');
    return route.abort();
  });
  const tap = selector => page.locator(selector).first().tap();
  const open = key => tap(`#stage [data-open="${key}"]`);
  const close = async () => {
    await tap('dialog [aria-label="Close"]');
    await page.locator('dialog').waitFor({ state: 'hidden' });
  };
  const scenario = async name => {
    await tap('#demo');
    await tap(`[data-sim="${name}"]`);
    await page.locator('dialog').waitFor({ state: 'hidden' });
  };
  const read = () => page.locator('dialog').innerText();
  const room = async () => { await open('rooms'); await tap('dialog [data-inspect="living"]'); };
  const level = () => page.locator('dialog #level').inputValue();
  for (const path of ['/compare/STATUS.md', '/compare/private.svg', '/compare/%2e%2e/inputs/scans/']) {
    assert.equal((await page.request.get(url + path)).status(), 404);
  }
  await page.goto(url + '/compare?v=invalid');
  await page.locator('#stage .atlas').waitFor();
  for (const variant of ['atlas', 'switchboard', 'daylight']) {
    await page.setViewportSize({ width: 1440, height: 900 });
    assert.equal(await page.locator('html').getAttribute('data-scheme'), variant);
    await scenario('reset');
    const metrics = await page.evaluate(() => {
      const start = performance.now();
      for (let i = 0; i < 20; i++) {
        document.querySelector('[data-theme-toggle]').click();
        document.querySelector('#stage').getBoundingClientRect();
      }
      return { msPerLayout: +((performance.now() - start) / 20).toFixed(2), nodes: document.querySelectorAll('#stage *').length };
    });
    console.log(variant, metrics);
    for (const [width, height] of [[1920,1080], [1920,1007], [1440,900], [1280,720], [820,1024], [390,844], [320,660]]) {
      await page.setViewportSize({ width, height });
      for (const mode of ['night', 'day']) {
        assert.equal(await page.locator('html').getAttribute('data-theme'), mode);
        const issues = await page.evaluate(() => {
          const failures = [];
          const stage = document.querySelector('#stage');
          if (stage.scrollWidth > innerWidth + 1) failures.push('horizontal overflow');
          if (innerWidth >= 1280 && document.documentElement.scrollHeight > innerHeight + 1) failures.push('vertical overflow');
          for (const control of stage.querySelectorAll('button, input')) {
            if (!control.getClientRects().length) continue;
            control.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
            const { x, y, width, height } = control.getBoundingClientRect();
            const hit = document.elementFromPoint(x + width / 2, y + height / 2);
            if (width < 43.9 || height < 43.9 || (!control.disabled && !control.contains(hit))) {
              failures.push([control.outerHTML.slice(0, 90), width, height, hit?.tagName]);
            }
          }
          scrollTo(0, 0);
          return failures;
        });
        assert.deepEqual(issues, [], `${variant} ${width}×${height} ${mode}: ${JSON.stringify(issues)}`);
        if (width === 1440 || width === 390) await page.screenshot({ path: `output/preview/${variant}-${width}-${mode}.png` });
        await tap('#stage [data-theme-toggle]');
      }
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    if (variant === 'daylight') {
      await tap('[data-inspect="kitchen"]');
      assert.match(await read(), /Island/);
      await close();
    } else {
      await tap('[data-room="kitchen"]');
      await tap('[data-toggle="island"]');
      await tap('[data-device="island"]');
      assert.match(await read(), /Turn on/);
      await close();
      await tap('[data-room="living"]');
      await page.locator('#stage [data-dim="pendant"]').press('ArrowUp');
      await tap('[data-device="pendant"]');
      assert.equal(await level(), '73');
      await close();
      await scenario('reset');
    }
    if (variant === 'atlas') {
      await open('rooms');
      await tap('dialog [data-open="devices"]');
      for (const device of household().devices) {
        await tap(`dialog [data-device="${device.id}"]`);
        const power = page.locator(`dialog [data-toggle="${device.id}"]`);
        if (device.unavailable) {
          assert.ok(await power.isDisabled());
          assert.match(await read(), /Unavailable/);
        } else if (device.audio) {
          await tap('dialog [data-mute]');
          assert.match(await read(), /Unmute/);
          await tap('dialog [data-mute]');
        } else {
          for (const amount of [1, 50, 100]) {
            await page.locator('#level').fill(String(amount));
            assert.equal(await level(), String(amount));
            assert.equal(await power.getAttribute('aria-pressed'), 'true');
          }
          await power.tap();
          assert.equal(await power.getAttribute('aria-pressed'), 'false');
        }
        await tap('dialog [data-back]');
      }
      await close();
      await scenario('reset');
    }
    await room();
    await tap('dialog [data-device="pendant"]');
    assert.equal(await level(), '72');
    await page.locator('dialog #level').press('ArrowLeft');
    assert.equal(await level(), '71');
    await tap('[data-back]');
    await tap('dialog [data-preset="read"]');
    assert.match(await read(), /85%/);
    await tap('dialog [data-device="music"]');
    assert.match(await read(), /32%/);
    await close();
    await open('scenes');
    await tap('dialog [data-scene="cinema"]');
    assert.match(await read(), /1 unavailable/);
    await tap('dialog [data-open="automation"]');
    assert.match(await read(), /Not imported/);
    await close();
    await scenario('offline');
    await room();
    assert.match(await read(), /12%/);
    assert.ok(await page.locator('dialog [data-preset="off"]').isDisabled());
    await tap('dialog [data-device="pendant"]');
    assert.ok(await page.locator('#level').isDisabled());
    await close();
    await scenario('offline');
    await room();
    await tap('dialog [data-device="pendant"]');
    assert.equal(await level(), '12');
    assert.ok(await page.locator('#level').isEnabled());
    await close();
    await open('weather');
    assert.match(await read(), /Partly cloudy/);
    await close();
    await open('calendar');
    assert.match(await read(), /Pottery/);
    await close();
    await open('camera');
    assert.equal(await page.locator('dialog .still').count(), 1);
    await close();
    await scenario('denied');
    await open('camera');
    assert.match(await read(), /Access denied/);
    assert.equal(await page.locator('dialog .still').count(), 0);
    await close();
    await scenario('empty');
    await page.setViewportSize({ width: 320, height: 660 });
    for (const key of ['shopping', 'reminders']) {
      await open(key);
      assert.match(await read(), /All clear/);
      const item = '<img src=x>' + 'A'.repeat(90);
      await page.locator('input[name="item"]').fill(item);
      await tap('button[aria-label="Add"]');
      assert.ok((await read()).includes(item));
      assert.equal(await page.locator('dialog img').count(), 0);
      assert.ok(await page.locator('dialog').evaluate(d => d.scrollWidth <= d.clientWidth));
      await tap('dialog [data-list]');
      assert.match(await read(), /Done/);
      await tap('dialog [data-list]');
      assert.doesNotMatch(await read(), /Done/);
      await close();
    }
    await scenario('long');
    await room();
    assert.match(await read(), /North window/);
    await page.keyboard.press('Escape');
    await page.keyboard.press('ArrowRight');
    assert.deepEqual(errors, []);
  }
  await page.keyboard.press('2');
  await page.reload();
  await page.locator('#stage .switchboard').waitFor();
  assert.equal(await page.locator('.proto-picker [aria-current]').count(), 1);
  assert.deepEqual(errors, []);
} finally {
  server.close();
  await browser.close();
}
