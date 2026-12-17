import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';
import { NodeIO, PropertyType, getBounds } from '@gltf-transform/core';
import { dedup, inspect, weld } from '@gltf-transform/functions';
import { validateBytes } from 'gltf-validator';

const path = 'output/apartment.glb';
const source = await readFile(path);
const geometry = JSON.parse(await readFile('output/geometry.json'));
const io = new NodeIO();
const doc = await io.readBinary(source);
const names = root => root.listNodes().map(node => node.getName()).sort();
const originalNames = names(doc.getRoot());

// Share identical buffers without joining meshes or changing the marker hierarchy.
await doc.transform(weld({ overwrite: true }), dedup({ propertyTypes: [PropertyType.ACCESSOR] }));

const candidate = await io.writeBinary(doc);
const bytes = candidate.length < source.length ? candidate : source;
const report = await validateBytes(bytes, { uri: 'apartment.glb', writeTimestamp: false });

await writeFile('output/khronos.json', JSON.stringify(report, null, 2));

assert.equal(report.issues.numErrors, 0, 'Invalid GLB; inspect output/khronos.json');

assert.ok(bytes.length <= 10_000_000, 'GLB exceeds 10 MB');

const result = await io.readBinary(bytes);
const root = result.getRoot();

assert.deepEqual(names(root), originalNames, 'Optimization changed node identities');

assert.equal(root.listScenes().length, 1);

const bounds = getBounds(root.listScenes()[0]);

function checkPosition(actual, expected, label) {
  assert.ok(actual.every((n, i) => Math.abs(n - expected[i]) < 0.0001), `${label}: ${actual} vs ${expected}`);
}

checkPosition(bounds.min, geometry.bounds[0], 'minimum GLB extent');

checkPosition(bounds.max, geometry.bounds[1], 'maximum GLB extent');

for (const [name, point] of Object.entries(geometry.anchors)) {
  const matches = root.listNodes().filter(n => n.getName() === name);
  assert.equal(matches.length, 1, `Expected one node for ${name}`);
  checkPosition(matches[0].getWorldTranslation(), point, name);
}

const inspection = inspect(result);
const meshes = inspection.meshes.properties;
const triangles = meshes.reduce((sum, m) => sum + m.glPrimitives * m.instances, 0);

assert.equal(triangles, geometry.triangles);

assert.ok(triangles > 0 && triangles <= 100_000);

const asset = {
  sourceBytes: source.length, bytes: bytes.length, triangles, preferredBudget: triangles <= 50_000,
  bounds, nodes: originalNames.length, meshes: meshes.length, materials: root.listMaterials().length,
  validator: report.validatorVersion, errors: report.issues.numErrors, warnings: report.issues.numWarnings,
};

if (bytes !== source) {
  await writeFile('output/original.glb', source);
  await writeFile(path, bytes);
}

await writeFile('output/asset.json', JSON.stringify(asset, null, 2));

console.log(`GLB: ${triangles} triangles, ${bytes.length} bytes, ${asset.errors} errors, ${asset.warnings} warnings`);
