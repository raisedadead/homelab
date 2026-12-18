import assert from 'node:assert/strict';
import test from 'node:test';
import { parseRoster } from '../display/feed.js';
import { lightAuthority, simulation } from '../display/simulation.js';

const origin = 'https://review.invalid';
const full = { brightness: true, white: true, color: true, min: 2400, max: 5800 };
const binary = { brightness: false, white: false, color: false };
const profiles = { a: full, b: binary, speaker: full };
const readings = ['a', 'b', 'c', 'd', 'speaker'].map(id => id === 'speaker'
  ? { id, availability: 'available', playback: 'playing', volume: 32 }
  : { id, availability: 'available', on: false, brightness: 48, kelvin: 3000 });

function fixture(t) {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: 1_800_000_000_000 });
  return parseRoster({
    version: 1,
    rooms: [{ id: 'one', name: 'Loft' }, { id: 'two', name: 'Studio' }],
    devices: readings.map(({ id }) => ({ id, room: id === 'd' ? 'two' : 'one', name: id, audio: id === 'speaker' })),
  }).devices;
}

function lab(t) {
  const dispatched = [];
  const policy = lightAuthority(fixture(t), profiles, origin, (id, change) => { dispatched.push({ id, change }); });
  for (const record of readings) policy.observe(record, 1);
  const token = policy.grant(['a', 'b', 'c', 'speaker'], Date.now() + 60_000);
  let sequence = 0;
  function request(options) {
    return { id: 'a', requestId: `r${++sequence}`, revision: 1, expires: Date.now() + 3000, change: { on: true }, ...options };
  }
  const send = options => policy.submit(origin, token, request(options));
  return { policy, token, request, send, dispatched };
}

test('exact origin, independent grants, known light and explicit bounded desired state are required', async t => {
  const { policy, token, request, send, dispatched } = lab(t);
  assert.match(await policy.submit(origin + '.other', token, request()), /denied/);
  assert.match(await policy.submit(origin, Symbol(), request()), /denied/);
  const restricted = policy.grant(['b'], Date.now() + 1000);
  assert.match(await policy.submit(origin, restricted, request()), /denied/);
  for (const id of ['speaker', 'c', 'absent', 'light.arc']) assert.match(await send({ id }), /denied/);
  assert.match(await send({ service: 'toggle' }), /Invalid/);
  for (const change of [{ brightness: 1 }, { kelvin: 3100 }, { rgb: [0, 0, 0] }]) {
    assert.match(await send({ id: 'b', change }), /setting/);
  }
  for (const change of [{}, { on: 1 }, { toggle: true }, { on: true, brightness: 50 }, { brightness: 0 },
    { brightness: 101 }, { brightness: 2.5 }, { kelvin: 2399 }, { kelvin: 5801 }, { kelvin: 3000.5 },
    { rgb: [0, 0] }, { rgb: [0, 256, 1] }, { rgb: [1, , 3] }, { rgb: [1, 0.5, 3] }, { rgb: '#ff0000' }]) {
    t.mock.timers.tick(100);
    assert.match(await send({ change }), /setting/);
  }
  assert.deepEqual(dispatched, []);
});

test('two clients share exclusive pending, confirmed revisions and external truth, not grants', async t => {
  const { policy, token, request, dispatched } = lab(t);
  const other = policy.grant(['a'], Date.now() + 60_000);
  const first = request({ change: { brightness: 72 } });
  const result = policy.submit(origin, token, first);
  assert.equal(policy.pending('a'), true);
  assert.match(await policy.submit(origin, token, first), /Duplicate/);
  assert.match(await policy.submit(origin, other, request()), /pending/);
  const confirmed = { ...readings[0], on: true, brightness: 72 };
  policy.observe(confirmed, 1);
  policy.observe({ ...readings[1], on: true }, 2);
  assert.equal(policy.pending('a'), true);
  policy.observe(confirmed, 2);
  assert.equal(await result, '');
  assert.match(await policy.submit(origin, token, { ...first, revision: 2 }), /Duplicate/);
  assert.match(await policy.submit(origin, other, request()), /Stale/);
  const second = policy.submit(origin, other, { ...first, revision: 2, change: { on: false } });
  policy.revoke(token);
  policy.observe(readings[0], 1);
  assert.equal(policy.pending('a'), true);
  policy.observe({ ...confirmed, brightness: 50 }, 3);
  assert.match(await second, /elsewhere/);
  assert.match(await policy.submit(origin, token, request({ revision: 3 })), /denied/);
  assert.deepEqual(dispatched, [{ id: 'a', change: { brightness: 72 } }, { id: 'a', change: { on: false } }]);
});

