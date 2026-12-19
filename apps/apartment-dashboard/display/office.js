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
const connecting = document.querySelector('#connecting');
const indicator = document.querySelector('#connection');
const root = document.querySelector('#stage');
const lan = location.protocol === 'https:';
const embedded = self !== top;
const controlPath = lan ? (embedded ? embeddedControlPath() : '/control') : null;
const sessionKey = 'apartment-dashboard.office';
const silence = 5000;
const confirmationTime = 5000;
let socket, timer, session, display;
let delay = 1000;

function embeddedControlPath() {
  const ancestors = location.ancestorOrigins;
  if (ancestors?.length !== 1 || !URL.canParse(ancestors[0])) return null;
  const parent = new URL(ancestors[0]);
  if (parent.protocol !== 'https:' || parent.port || parent.origin !== ancestors[0]) return null;
  // Keep reconnects bound to the parent even if the gateway's framing policy changes.
  return `/control?embedded=${parent.hostname}`;
}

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

function summary({ name, observed, unchanged, skipped, rejected, uncertain, failed }) {
  const exceptions = skipped + rejected + uncertain + failed;
  if (!exceptions) return '';
  if (observed + unchanged + exceptions === 1) {
    if (skipped) return `Skipped ${name}.`;
    if (rejected) return `Change denied for ${name}.`;
    if (uncertain) return `Couldn’t confirm the change to ${name}.`;
    return `No change sent to ${name}.`;
  }
  const parts = [];
  if (observed) parts.push(`${observed} changed`);
  if (unchanged) parts.push(`${unchanged} unchanged`);
  if (skipped) parts.push(`${skipped} skipped`);
  if (rejected) parts.push(`${rejected} denied`);
  if (uncertain) parts.push(`${uncertain} unconfirmed`);
  if (failed) parts.push(`${failed} not sent`);
  return `${parts.join(', ')}.`;
}

function message(state, feedback) {
  if (state === 'connected') return feedback;
  const offline = state === 'stale' ? 'Offline. Showing last readings.' : 'Offline. No readings yet.';
  return feedback ? `${offline} ${feedback}` : offline;
}

