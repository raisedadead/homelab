import { hex } from '../shared/light-color.js';
import { snapshots } from '../shared/snapshots.js';
import { parseRoster } from './feed.js';
import { lightControls } from './light-controls.js';
import { element, label } from './pages.js';
import { createView } from './view.js';

const pairing = document.querySelector('#pairing');
const form = pairing.querySelector('form');
const code = form.querySelector('#code');
const pairStatus = pairing.querySelector('#pair-status');
const indicator = document.querySelector('#connection');
const root = document.querySelector('#stage');
const sessionKey = 'apartment-dashboard.office';
const silence = 5000;
const confirmationTime = 5000;
const powerOnly = Object.freeze({ brightness: false, white: false, color: false });
let socket, timer, session, display;
let delay = 1000;

function remember(value) {
  session = value;
  try {
    if (value) sessionStorage.setItem(sessionKey, value);
    else sessionStorage.removeItem(sessionKey);
  } catch (error) {
    if (error.name !== 'SecurityError' && error.name !== 'QuotaExceededError') throw error;
  }
}

function profile({ revision, profile: next }, previous) {
  if (!next || typeof revision !== 'string' || !/^[a-f0-9]{64}$/.test(revision)) return null;
  const { brightness, white, color, min, max } = next;
  if (typeof brightness !== 'boolean' || typeof white !== 'boolean' || typeof color !== 'boolean' ||
      (white && (!Number.isSafeInteger(min) || !Number.isSafeInteger(max) || min < 1 || max < min))) return null;
  // A heartbeat or reading change must not replace a focused slider.
  return previous && previous.brightness === brightness && previous.white === white && previous.color === color &&
    previous.min === min && previous.max === max ? previous : next;
}

function matches(device, change) {
  if (device.on !== (change.on ?? true)) return false;
  if (change.rgb) return !device.kelvin && device.color === hex(change.rgb);
  if (change.kelvin) return device.kelvin === change.kelvin;
  return !change.brightness || device.level === change.brightness;
}

function summary({ observed, unchanged, skipped, rejected, uncertain, failed }) {
  const sent = observed + rejected + uncertain;
  const total = sent + unchanged + skipped + failed;
  if (total === 1) {
    if (observed) return 'Change observed';
    if (unchanged) return 'Unchanged';
    if (rejected) return 'Rejected';
    if (uncertain) return 'Unconfirmed';
    return 'Not sent';
  }
  const parts = [];
  if ((observed || unchanged) && (skipped || rejected || uncertain || failed)) parts.push('Partial');
  if (sent) parts.push(`${observed} of ${sent} observed`);
  if (unchanged) parts.push(`${unchanged} unchanged`);
  if (skipped) parts.push(`${skipped} skipped`);
  if (rejected) parts.push(`${rejected} rejected`);
  if (uncertain) parts.push(`${uncertain} unconfirmed`);
  if (failed) parts.push(`${failed} not sent`);
  return parts.join(' · ');
}

function dashboard(roster, plan) {
  const devices = new Map(roster.devices.map(device => [device.id, device]));
  const requests = new Map();
  const detailStatus = element('output', '');
  let dirty = false, received = false, freshUntil = 0, expires, sequence = 0, feedback = '', batch;
  const model = snapshots(roster.devices, () => { dirty = true; });
  const capabilities = device => {
    if (device.audio || device.availability !== 'available' || device.on === null || !device.profile) return null;
    return device.on ? device.profile : powerOnly;
  };
  const pending = device => !!device.request;
  const available = device => !!capabilities(device) && !pending(device) && !document.hidden &&
    socket?.readyState === WebSocket.OPEN && performance.now() < freshUntil;

  function refresh() {
    const state = freshUntil ? 'connected' : received ? 'stale' : 'empty';
    const status = freshUntil ? 'Live' : received ? 'Offline · last known' : 'Offline · no readings';
    const message = feedback ? `${status} · ${feedback}` : status;
    indicator.dataset.state = state;
    label(indicator, message);
    label(detailStatus, message);
    render();
    dirty = false;
  }

  function finish(request, outcome) {
    const { device } = request;
    clearTimeout(request.timer);
    requests.delete(request.requestId);
    device.request = null;
    dirty = true;
    batch[outcome]++;
    if (!requests.size) feedback = summary(batch);
  }

  // Acknowledgement and observation can arrive in either order. Neither an
  // acknowledgement alone nor another copy of the original reading suffices.
  function reconcile(request) {
    const { device, revision, change, confirmBy } = request;
    if (performance.now() >= confirmBy || !capabilities(device)) finish(request, 'uncertain');
    else if (request.accepted && device.revision !== revision && matches(device, change)) finish(request, 'observed');
  }

  function send(lights, change) {
    if (lights.some(pending)) return;
    // Concurrent changes share one feedback line. A neighbouring success must
    // not erase an earlier rejection or timeout while the others are in flight.
    if (!requests.size) batch = { unchanged: 0, skipped: 0, observed: 0, rejected: 0, uncertain: 0, failed: 0 };
    const buffered = socket?.bufferedAmount;
    for (const device of lights) {
      if (!available(device) || (!device.on && change.on === undefined)) {
        batch.skipped++;
        continue;
      }
      if (matches(device, change)) {
        batch.unchanged++;
        continue;
      }
      if (buffered) {
        batch.failed++;
        continue;
      }
      const requestId = ++sequence;
      const { id, revision } = device;
      const request = { requestId, device, revision, change, confirmBy: performance.now() + confirmationTime };
      request.timer = setTimeout(() => {
        finish(request, 'uncertain');
        refresh();
      }, confirmationTime);
      device.request = request;
      requests.set(requestId, request);
      socket.send(JSON.stringify({ requestId, id, revision, expires, change }));
    }
    feedback = requests.size ? 'Pending' : summary(batch);
    refresh();
  }

  const controls = lightControls({
    member: device => !device.audio,
    capabilities, available, pending,
    send: (device, change) => send([device], change),
    room: (lights, on) => send(lights, { on }),
  });
  const render = createView(root, roster, plan, {
    ...controls,
    detail(node, reading, close) {
      const update = controls.detail(node, reading, close);
      reading.parentElement.after(detailStatus);
      return update;
    },
    pin(marker, device) {
      marker.disabled = !available(device);
      marker.setAttribute('aria-busy', pending(device));
      if (device.on === null) marker.removeAttribute('aria-pressed');
      else marker.setAttribute('aria-pressed', device.on);
    },
    toggle(device) {
      if (available(device)) send([device], { on: !device.on });
    },
  });

  function lost() {
    freshUntil = 0;
    expires = undefined;
    model.disconnect();
    for (const request of requests.values()) finish(request, 'uncertain');
    if (dirty || !received) refresh();
  }

  return {
    lost,
    destroy() {
      for (const request of requests.values()) clearTimeout(request.timer);
      render.destroy();
    },
    state({ records, expires: deadline }) {
      if (records === null || !Number.isSafeInteger(deadline) || deadline <= 0) return lost();
      // Only the server interprets its deadline. Local timers measure elapsed time.
      expires = deadline;
      freshUntil = performance.now() + silence;
      received = true;
      model.replace(records);
      for (const record of records) {
        const device = devices.get(record?.id);
        if (!device || device.audio) continue;
        const next = profile(record, device.profile);
        if (device.profile !== next) dirty = true;
        device.profile = next;
        device.revision = record.revision;
      }
      for (const request of requests.values()) reconcile(request);
      if (dirty) refresh();
    },
    result({ requestId, status }) {
      const request = requests.get(requestId);
      if (!request) return;
      if (status === 'accepted') {
        request.accepted = true;
        reconcile(request);
      } else finish(request, status === 'rejected' ? 'rejected' : 'uncertain');
      if (dirty) refresh();
    },
  };
}