test('expiry, revoke, silent source and rate limits never schedule a later write', async t => {
  const { policy, token, request, send, dispatched } = lab(t);
  for (const expires of [Date.now(), Date.now() + 5001, NaN]) assert.match(await send({ expires }), /deadline/);
  for (const requestId of ['', 'bad/id', 'a'.repeat(65)]) assert.match(await send({ requestId }), /Invalid/);
  const expiring = policy.grant(['a'], Date.now() + 500);
  const pending = policy.submit(origin, expiring, request());
  t.mock.timers.tick(500);
  assert.match(await pending, /denied/);
  const timedOut = send();
  t.mock.timers.tick(3000);
  assert.match(await timedOut, /timed out/);
  const revoking = send();
  policy.revoke(token);
  assert.match(await revoking, /denied/);
  const viewer = policy.grant(['a'], Date.now() + 60_000);
  for (let revision = 1; revision <= 16; revision++) {
    const on = revision % 2 === 1;
    const result = policy.submit(origin, viewer, request({ revision, change: { on } }));
    policy.observe({ ...readings[0], on }, revision + 1);
    assert.equal(await result, '');
  }
  assert.match(await policy.submit(origin, viewer, request({ revision: 17 })), /Too many/);
  t.mock.timers.tick(45_000);
  assert.match(await policy.submit(origin, viewer, request({ revision: 17 })), /Stale/);
  assert.equal(dispatched.length, 19);
});

test('initial readings are synchronous; non-power setters light an off lamp only after feedback', async t => {
  const devices = fixture(t);
  const [a, b, c, d, speaker] = devices;
  const frames = [];
  const controls = simulation(devices, readings, () => frames.push([controls.pending(a), a.on, a.level]));
  assert.equal(a.on, false);
  assert.equal(a.level, 48);
  assert.equal(controls.capabilities(speaker), null);
  assert.equal(controls.capabilities(b).white, true);
  assert.equal(controls.capabilities(b).color, false);
  assert.equal(controls.capabilities(c).white, false);
  assert.equal(controls.capabilities(d).brightness, false);
  for (const change of [{ brightness: 1 }, { brightness: 100 }, { kelvin: 2000 }, { kelvin: 6500 },
    { rgb: [0, 0, 0] }, { rgb: [255, 0, 32] }]) {
    const level = a.level;
    const setting = controls.send(a, change);
    assert.deepEqual(frames.at(-1), [true, false, level]);
    assert.equal(controls.available(a), false);
    t.mock.timers.tick(500);
    assert.equal(await setting, true);
    assert.deepEqual(frames.at(-1), [false, true, change.brightness ?? level]);
    if (change.kelvin) assert.equal(a.kelvin, change.kelvin);
    if (change.rgb) {
      assert.equal(a.kelvin, null);
      assert.equal(a.color, change.rgb[0] ? '#ff0020' : '#000000');
    }
    const off = controls.send(a, { on: false });
    t.mock.timers.tick(500);
    assert.equal(await off, true);
    assert.equal(a.on, false);
  }
  assert.equal(readings[0].brightness, 48);
  assert.equal(readings[0].kelvin, 3000);
});

test('ungranted, duplicate and incomplete readings never become writable', async t => {
  const devices = fixture(t);
  const state = [readings[0], readings[0], { ...readings[1], on: null }, readings[2], readings[4]];
  const controls = simulation(devices, state, () => {}, { ...profiles, d: full });
  for (const device of devices) {
    assert.equal(controls.available(device), false);
    assert.equal(await controls.send(device, { on: true }), false);
  }
  assert.equal(devices[2].on, false);
  assert.equal(devices[4].playback, 'playing');
});

test('denial, timeout, external changes, cancellation and loss never replay on recovery', async t => {
  const devices = fixture(t);
  const [a] = devices;
  const controls = simulation(devices, readings, () => {}, profiles);
  controls.scenario('deny');
  assert.equal(await controls.send(a, { on: true }), false);
  assert.match(controls.message, /denied/);
  controls.scenario('timeout');
  const timeout = controls.send(a, { on: true });
  assert.equal(controls.pending(a), true);
  t.mock.timers.tick(2000);
  assert.equal(await timeout, false);
  assert.match(controls.message, /timed out/);
  assert.equal(a.on, false);
  const interrupted = controls.send(a, { brightness: 88 });
  controls.scenario('external');
  assert.equal(await interrupted, false);
  assert.equal(a.on, true);
  assert.match(controls.message, /elsewhere/);
  const cancelled = controls.send(a, { on: false });
  controls.cancel();
  assert.equal(await cancelled, false);
  const dropped = controls.send(a, { on: false });
  controls.scenario('offline');
  assert.equal(controls.online, false);
  assert.equal(controls.pending(a), false);
  assert.equal(await controls.send(a, { on: false }), false);
  controls.scenario('recover');
  assert.equal(await dropped, false);
  t.mock.timers.tick(3000);
  assert.equal(controls.online, true);
  assert.equal(controls.message, '');
  assert.equal(a.on, true);
  assert.equal(a.level, 48);
});

