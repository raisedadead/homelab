import { Color } from '../output/preview/three.bundle.min.js';
import { start } from './controls.js';
import { white } from '../shared/light-color.js';
import { illustratedModel } from './illustrated-model.js';

const byId = id => document.getElementById(id);
const { roomNames, devices, plan, drawing, live } = JSON.parse(byId('snapshot').textContent);
const key = `apartment:${drawing}:pins`;
const place = byId('place');
const unpin = byId('unpin');
const cancelPin = byId('cancel-pin');

function loadPins() {
  try {
    const saved = localStorage.getItem(key);

    if (saved) return new Map(JSON.parse(saved));
  } catch (error) {
    // file: storage may be blocked in private browsing.
    if (error.name !== 'SecurityError') throw error;
  }

  const pins = new Map();

  for (const { room, pin } of plan.spaces) {
    if (room) pins.set(room, [pin[0], 0, pin[1]]);
  }

  return pins;
}

function createModel(canvas, controls, markers, onRoom, home) {
  const pins = loadPins();
  const lighting = new Map();
  const tint = new Color();

  const model = illustratedModel(canvas, plan, markers, (point, room) => {
    if (cancelPin.hidden) {
      if (room) onRoom(room);

      return;
    }

    pins.set(selected, point);
    save();
  });

  let selected;
  let daylight = false;

  function cancel() {
    cancelPin.hidden = true;
    canvas.parentElement.classList.remove('placing');
  }

  function select(id) {
    cancel();
    selected = id;
    unpin.hidden = !pins.has(id);
    place.textContent = pins.has(id) ? 'Move room pin' : 'Place room pin';
  }

  function save() {
    select(selected);
    canvas.dispatchEvent(new Event('pinchange'));
    update(daylight);

    try {
      localStorage.setItem(key, JSON.stringify([...pins]));
    } catch (error) {
      if (!['SecurityError', 'QuotaExceededError'].includes(error.name)) throw error;
      byId('error').textContent = 'Room pins will last only until reload.';
      byId('error').hidden = false;
    }
  }

  function update(day) {
    daylight = day;

    // Mix lights at the room pin rather than guessing individual fixture positions.
    for (const pool of lighting.values()) {
      pool.color.setScalar(0);
      pool.level = 0;
    }

    for (const device of controls) {
      if (device.audio || device.unavailable || !device.on || !device.level || !pins.has(device.room)) continue;
      let pool = lighting.get(device.room);

      if (!pool) {
        pool = { color: new Color(0), level: 0 };
        lighting.set(device.room, pool);
      }

      pool.color.add(tint.set(device.color ?? '#ffffff').multiplyScalar(device.level));
      pool.level += device.level;
    }

    for (const pool of lighting.values()) {
      if (!pool.level) continue;
      pool.color.multiplyScalar(1 / pool.level);
      pool.level = 100 * (1 - Math.exp(-pool.level / 100));
    }

    model.update(day, pins, lighting);
  }

  place.hidden = false;
  place.onclick = () => {
    home();
    cancelPin.hidden = false;
    cancelPin.textContent = `${roomNames[selected]} · Cancel`;
    canvas.parentElement.classList.add('placing');
    canvas.scrollIntoView({ block: 'nearest' });
  };

  unpin.onclick = () => {
    pins.delete(selected);
    save();
  };

  cancelPin.onclick = cancel;
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') cancel();
  });
  canvas.addEventListener('keydown', event => {
    if (event.key === 'Home') byId('reset-view').hidden = true;
  });

  return { select, cancel, update, reset: model.reset, thumbnails: model.thumbnails };
}

byId('snapshot').remove();
byId('model').setAttribute('aria-label', 'Illustrated apartment');

const options = { roomNames, devices, createModel, personal: true };

if (live) {
  const monitor = start({ ...options, snapshot: [] });
  document.title = 'Apartment · Home Assistant';
  follow(monitor);
} else {
  for (const [i, device] of devices.entries()) {
    device.id = String(i);
    device.color ??= white(device.temperature);
  }

  start(options);
}

function follow(monitor) {
  const status = byId('connection');
  let delay = 1000;
  let received = false;
  let timer;
  let socket;

  function offline() {
    monitor.disconnect();
    if (!received) status.textContent = 'Offline';
  }

  function connect() {
    if (Date.now() >= live.expires) return;
    if (!received) status.textContent = 'Connecting';
    const ws = new WebSocket(`ws://127.0.0.1:${live.port}/v1`);
    socket = ws;

    ws.onopen = () => ws.send(live.key);
    ws.onmessage = event => {
      if (socket !== ws) return;
      const records = JSON.parse(event.data);

      if (records === null) {
        offline();
        return;
      }

      received = true;
      delay = 1000;
      monitor.replace(records);
    };
    ws.onclose = event => {
      if (socket !== ws) return;
      offline();
      if (event.code === 1008 || event.code === 1000) return;
      timer = setTimeout(connect, delay);
      delay = Math.min(delay * 2, 15000);
    };
  }

  addEventListener('pagehide', () => {
    clearTimeout(timer);
    socket?.close();
    socket = null;
    offline();
  });
  addEventListener('pageshow', event => {
    if (event.persisted) connect();
  });
  offline();
  connect();
}
