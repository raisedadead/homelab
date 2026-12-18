import { snapshots } from '../shared/snapshots.js';

const within = (value, min, max) => Number.isSafeInteger(value) && min <= value && value <= max;
const byte = value => within(value, 0, 255);
const offline = 'Offline · Last known state';
const denied = 'Access denied';
const timeout = 'Change timed out';
const external = 'Changed elsewhere';
const unavailable = 'Light unavailable';

function profile(value) {
  if (!value) return null;
  const { brightness, white, color, min = 2000, max = 6500 } = value;
  if (typeof brightness !== 'boolean' || typeof white !== 'boolean' || typeof color !== 'boolean' ||
      !Number.isSafeInteger(max) || !within(min, 1, max)) return null;
  return Object.freeze({ brightness, white, color, min, max });
}

function setting(change, allowed) {
  if (!change || typeof change !== 'object' || Array.isArray(change) || Object.keys(change).length !== 1) return null;
  const { on, brightness, kelvin, rgb } = change;
  if (Object.hasOwn(change, 'on') && typeof on === 'boolean') return { on };
  if (Object.hasOwn(change, 'brightness') && allowed.brightness && within(brightness, 1, 100)) return { brightness };
  if (Object.hasOwn(change, 'kelvin') && allowed.white && within(kelvin, allowed.min, allowed.max)) return { kelvin };
  if (Object.hasOwn(change, 'rgb') && allowed.color && Array.isArray(rgb) && rgb.length === 3 &&
      byte(rgb[0]) && byte(rgb[1]) && byte(rgb[2])) return { rgb: [rgb[0], rgb[1], rgb[2]] };
  return null;
}

function matches(record, change) {
  if (record.on !== (change.on ?? true)) return false;
  if (change.rgb) return Array.isArray(record.rgb) && record.rgb.length === 3 &&
    change.rgb.every((channel, i) => channel === record.rgb[i]);
  if (change.kelvin) return record.kelvin === change.kelvin && !record.rgb;
  return !change.brightness || record.brightness === change.brightness;
}

// In-memory policy rehearsal only. The trusted side issues opaque sessions and
// supplies observations. A dispatch is not a confirmation or a browser grant.
export function lightAuthority(devices, profiles, origin, dispatch) {
  const lights = new Map();
  const sessions = new Map();
  for (const { id, audio } of devices) {
    if (audio || !Object.hasOwn(profiles, id)) continue;
    const allowed = profile(profiles[id]);
    if (allowed) lights.set(id, { allowed, revision: 0, available: false });
  }

  function grant(ids, expires) {
    const token = Symbol();
    sessions.set(token, { ids: new Set(ids), expires, seen: new Set(), recent: [] });
    return token;
  }
  function cancel(token, reason = 'Cancelled') {
    for (const light of lights.values()) {
      if (light.pending && light.pending.token === token) light.pending.finish(reason);
    }
  }
  function revoke(token, reason = denied) {
    sessions.delete(token);
    cancel(token, reason);
  }
  function observe(record, revision, elsewhere = false) {
    const light = lights.get(record.id);
    if (!light || !Number.isSafeInteger(revision) || revision < light.revision) return;
    light.observed = Date.now();
    if (revision === light.revision) return; // A heartbeat cannot confirm a write.
    light.revision = revision;
    light.available = record.availability === 'available' && typeof record.on === 'boolean';
    const pending = light.pending;
    if (!pending) return;
    if (light.observed >= pending.expires) pending.finish(timeout);
    else if (!light.available) pending.finish(unavailable);
    else if (elsewhere || !matches(record, pending.change)) pending.finish(external);
    else pending.finish('');
  }

  async function submit(source, token, request) {
    const now = Date.now();
    const session = sessions.get(token);
    if (source !== origin || !session || !(now < session.expires)) return denied;
    if (!request || Object.keys(request).length !== 5 ||
        !['requestId', 'id', 'revision', 'expires', 'change'].every(key => Object.hasOwn(request, key))) {
      return 'Invalid request';
    }
    const { requestId, id, revision, expires } = request;
    if (typeof requestId !== 'string' || !/^[A-Za-z0-9_-]{1,64}$/.test(requestId)) return 'Invalid request';
    if (!within(expires, now + 1, now + 5000)) return 'Invalid deadline';
    if (session.seen.has(requestId)) return 'Duplicate request';
    while (session.recent.length && now - session.recent[0] >= 1000) session.recent.shift();
    if (session.recent.length >= 16) return 'Too many changes';
    session.recent.push(now);
    session.seen.add(requestId);
    const light = lights.get(id);
    if (!light || !session.ids.has(id)) return denied;
    const change = setting(request.change, light.allowed);
    if (!change) return 'Unsupported setting';
    if (!light.available) return unavailable;
    if (revision !== light.revision || light.observed > now || now - light.observed >= 45_000) return 'Stale reading';
    if (light.pending) return 'Change already pending';

    const deadline = Math.min(expires, session.expires);
    return new Promise(resolve => {
      let stop;
      const timer = setTimeout(() => finish(deadline === session.expires ? denied : timeout), deadline - now);
      function finish(reason) {
        clearTimeout(timer);
        stop?.();
        light.pending = null;
        resolve(reason);
      }
      light.pending = { token, change, expires: deadline, finish };
      stop = dispatch(id, change, deadline);
    });
  }

  return {
    grant, revoke, cancel, observe, submit,
    capabilities: id => lights.get(id)?.allowed ?? null,
    revision: id => lights.get(id)?.revision,
    pending: id => !!lights.get(id)?.pending,
  };
}