test('room power rejects mixed scopes, reports partial failure, skips unavailable members and preserves external state', async t => {
  const devices = fixture(t);
  const [a, b, , d, speaker] = devices;
  const controls = simulation(devices, readings, () => {});
  assert.equal(await controls.room([a, d], true), false);
  assert.equal(await controls.room([a, a], true), false);
  assert.equal(await controls.room([{ ...a }], true), false);
  const group = [a, b, speaker];
  controls.scenario('deny', b);
  const partial = controls.room(group, true);
  t.mock.timers.tick(500);
  assert.equal(await partial, false);
  assert.match(controls.message, /Partial.*1 of 2 confirmed.*denied/);
  assert.equal(a.on, true);
  assert.equal(b.on, false);
  controls.scenario('unavailable', a);
  const available = controls.room(group, true);
  assert.match(controls.message, /Pending.*1 skipped/);
  t.mock.timers.tick(500);
  assert.equal(await available, false);
  assert.match(controls.message, /1 of 2 confirmed.*1 skipped/);
  assert.equal(b.on, true);
  controls.scenario('unavailable', b);
  assert.equal(await controls.room(group, false), false);
  assert.match(controls.message, /No lights available.*2 skipped/);
  controls.scenario('recover');
  assert.equal(a.on, true);
  assert.equal(b.on, true);
  const complete = controls.room(group, false);
  t.mock.timers.tick(500);
  assert.equal(await complete, true);
  assert.equal(a.on, false);
  assert.equal(b.on, false);
  assert.equal(speaker.playback, 'playing');
  assert.equal(d.on, false);
});

test('room feedback distinguishes denied and skipped lights; overlapping changes cannot replay', async t => {
  const devices = fixture(t);
  const [a, b, c, , speaker] = devices;
  const controls = simulation(devices, readings, () => {});
  const group = [a, b, c, speaker];
  controls.scenario('unavailable', c);
  controls.scenario('deny', b);
  const turningOn = controls.room(group, true);
  assert.equal(await controls.room(group, false), false);
  assert.equal(await controls.send(a, { brightness: 90 }), false);
  assert.match(controls.message, /Pending.*on.*1 skipped/);
  t.mock.timers.tick(500);
  assert.equal(await turningOn, false);
  assert.match(controls.message, /1 of 3 confirmed.*1 skipped.*denied/);
  controls.scenario('recover');
  t.mock.timers.tick(2000);
  assert.deepEqual([a.on, a.level, b.on, c.on], [true, 48, false, false]);

  const cancelled = controls.room(group, true);
  assert.equal(controls.pending(a), false, 'already on');
  assert.equal(controls.pending(b), true);
  controls.cancel();
  t.mock.timers.tick(2000);
  assert.equal(await cancelled, false);
  assert.deepEqual([a.on, b.on, c.on], [true, false, false]);
  assert.equal(controls.message, '');
});

test('an external switch during room power wins even for an unchanged neighbour', async t => {
  const devices = fixture(t);
  const [a, b, c] = devices;
  const controls = simulation(devices, [{ ...readings[0], on: true }, ...readings.slice(1)], () => {}, profiles);
  const room = controls.room([a, b, c], true);
  assert.equal(controls.pending(a), false);
  assert.equal(controls.pending(b), true);
  controls.scenario('external', a);
  t.mock.timers.tick(500);
  assert.equal(await room, false);
  assert.match(controls.message, /1 of 2 confirmed.*elsewhere/);
  assert.deepEqual([a.on, b.on, c.on], [false, true, false]);
});

test('a late result cannot overwrite a newer action or replay after reconnect', async t => {
  const devices = fixture(t);
  const [a, b] = devices;
  const controls = simulation(devices, readings, () => {});
  controls.scenario('timeout', a);
  const slow = controls.send(a, { on: true });
  const level = controls.send(b, { brightness: 81 });
  assert.match(controls.message, /Pending.*81%/);
  assert.equal(b.level, 48);
  t.mock.timers.tick(500);
  assert.equal(await level, true);
  assert.match(controls.message, /Confirmed.*81%/);
  t.mock.timers.tick(1500);
  assert.equal(await slow, false);
  assert.match(controls.message, /Confirmed.*81%/);
  assert.equal(a.on, false);

  const off = controls.room([a, b], false);
  controls.scenario('offline');
  controls.scenario('recover');
  assert.equal(await off, false);
  t.mock.timers.tick(3000);
  assert.deepEqual([a.on, b.on, b.level], [false, true, 81]);
  assert.equal(controls.message, '');
});
