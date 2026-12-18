const key = /^[A-Za-z0-9_-]{1,64}$/;
const coordinate = value => Number.isFinite(value) && value >= 0 && value <= 1;
const roomIcons = new Set(['room', 'bed', 'desk', 'sofa', 'diya', 'dining']);
const lightIcons = new Set(['bulb', 'floorLamp', 'bedside', 'wall', 'ceiling', 'panelLight']);
const named = item => typeof item?.id === 'string' && key.test(item.id) &&
  typeof item.name === 'string' && item.name.trim().length > 0;

// Pins are decorative. A missing or ambiguous pin must never hide its list entry.
export function parseRoster(value) {
  if (value?.version !== 1 || !Array.isArray(value.rooms) || !value.rooms.length ||
      !Array.isArray(value.devices) || !value.devices.length) return null;
  const rooms = new Set();
  for (const room of value.rooms) {
    if (!named(room) || rooms.has(room.id) || (room.icon !== undefined && !roomIcons.has(room.icon))) return null;
    rooms.add(room.id);
  }
  const devices = new Map();
  for (const item of value.devices) {
    if (!named(item) || devices.has(item.id) || !rooms.has(item.room) || typeof item.audio !== 'boolean') return null;
    const { id, name, room, audio, icon } = item;

    if (icon !== undefined && !(audio ? icon === 'speaker' : lightIcons.has(icon))) return null;
    devices.set(id, { id, name, room, audio, icon, availability: 'unknown', on: null, level: null,
      playback: null, muted: null, kelvin: null, color: null });
  }
  const pins = new Map();
  if (Array.isArray(value.plan?.pins)) {
    for (const pin of value.plan.pins) {
      if (devices.get(pin?.id)?.audio !== false) continue;
      const { id, x, y } = pin;
      pins.set(id, !pins.has(id) && coordinate(x) && coordinate(y) ? { id, x, y } : null);
    }
  }
  const valid = [...pins.values()].filter(Boolean);
  const plan = valid.length ? { pins: valid } : null;
  if (plan && value.plan.layers) {
    for (const layer of ['regions', 'spill']) {
      const areas = value.plan.layers[layer];
      if (!areas || typeof areas !== 'object' || Array.isArray(areas)) return null;
      for (const [id, parts] of Object.entries(areas)) {
        if (!rooms.has(id) || !Array.isArray(parts) || !parts.length || parts.length > 32) return null;
        for (const points of parts) {
          if (!Array.isArray(points) || points.length < 3 || points.length > 256 ||
              !points.every(p => Array.isArray(p) && p.length === 2 && p.every(coordinate))) return null;
        }
      }
      plan[layer] = areas;
    }
  }
  return { rooms: value.rooms, devices: [...devices.values()], plan };
}

const silence = 45_000;
const maxBackoff = 30_000;

// Read-only by construction. The gateway authenticates the session on the HTTP
// request and upgrade. Never send credentials, client messages or a HA URL.
export function subscribe({ roster, replace, lost, denied, invalid, suspend }) {
  const url = new URL('/v1', location.origin);
  if (url.protocol === 'https:') url.protocol = 'wss:';
  else if (url.protocol === 'http:' && url.hostname === '127.0.0.1') url.protocol = 'ws:';
  else {
    denied();
    return;
  }

  let current;
  let deadline;
  let timer;
  let delay = 1000;
  let manifest;
  let stopped = false;

  function close() {
    clearTimeout(timer);
    clearTimeout(deadline);
    const session = current;
    current = undefined;
    session?.abort();
  }

  function stop(report) {
    stopped = true;
    close();
    manifest = undefined;
    report();
  }

  function retry() {
    close();
    lost();
    timer = setTimeout(connect, delay);
    delay = Math.min(maxBackoff, delay * 2);
  }

  async function connect() {
    if (document.hidden || stopped || current) return;
    const session = new AbortController();
    current = session;
    const { signal } = session;
    deadline = setTimeout(retry, 10_000);
    // A failed upgrade does not expose an HTTP status to JS. Recheck access and
    // bindings before every attempt without dropping the previous view on loss.
    let source;
    try {
      const response = await fetch('/roster.json', { signal, cache: 'no-store', redirect: 'error' });
      if (signal.aborted) return;
      if (response.status === 401 || response.status === 403) return stop(denied);
      if (!response.ok) return retry();
      source = await response.text();
    } catch (error) {
      if (signal.aborted) return;
      if (error instanceof TypeError) return retry();
      throw error;
    }
    if (signal.aborted) return;
    if (manifest !== source) {
      let config;
      try {
        config = parseRoster(JSON.parse(source));
      } catch (error) {
        if (!(error instanceof SyntaxError)) throw error;
      }
      if (!config) return stop(invalid);
      manifest = source;
      roster(config);
    }
    const socket = new WebSocket(url);
    signal.addEventListener('abort', () => socket.close(), { once: true });
    socket.addEventListener('close', event => {
      if ([1008, 4401, 4403].includes(event.code)) stop(denied);
      else retry();
    }, { signal });
    socket.addEventListener('message', event => {
      if (typeof event.data !== 'string' || event.data.length > 262144) return retry();
      let records;
      try {
        records = JSON.parse(event.data);
      } catch (error) {
        if (error instanceof SyntaxError) return retry();
        throw error;
      }
      if (records !== null && (!Array.isArray(records) || records.some(record =>
        typeof record?.id !== 'string' || !key.test(record.id) ||
        !['available', 'unknown', 'unavailable'].includes(record.availability)))) return retry();
      clearTimeout(deadline);
      deadline = setTimeout(retry, silence);
      delay = 1000;
      if (records === null) lost();
      else replace(records);
    }, { signal });
  }

  function pause() {
    if (stopped) return;
    close();
    manifest = undefined;
    suspend();
  }
  window.addEventListener('pagehide', pause);
  window.addEventListener('pageshow', connect);
  document.addEventListener('visibilitychange', () => document.hidden ? pause() : connect());
  connect();
}