function detach() {
  clearTimeout(timer);
  if (!socket) return;
  socket.onopen = socket.onmessage = socket.onclose = null;
  socket.close();
  socket = null;
}

function clear() {
  detach();
  display?.destroy();
  display = null;
  root.hidden = indicator.hidden = true;
  pairing.hidden = false;
  form.reset();
}

function deny() {
  clear();
  remember(null);
  form.hidden = false;
  label(pairStatus, 'Access denied. Request a new code.');
  code.focus();
}

function disconnected() {
  detach();
  display?.lost();
  label(pairStatus, 'Office display offline.');
  form.hidden = !!session;
  if (!session) return code.focus();
  // Only the session can reconnect. Pairing codes and commands are never replayed.
  timer = setTimeout(resume, delay);
  delay = Math.min(delay * 2, 30_000);
}

function connect(pair) {
  clearTimeout(timer);
  form.hidden = true;
  label(pairStatus, 'Connecting…');
  const channel = socket = new WebSocket('ws://127.0.0.1:47821/office');
  timer = setTimeout(disconnected, 10_000);
  let initialized = false;
  channel.onopen = () => {
    channel.send(JSON.stringify(pair ? { pair } : { session }));
    pair = null;
  };
  channel.onclose = event => event.code === 4403 ? deny() : disconnected();
  channel.onmessage = event => {
    let frame;
    try {
      frame = JSON.parse(event.data);
    } catch (error) {
      if (error instanceof SyntaxError) return deny();
      throw error;
    }
    if (!initialized) {
      const roster = parseRoster(frame?.roster);
      if (frame?.type !== 'init' || !roster || roster.rooms.length !== 1 ||
          typeof frame.session !== 'string' || !frame.session ||
          typeof frame.plan !== 'string' || !frame.plan.startsWith('data:image/svg+xml;base64,')) return deny();
      initialized = true;
      remember(frame.session);
      pairing.hidden = true;
      root.hidden = indicator.hidden = false;
      if (!display) {
        label(indicator, 'Connecting…');
        display = dashboard(roster, frame.plan);
      }
    } else if (frame?.type === 'result') return display.result(frame);
    else if (frame?.type === 'state' && (frame.records === null || Array.isArray(frame.records))) {
      delay = 1000;
      display.state(frame);
    } else return deny();
    clearTimeout(timer);
    timer = setTimeout(disconnected, silence);
  };
}

function resume() {
  if (document.hidden || socket) return;
  if (session) connect();
  else form.hidden = false;
}

if (self === top && location.origin === 'http://127.0.0.1:47821') {
  try {
    session = sessionStorage.getItem(sessionKey);
  } catch (error) {
    if (error.name !== 'SecurityError') throw error;
  }
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (event.isTrusted && !socket && !document.hidden) connect(code.value);
    form.reset();
  });
  // Only native activations and committed changes can reach the live widgets.
  const lightAction = '[data-power], [data-room-power], [data-pin], [data-setting], [data-swatch]';
  for (const type of ['click', 'input', 'change', 'keydown']) {
    root.addEventListener(type, event => {
      if ((!event.isTrusted || event.repeat) && event.target.closest(lightAction)) {
        event.preventDefault();
        event.stopPropagation();
      }
    }, true);
  }
  window.addEventListener('pagehide', clear);
  window.addEventListener('pageshow', resume);
  document.addEventListener('visibilitychange', () => document.hidden ? clear() : resume());
  resume();
} else label(pairStatus, 'Open the Office display directly.');
