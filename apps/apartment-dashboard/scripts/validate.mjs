import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile, writeFile } from 'node:fs/promises';
import { parse } from 'yaml';

const read = async file => parse(await readFile(file, 'utf8'));
const { card, presets } = await read('output/preview/card.json');
const dashboard = await read('output/dashboard.yaml');
const geometry = await read('output/geometry.json');
const asset = await read('output/asset.json');
const plan = await read('config/floorplan.json');
const bindings = await read('config/bindings.yaml');

assert.ok(plan.synthetic && geometry.synthetic && geometry.valid, 'Only a valid synthetic plan may be previewed');

assert.equal(dashboard.views.length, 1);

const [view] = dashboard.views;
const [floorplan, sidebar] = view.cards;

assert.equal(view.type, 'sidebar');

assert.deepEqual(floorplan, card, 'Preview does not match the YAML card');

assert.equal(card.type, 'custom:home-assistant-3d-floorplan');

assert.equal(card.model, '/local/apartment.glb');

assert.deepEqual(card.three_bundle_urls, ['/local/three.bundle.min.js']);

assert.equal(card.markers.length, plan.anchors.length);

assert.ok(bindings.synthetic);

const [light, grid, temperature] = sidebar.cards;

assert.equal(sidebar.type, 'vertical-stack');

assert.equal(sidebar.view_layout.position, 'sidebar');

assert.equal(light.type, 'tile');

assert.match(light.entity, /^light\.demo_/);

assert.deepEqual(light.features, [{ type: 'light-brightness' }]);

assert.equal(temperature.type, 'tile');

assert.match(temperature.entity, /^sensor\.demo_/);

assert.equal(grid.type, 'grid');

assert.equal(grid.columns, 3);

assert.deepEqual(grid.cards, presets, 'Preview does not match the YAML buttons');

assert.equal(presets.length, 3);

assert.equal(bindings.presets.length, presets.length);

for (const [index, button] of presets.entries()) {
  const { name, icon, brightness_pct, rgb_color } = bindings.presets[index];

  assert.deepEqual(button, {
    type: 'button',
    name,
    icon,
    tap_action: {
      action: 'perform-action',
      perform_action: 'light.turn_on',
      target: { entity_id: light.entity },
      data: { brightness_pct, rgb_color },
    },
  });
}

for (const { entity, anchor_id } of bindings.bindings) {
  const markers = card.markers.filter(m => m.entity === entity);

  assert.ok(entity === light.entity || entity === temperature.entity, `Missing sidebar tile for ${entity}`);
  assert.equal(markers.length, 1, `Missing or ambiguous binding for ${anchor_id}`);

  const { x, y, z } = markers[0];

  assert.deepEqual([x, y, z], geometry.anchors[anchor_id], `Marker ${anchor_id} misses its mesh`);
}

const hashes = {};

for (const file of ['config/floorplan.json', 'config/bindings.yaml', 'config/materials.json', 'uv.lock',
  'package-lock.json', 'output/apartment.glb', 'output/dashboard.yaml', 'output/preview/measurements.svg',
  'output/preview/Home-Assistant-3D-Floorplan.js', 'output/preview/three.bundle.min.js']) {
  hashes[file] = createHash('sha256').update(await readFile(file)).digest('hex');
}

const validation = {
  synthetic: true, surveyed: false, deployed: false, hashes, geometry, asset,
  bindings: card.markers.map(({ entity, x, y, z }) => ({ entity, x, y, z })),
  node: process.version, browser: null, framePerformance: null,
};

await writeFile('output/validation.json', JSON.stringify(validation, null, 2) + '\n');
