// Self-contained, fictional review only. No server, household inputs or persistent browser profile.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright';

const executablePath = process.env.CHROMIUM_EXECUTABLE;

assert.ok(executablePath);

const work = await mkdtemp(join(tmpdir(), 'display-editor-'));
let browser;

try {
  const path = join(work, 'index.html');
  const url = pathToFileURL(path).href;
  execFileSync('.venv/bin/python', ['-B', '-m', 'scripts.display_offline', '--fictional', '--interactive', path]);
  browser = await chromium.launch({ executablePath, args: ['--disable-webgl', '--host-resolver-rules=MAP * ~NOTFOUND'] });

  const page = await browser.newPage({ offline: true, serviceWorkers: 'block', hasTouch: true,
    viewport: { width: 320, height: 660 } });

  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('websocket', () => errors.push('Unexpected socket'));
  await page.route('**/*', route => {
    if (route.request().url().split('#')[0] === url) return route.continue();
    errors.push('Unexpected request');

    return route.abort();
  });
  await page.clock.install();
  page.setDefaultTimeout(4000);
  await page.goto(url);
  const edit = page.getByRole('button', { name: 'Edit layout', exact: true });
  const dialog = page.locator('.layout-editor[open]');
  const action = name => dialog.getByRole('button', { name, exact: true });
  const name = field => dialog.getByLabel(`${field} name`, { exact: true });
  const choose = field => dialog.getByRole('combobox', { name: field, exact: true });
  const home = page.getByRole('link', { name: 'Home', exact: true });
  const rooms = page.locator('.directory [data-room] strong');
  const plan = dialog.locator('.layout-plan');
  const notice = dialog.locator('[role=status]');
  const pin = id => page.locator(`[data-pin="${id}"]`);
  const spot = id => pin(id).evaluate(node => [node.parentElement.style.left, node.parentElement.style.top]);

  const open = async () => {
    await edit.tap();
    await dialog.waitFor();
    assert.ok(await dialog.evaluate(node => node.matches(':modal') && node.contains(document.activeElement)));
  };

  const fit = async () => assert.ok(await dialog.evaluate(node => node.scrollWidth <= node.clientWidth + 1 &&
    [...node.querySelectorAll('button,select,input')].every(el => {
      const box = el.getBoundingClientRect();

      return !box.width || box.left >= 0 && box.right <= innerWidth && box.width >= 48 && box.height >= 48;
    })));

  const load = async (data, success) => {
    const [chooser] = await Promise.all([page.waitForEvent('filechooser'), action('Import').click()]);
    await chooser.setFiles({ name: 'layout.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(data)) });
    await notice.filter({ hasText: success ? 'Imported into draft' : 'Draft unchanged' }).waitFor();
  };

  const original = await rooms.allTextContents();
  await open();
  await fit();
  const light = await choose('Fixture').inputValue();
  await name('Room').fill('Cancelled');
  await action('Unplace').tap();
  await page.keyboard.press('Escape');
  await dialog.waitFor({ state: 'hidden' });
  assert.deepEqual(await rooms.allTextContents(), original);
  await pin(light).waitFor();

  // Renaming without reordering must not promote a later room or fixture.
  await open();
  await choose('Fixture').selectOption({ index: 1 });
  const second = await choose('Fixture').inputValue();
  await name('Fixture').fill('West lamp');
  await plan.press('Enter');
  await plan.press('ArrowLeft');
  await choose('Room').selectOption({ index: 1 });
  await name('Room').fill('Workroom');
  await action('Save').tap();
  await page.reload();
  await home.tap();
  assert.deepEqual(await rooms.allTextContents(), [original[0], 'Workroom', original[2]]);
  assert.deepEqual(await spot(second), ['49%', '50%']);
  await open();
  assert.equal(await choose('Fixture').inputValue(), light);
  await choose('Fixture').selectOption({ index: 1 });
  assert.equal(await choose('Fixture').inputValue(), second);
  assert.equal(await name('Fixture').inputValue(), 'West lamp');
  await action('Reset').tap();
  await action('Save').tap();

  await edit.press('Enter');
  await name('Room').fill('Gallery');
  await name('Fixture').fill('North lamp');
  await action('Move room down').press('Space');
  await action('Move fixture down').press('Enter');
  await action('Unplace').press('Space');
  await plan.press('Enter');
  await plan.press('ArrowRight');
  await plan.press('Shift+ArrowUp');
  await choose('Fixture').selectOption({ index: 0 });
  const unplaced = await choose('Fixture').inputValue();
  await action('Unplace').tap();
  await choose('Room').selectOption({ index: 2 });
  await choose('Fixture').selectOption({ index: 1 });
  const added = await choose('Fixture').inputValue();
  assert.ok(await action('Unplace').isDisabled());
  const box = await plan.boundingBox();
  await plan.tap({ position: { x: box.width * .9, y: box.height * .8 } });
  await action('Preview').tap();
  await fit();
  assert.match(await dialog.locator('.layout-summary').innerText(), /Gallery[\s\S]*North lamp/);
  const [download] = await Promise.all([page.waitForEvent('download'), action('Export').tap()]);
  const prefs = JSON.parse(await readFile(await download.path(), 'utf8'));
  const art = createHash('sha256').update(await readFile('tests/fixtures/display.svg')).digest('hex');
  assert.equal(prefs.plan_sha256, art);
  assert.equal(prefs.mode, 'preview');
  assert.deepEqual(prefs.pins.find(p => p.id === unplaced), { id: unplaced });
  assert.deepEqual(prefs.devices.find(d => d.id === light), { id: light, name: 'North lamp', icon: 'floorLamp' });
  assert.ok(!('bindings' in prefs) && !prefs.devices.some(d => 'room' in d || 'audio' in d || 'on' in d));
  const tap = prefs.pins.find(p => p.id === added);
  assert.ok(Math.abs(tap.x - .9) < .01 && Math.abs(tap.y - .8) < .01);
  await action('Save').tap();
  assert.deepEqual(await spot(light), ['51%', '45%']);
  assert.equal(await pin(unplaced).count(), 0);
  assert.equal(await pin(added).count(), 1);
  assert.deepEqual(await rooms.allTextContents(), [original[1], 'Gallery', original[2]]);
  await rooms.nth(1).tap();
  const rows = page.locator('[data-active-room] [data-device]');
  assert.equal(await rows.first().getAttribute('data-device'), unplaced);
  await rows.nth(1).tap();
  assert.equal(await page.locator('.detail h2').innerText(), 'North lamp');
  const power = page.locator('.detail [data-power]');
  const before = await power.getAttribute('aria-pressed');
  await power.tap();
  await page.locator(`.detail [data-power][aria-pressed="${before === 'false'}"]`).waitFor();
  await page.keyboard.press('Escape');
  await page.locator('.detail[open]').waitFor({ state: 'hidden' });
  await page.reload();
  await home.tap();
  assert.equal(await rooms.nth(1).innerText(), 'Gallery');
  assert.deepEqual(await spot(light), ['51%', '45%']);
  assert.equal(await pin(unplaced).count(), 0);
  assert.equal(await pin(added).count(), 1);

  await page.setViewportSize({ width: 1280, height: 720 });
  await open();
  await fit();
  await action('Reset').click();
  await action('Cancel').click();
  assert.equal(await rooms.nth(1).innerText(), 'Gallery');
  await open();
  await action('Reset').click();
  await action('Save').click();
  assert.deepEqual(await rooms.allTextContents(), original);
  await open();
  await name('Room').fill('Keep this draft');

  for (const invalid of [
    { plan_sha256: '0'.repeat(64) }, { mode: 'live' }, { version: 2 }, { devices: [{ id: 'retired' }] },
    { devices: [{ id: light, room: prefs.rooms[0].id }] }, { rooms: [prefs.rooms[0], prefs.rooms[0]] },
    { devices: [{ id: light, icon: 'speaker' }] }, { rooms: [{ id: prefs.rooms[0].id, name: '\u202e' }] },
    { pins: [{ id: light, x: true, y: 1 }] }, { pins: [{ id: light, x: 1.1, y: .5 }] },
    { pins: [{ id: light, x: .1, y: .5 }, { id: unplaced, x: .1, y: .5 }] },
  ]) {
    await load({ ...prefs, ...invalid }, false);
    assert.equal(await name('Room').inputValue(), 'Keep this draft');
  }

  await load({ ...prefs, pins: prefs.pins.map(({ id }) => ({ id })) }, true);
  await action('Save').click();
  assert.equal(await page.locator('[data-pin]').count(), 0);
  await open();
  await plan.press('Enter');
  assert.ok(await action('Unplace').isEnabled());
  await load(prefs, true);
  await action('Save').click();
  assert.deepEqual(await spot(light), ['51%', '45%']);
  assert.equal(await page.locator('.frame-preview').count(), 1);

  await open();
  await name('Room').fill('Stale draft');
  await page.evaluate(() => localStorage.removeItem(Object.keys(localStorage).find(k => k.startsWith('display:layout:'))));
  await action('Save').click();
  await notice.filter({ hasText: 'changed elsewhere' }).waitFor();
  await page.clock.fastForward(91000);
  await dialog.waitFor({ state: 'hidden' });
  assert.equal(await page.locator('#stage').getAttribute('data-view'), 'overview');
  await page.addInitScript(() => Object.defineProperty(window, 'localStorage', {
    get() { throw new DOMException('Storage blocked', 'SecurityError'); },
  }));
  await page.reload();
  await home.click();
  await open();
  await name('Room').fill('Temporary');
  await action('Save').click();
  await action('Apply until reload').click();
  assert.equal(await rooms.first().innerText(), 'Temporary');
  await page.reload();
  await home.click();
  assert.deepEqual(await rooms.allTextContents(), original);
  assert.deepEqual(errors, []);
  console.log('PASS: offline layout editing, map, aliases, order, keyboard, reload, stale and blocked saves, import safety and idle privacy');
} finally {
  await browser?.close();
  await rm(work, { recursive: true, force: true });
}