// Deliberately varied fixtures, never inferred permissions for a live roster.
function examples(devices) {
  const profiles = Object.create(null);
  let index = 0;
  for (const { id, audio } of devices) {
    if (audio) continue;
    const kind = index++ % 4;
    profiles[id] = { brightness: kind < 3, white: kind < 2, color: kind === 0 };
  }
  return profiles;
}

export function simulation(devices, readings, render, profiles = examples(devices)) {
  const origin = 'https://simulation.invalid';
  const policy = lightAuthority(devices, profiles, origin, dispatch);
  const roster = new Set(devices);
  const records = structuredClone(readings);
  const byId = new Map();
  for (const record of records) {
    if (record) byId.set(record.id, byId.has(record.id) ? null : record);
  }
  const missing = new Set();
  let online, session, fault, generation = 0, latest = 0, message = '';
  const feed = snapshots(devices, ({ connected }) => { online = connected; });
  const capabilities = device => roster.has(device) ? policy.capabilities(device.id) : null;
  const pending = device => !!capabilities(device) && policy.pending(device.id);
  const available = device => online && !!capabilities(device) && device.availability === 'available' &&
    device.on !== null && !pending(device);

  function connect() {
    session = policy.grant(devices.filter(capabilities).map(device => device.id), Date.now() + 8 * 3600_000);
    for (const record of byId.values()) {
      if (record && policy.capabilities(record.id)) policy.observe(record, policy.revision(record.id) + 1);
    }
    feed.replace(records);
  }
  function publish(record, elsewhere) {
    policy.observe(record, policy.revision(record.id) + 1, elsewhere);
    feed.replace(records);
  }
  function dispatch(id, change, deadline) {
    if (fault?.kind === 'timeout' && (!fault.device || fault.device.id === id)) {
      fault = null;
      return;
    }
    const timer = setTimeout(() => {
      if (Date.now() >= deadline) return;
      const record = byId.get(id);
      if (change.rgb) delete record.kelvin;
      if (change.kelvin) delete record.rgb;
      Object.assign(record, change, { on: change.on ?? true });
      if (record.on && policy.capabilities(id).brightness && !record.brightness) record.brightness = 100;
      publish(record, false);
    }, 300);
    return () => clearTimeout(timer);
  }

  function request(device, change) {
    if (!online) return offline;
    if (!capabilities(device)) return denied;
    const { id } = device;
    const revision = policy.revision(id);
    // A synchronous read from the local source replaces a periodic heartbeat.
    const record = byId.get(id);
    if (record) policy.observe(record, revision);
    const reject = fault?.kind === 'deny' && (!fault.device || fault.device === device);
    if (reject) fault = null;
    return policy.submit(origin, reject ? null : session, {
      id, requestId: crypto.randomUUID(), revision, expires: Date.now() + 1800, change,
    });
  }
  async function send(device, change) {
    if (pending(device)) return false;
    const current = generation, action = ++latest;
    const result = request(device, change);

    const intent = change?.on != null ? (change.on ? 'On' : 'Off')
      : change?.brightness != null ? `${change.brightness}%` : change?.kelvin ? 'White light' : 'Colour';

    if (pending(device)) {
      message = `Pending · ${intent}`;
      render();
    }
    const failure = await result;
    if (current === generation) {
      // Other lights may still need to repaint, but only the latest action
      // owns the shared feedback line.
      if (action === latest) message = failure || `Confirmed · ${intent}`;
      render();
    }
    return !failure;
  }
  async function room(group, on) {
    if (typeof on !== 'boolean' || !group.length || new Set(group).size !== group.length ||
        group.some(device => !roster.has(device) || device.room !== group[0].room)) {
      message = denied;
      render();
      return false;
    }
    const targets = group.filter(capabilities);

    if (targets.some(pending)) return false;
    const current = generation, action = ++latest;
    let skipped = 0, waiting = 0;

    const requests = targets.map(device => {
      if (!available(device)) {
        skipped++;

        return null;
      }

      if (device.on === on) return '';
      waiting++;

      return request(device, { on }).then(reason => {
        // Don't hold confirmed readings behind a slower neighbour's timeout.
        if (--waiting && current === generation) render();

        return reason;
      });
    });

    const total = targets.length;
    const omitted = skipped ? ` · ${skipped} skipped` : '';

    if (skipped === total) {
      message = online ? `No lights available${omitted}` : offline;
      render();

      return false;
    }

    if (waiting) {
      message = `Pending · Lights ${on ? 'on' : 'off'}${omitted}`;
      render();
    }

    const results = await Promise.all(requests);

    if (current !== generation) return false;
    let confirmed = 0, failure = '';

    for (const [index, device] of targets.entries()) {
      const reason = results[index];

      if (reason === null) continue;
      // A light already at the requested state needs no write. Recheck its
      // reading too: an external switch may have moved while we were waiting.

      if (!reason && device.on === on) confirmed++;
      else if (!failure) failure = reason || (device.on == null ? unavailable : external);
    }

    if (action === latest) {
      const partial = confirmed && confirmed < total ? 'Partial · ' : '';
      message = `${partial}${confirmed} of ${total} confirmed${omitted}${failure ? ` · ${failure}` : ''}`;
    }

    render();

    return confirmed === total;
  }

  function cancel() {
    generation++;
    policy.cancel(session);
    fault = null;
    if (online) message = '';
    render();
  }
  function scenario(kind, device) {
    if (kind === 'offline') {
      generation++;
      policy.revoke(session, offline);
      session = null;
      fault = null;
      feed.disconnect();
      message = offline;
    } else if (kind === 'recover') {
      generation++;
      policy.revoke(session, 'Cancelled');
      fault = null;
      for (const record of missing) record.availability = 'available';
      missing.clear();
      connect();
      message = '';
    } else if (!online) return;
    else if (kind === 'deny' || kind === 'timeout') {
      fault = { kind, device };
      message = kind === 'deny' ? 'Next change will be denied' : 'Next change will time out';
    } else {
      const target = device ?? devices.find(pending) ?? devices.find(available);
      if (!capabilities(target) || target.availability !== 'available' || target.on === null) return;
      const record = byId.get(target.id);
      if (kind === 'external') {
        record.on = !record.on;
        message = external;
      } else if (kind === 'unavailable') {
        missing.add(record);
        record.availability = 'unavailable';
        message = unavailable;
      } else return;
      publish(record, true);
    }
    render();
  }

  connect();
  return { capabilities, pending, available, send, room, cancel, scenario,
    get online() { return online; }, get message() { return message; } };
}