function dashboard(roster, plan, manifest) {
  let activeRoom;
  const items = new Map();
  const requests = new Map();
  const weather = element('span', 'weather');
  weather.hidden = true;
  let dirty = false, received = false, freshUntil = 0, expires, sequence = 0, feedback = '', batch;
  const model = snapshots(roster.devices, () => { dirty = true; });
  const capabilities = device => {
    if (device.audio || device.availability !== 'available' || device.on === null || !device.profile) return null;
    return device.profile;
  };
  const pending = device => !!device.request;
  const inRoom = device => !activeRoom || device.room === activeRoom;
  const available = device => inRoom(device) && !!capabilities(device) && !pending(device) && !document.hidden &&
    socket?.readyState === WebSocket.OPEN && performance.now() < freshUntil;

  function updateWeather(reading) {
    const condition = typeof reading?.condition === 'string' ? reading.condition.trim() : '';
    const hidden = !condition || /^(unknown|unavailable)$/i.test(condition) ||
      !Number.isFinite(reading.temperature) || (reading.unit !== '°C' && reading.unit !== '°F');
    label(weather, hidden ? '' : `${Math.round(reading.temperature)}${reading.unit} ${condition}`);
    if (weather.hidden !== hidden) weather.hidden = hidden;
  }

  function refresh() {
    const state = freshUntil ? 'connected' : received ? 'stale' : 'empty';
    if (indicator.dataset.state === 'connecting') connecting.remove();
    indicator.dataset.state = state;
    label(indicator, message(state, feedback));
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
    if (!requests.size) {
      const name = lights.length === 1 ? items.get(lights[0].id).name : undefined;
      batch = { name, unchanged: 0, skipped: 0, observed: 0, rejected: 0, uncertain: 0, failed: 0 };
    }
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
    feedback = requests.size ? '' : summary(batch);
    refresh();
  }

  const controls = lightControls({
    member: device => !device.audio,
    requiresPower: true,
    capabilities, available, pending,
    send: (device, change) => send([device], change),
    room(lights, on) {
      if (activeRoom && lights.every(inRoom)) send(lights, { on });
    },
  });
  const render = createView(root, roster, plan, {
    ...controls,
    weather,
    row(item) {
      items.set(item.device.id, item);
      return controls.row(item);
    },
    select({ view, node, id }) {
      activeRoom = view === 'plan' ? id : undefined;
      // A modal makes the rest of the document inert. Keep one live region.
      if (view === 'device') node.querySelector('.card-header').after(indicator);
      else if (view === 'overview') node.querySelector('.tools').append(indicator);
      else root.querySelector('.bar-info').append(indicator);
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
    updateWeather(null);
    freshUntil = 0;
    expires = undefined;
    model.disconnect();
    for (const request of requests.values()) finish(request, 'uncertain');
    if (dirty || !received) refresh();
  }

  return {
    lost,
    matchesLayout: (nextPlan, nextManifest) => nextPlan === plan && nextManifest === manifest,
    destroy() {
      for (const request of requests.values()) clearTimeout(request.timer);
      render.destroy();
    },
    state({ records, expires: deadline, weather: reading }) {
      updateWeather(reading);
      // Only the server interprets its deadline. Local timers measure elapsed time.
      expires = deadline;
      freshUntil = performance.now() + silence;
      received = true;
      model.replace(records);
      for (const record of records) {
        const device = items.get(record?.id)?.device;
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
  // Don't retain a detached card or a light name across sessions.
  indicator.remove();
  indicator.replaceChildren();
  root.hidden = indicator.hidden = true;
  pairStatus.replaceChildren();
  pairing.hidden = false;
  form.reset();
}

function endSession(reason = 'Invalid response. Pair again.') {
  clear();
  if (lan) {
    label(pairStatus, 'Invalid response. Reload the display.');
    return;
  }
  remember(null);
  form.hidden = false;
  label(pairStatus, reason);
  code.focus();
}

function disconnected() {
  detach();
  display?.lost();
  label(pairStatus, lan ? 'Display offline. Reconnecting…' : 'Office display offline.');
  form.hidden = lan || !!session;
  if (!form.hidden) return code.focus();
  // Only the session can reconnect. Pairing codes and commands are never replayed.
  timer = setTimeout(resume, delay);
  delay = Math.min(delay * 2, 30_000);
}

function connect(pair) {
  clearTimeout(timer);
  form.hidden = true;
  if (!display) pairStatus.replaceChildren(connecting);
  const channel = socket = new WebSocket(lan ? `wss://${location.host}${controlPath}` : 'ws://127.0.0.1:47821/office');
  timer = setTimeout(disconnected, 10_000);
  let initialized = false;
  if (!lan) channel.onopen = () => {
    channel.send(JSON.stringify(pair ? { pair } : { session }));
    pair = null;
  };
  channel.onclose = event => {
    if (event.code !== 4403) return disconnected();
    if (!lan) return endSession('Access denied. Request a new code.');
    clear();
    location.replace('/');
  };
  channel.onmessage = event => {
    if (document.hidden) return clear();
    let frame;
    try {
      frame = JSON.parse(event.data);
    } catch (error) {
      if (error instanceof SyntaxError) return endSession();
      throw error;
    }
    if (!initialized) {
      const roster = parseRoster(frame?.roster);
      if (frame?.type !== 'init' || !roster ||
          typeof frame.plan !== 'string' || !frame.plan.startsWith('data:image/svg+xml;base64,')) return endSession();
      if (lan) {
        if ('session' in frame) return endSession();
      } else {
        if (roster.rooms.length !== 1 || typeof frame.session !== 'string' || !frame.session) return endSession();
        remember(frame.session);
      }
      initialized = true;
      const manifest = JSON.stringify(frame.roster);
      if (display && !display.matchesLayout(frame.plan, manifest)) {
        display.destroy();
        display = null;
      }
      pairing.hidden = true;
      root.hidden = indicator.hidden = false;
      if (!display) {
        indicator.dataset.state = 'connecting';
        indicator.replaceChildren(connecting);
        display = dashboard(roster, frame.plan, manifest);
      }
    } else if (frame?.type === 'result') {
      const { requestId, status } = frame;
      if (!Number.isSafeInteger(requestId) || requestId <= 0 ||
          (status !== 'accepted' && status !== 'rejected' && status !== 'uncertain')) return endSession();
      return display.result(frame);
    } else if (frame?.type === 'state') {
      const { records, expires } = frame;
      if (records === null && expires === null) display.lost();
      else if (Array.isArray(records) && Number.isSafeInteger(expires) && expires > 0) display.state(frame);
      else return endSession();
      delay = 1000;
    } else return endSession();
    clearTimeout(timer);
    timer = setTimeout(disconnected, silence);
  };
}

function resume() {
  if (document.hidden || socket) return;
  if (lan || session) connect();
  else form.hidden = false;
}

function setupOffice() {
  document.title = 'Office display';
  label(pairing.querySelector('h1'), 'Pair Office display');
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
}

// The authenticated LAN shell's frame-ancestors policy gates embedding.
if (controlPath || (!embedded && location.origin === 'http://127.0.0.1:47821')) {
  if (!lan) setupOffice();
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
} else label(pairStatus, 'Open the display directly.');
