// Only fictional, verified-shaped identities in a disposable working directory.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdtemp, readFile, realpath, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { chromium } from 'playwright';
import { authorPage, edit } from '../scripts/display-author.mjs';

const executablePath = process.env.CHROMIUM_EXECUTABLE;
assert.ok(executablePath);
const root = await realpath(await mkdtemp(join(tmpdir(), 'display-author-')));
const file = name => join(root, name);
const digest = value => createHash('sha256').update(value).digest('hex');
const json = async name => JSON.parse(await readFile(file(name), 'utf8'));
const inputs = ['source.json', 'plan.svg', 'preferences.json'].map(file);
const build = name => JSON.parse(execFileSync('.venv/bin/python',
  ['-B', '-m', 'scripts.display_package', 'build', ...inputs, file(name)], { encoding: 'utf8' }));
let browser;

try {
  const plan = await readFile('tests/fixtures/display.svg');
  const bindings = ['invented-east', 'invented-west'].map(registry_id =>
    ({ registry_id, id: `d${digest(registry_id).slice(0, 12)}`, verified: true }));
  const [east, west] = bindings.map(item => item.id);
  const preferences = { version: 1, mode: 'live', plan_sha256: digest(plan), rooms: [], devices: [], pins: [] };
  const source = { ...preferences, bindings, rooms: [{ id: 'a', name: 'Hall' }, { id: 'b', name: 'Office' }],
    devices: [{ id: east, room: 'a', name: 'Arc', audio: false }, { id: west, room: 'a', name: 'Desk', audio: false }],
    pins: [{ id: east, x: .2, y: .3 }] };
  await Promise.all([JSON.stringify(source), plan, JSON.stringify(preferences)].map((data, index) =>
    writeFile(inputs[index], data, { mode: 0o600 })));
  const original = build('original');
  browser = await chromium.launch({ executablePath, args: ['--disable-webgl', '--host-resolver-rules=MAP * ~NOTFOUND'] });
  const errors = [];

  async function open() {
    const page = await authorPage(browser);
    page.setDefaultTimeout(5000);
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', () => errors.push('Unexpected network request'));
    page.on('websocket', () => errors.push('Unexpected socket'));
    const result = edit(page, root);
    await Promise.race([page.locator('dialog[open]').waitFor(), result]);
    assert.equal(await page.locator('[data-export],[data-import],[data-power]').count(), 0);
    return { page, result, field: name => page.getByLabel(name, { exact: true }),
      click: name => page.getByRole('button', { name, exact: true }).click() };
  }

  const stale = await open();
  const first = await open();
  await first.field('Room name').fill('Gallery');
  await first.field('Room icon').selectOption('desk');
  await first.field('Fixture name').fill('Floor <lamp>');
  await first.field('Fixture icon').selectOption('floorLamp');
  await first.click('Move room down');
  await first.click('Move fixture down');
  await first.click('Unplace');
  await first.field('Fixture').selectOption(west);
  await first.page.locator('.layout-plan').press('Enter');
  await first.click('Save');
  assert.equal(await first.result, 'saved');
  await stale.field('Room name').fill('Stale');
  await stale.click('Save');
  await stale.page.getByText(/changed elsewhere/).waitFor();
  await stale.click('Close');
  assert.equal(await stale.result, 'conflict');

  const again = await open();
  assert.equal(await again.field('Room').inputValue(), 'b');
  await again.field('Room').selectOption('a');
  assert.equal(await again.field('Room icon').inputValue(), 'desk');
  assert.equal(await again.field('Room name').inputValue(), 'Gallery');
  assert.equal(await again.field('Fixture').inputValue(), west);
  await again.field('Fixture').selectOption(east);
  assert.equal(await again.field('Fixture name').inputValue(), 'Floor <lamp>');
  assert.equal(await again.field('Fixture icon').inputValue(), 'floorLamp');
  assert.ok(await again.page.locator('[data-unplace]').isDisabled());
  await again.click('Reset');
  await again.click('Cancel');
  assert.equal(await again.result, 'cancelled');

  const saved = build('edited');
  assert.notEqual(saved.revision, original.revision);
  assert.equal(build('rebuilt').revision, saved.revision);
  const roster = await json('edited/roster.json');
  assert.deepEqual(roster.rooms, [source.rooms[1], { id: 'a', name: 'Gallery', icon: 'desk' }]);
  assert.deepEqual(roster.devices, [source.devices[1], { ...source.devices[0], name: 'Floor <lamp>', icon: 'floorLamp' }]);
  assert.deepEqual(roster.plan.pins, [{ id: west, x: .5, y: .5 }]);
  assert.deepEqual(await json('source.json'), source);
  assert.deepEqual(await json('edited/bindings.json'), await json('original/bindings.json'));
  assert.deepEqual(await json('original/roster.json').then(data => data.plan.pins), source.pins);
  assert.deepEqual(errors, []);
  console.log('PASS: local live-layout save, conflict, reopen, cancel and reproducible revision');
} finally {
  await browser?.close();
  await rm(root, { recursive: true, force: true });
}
