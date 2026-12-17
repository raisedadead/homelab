import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { serve } from '../scripts/serve.mjs';

const executablePath = process.env.CHROMIUM_EXECUTABLE;

const browser = await chromium.launch({
  ...(executablePath ? { executablePath } : { channel: 'chrome' }),
  args: ['--enable-unsafe-swiftshader'],
});

const { server, url } = await serve();

try {
  const page = await browser.newPage({ hasTouch: true });
  const errors = [];
  const light = { id: 'pendant', availability: 'available', on: true, brightness: 80, rgb: [255, 40, 10] };
  const audio = { id: 'music', availability: 'available', playback: 'playing', volume: 0, muted: true };
  const read = selector => page.locator(selector).textContent();
  const nav = name => page.getByRole('button', { name, exact: true }).tap();
  const replace = records => page.evaluate(async states => (await import('/apartment.js')).monitor.replace(states), records);
  const disconnect = () => page.evaluate(async () => (await import('/apartment.js')).monitor.disconnect());
  const pixels = () => page.locator('#model').screenshot({ animations: 'disabled' });

  page.setDefaultTimeout(5000);
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', route => {
    const request = route.request();

    if (new URL(request.url()).origin === url && request.method() === 'GET') return route.continue();
    errors.push('Unexpected request');

    return route.abort();
  });
  await page.goto(`${url}/apartment?monitor`);
  await page.locator('nav button').first().waitFor();
  assert.equal(await page.locator('#toggle, input, #mute, #tune, #presets button, .quick').count(), 0);
  assert.equal(await page.getByRole('button', { name: 'Scenes' }).count(), 0);
  await replace([audio, light]);
  assert.equal(await read('#reading'), '80%');
  assert.equal(await read('#details'), '#ff280a');
  const red = await pixels();

  await replace([{ ...light, kelvin: 3200, rgb: null }, audio]);
  assert.equal(await read('#details'), '3200 K');
  assert.ok(!red.equals(await pixels()), 'external tone change should repaint the apartment');
  await nav('Devices');
  const lamp = '#gallery [data-device="pendant"] .reading';

  assert.equal(await page.locator('.quick').count(), 0);
  await page.locator('#gallery [data-device="music"] button').tap();
  assert.equal(await read('#reading'), 'Playing');
  assert.equal(await read('#details'), 'Muted · Volume 0%');
  await replace([{ ...audio, volume: null, playback: 'paused', muted: false }, { ...light, availability: 'unavailable' }]);
  assert.equal(await read('#reading'), 'Paused');
  assert.equal(await read('#details'), 'Volume unknown');
  assert.equal(await read(lamp), 'Unavailable');
  await disconnect();
  assert.equal(await read('#connection'), 'Offline · last known');
  assert.equal(await read(lamp), 'Unavailable');
  assert.equal(await read('#reading'), 'Paused');
  await replace([light]);
  assert.equal(await read('#connection'), 'Read only');
  assert.equal(await read('#reading'), 'Unknown');
  assert.equal(await read('#details'), '');
  assert.equal(await read(lamp), '80%');
  await replace([light, { ...light, on: false }]);
  assert.equal(await read(lamp), 'Unknown');
  await nav('Rooms');
  assert.equal(await page.locator('.quick').count(), 0);
  const room = '#gallery [data-room="living"] .reading';
  const off = ['pendant', 'floor', 'corner'].map(id => ({ id, availability: 'available', on: false }));

  assert.equal(await read(room), 'Unknown');
  await replace(off);
  assert.equal(await read(room), 'Off');
  await replace([light]);
  assert.equal(await read(room), 'On');
  await disconnect();
  await replace([light]);
  assert.equal(await read('#connection'), 'Read only');
  await nav('Home');
  await page.locator('#markers button').first().tap();
  await replace([{ ...light, brightness: 0 }]);
  assert.equal(await read('#reading'), '0%');
  await replace([{ ...light, brightness: -1, rgb: [256, 0, 0] }]);
  assert.equal(await read('#reading'), 'On');
  assert.equal(await read('#details'), 'Brightness unknown');
  await replace([{ ...light, on: null }]);
  assert.equal(await read('#reading'), 'Unknown');
  await replace(off);
  assert.equal(await read('#reading'), 'Off');
  assert.deepEqual(errors, []);
  console.log('Read-only light, speaker, room, missing data, disconnect and recovery passed');
} finally {
  await browser.close();
  server.close();
}
