import { lightControls } from './light-controls.js';
import { element, label } from './pages.js';
import { start } from './viewer.js';

const powerOnly = { brightness: false, white: false, color: false };

function trial(devices, indicator, render) {
  let online = false;
  let socket, state, target, pending, freshUntil, timer;
  let message = '';

  const lights = lightControls({
    capabilities: device => state && device === target ? powerOnly : null,
    pending: device => !!pending && device === target,
    available,
    send,
  });

  function detach() {
    clearTimeout(timer);
    window.removeEventListener('offline', offline);

    if (socket) {
      socket.onclose = socket.onmessage = null;
      socket.close();
    }

    socket = state = pending = undefined;
    delete indicator.dataset.control;
  }

  function stop(reason) {
    detach();
    message = reason ? `Read only · ${reason}` : 'Read only';
    label(indicator, message);
    render();
  }

  function offline() {
    stop('Offline');
  }

  // Only /v1 updates the rendered device. /control must independently agree
  // about the same light before we can act on its server-issued revision.
  function ready() {
    return state && !document.hidden && navigator.onLine && socket.readyState === WebSocket.OPEN &&
      !socket.bufferedAmount && Date.now() < freshUntil && state.record.availability === 'available' &&
      target.availability === 'available' && (target.on === true || target.on === false) && target.on === state.record.on;
  }

  function available(device) {
    return device === target && !pending && ready();
  }

  function report() {
    let control;

    if (pending) {
      control = 'pending';
      message = 'Waiting for light…';
    } else if (ready()) {
      control = 'ready';
      message = 'One light · On/off';
    } else if (target.availability !== 'available' || state.record.availability !== 'available') {
      control = 'unavailable';
      message = 'Light unavailable';
    } else {
      control = 'syncing';
      message = 'Waiting for reading…';
    }

    indicator.dataset.control = control;
    label(indicator, message);
  }

  function send(device, { on }) {
    if (!available(device) || on !== !target.on) return;
    const expires = Math.min(freshUntil, Date.now() + 4000);
    pending = { requestId: crypto.randomUUID(), id: target.id, revision: state.revision, expires, change: { on } };
    socket.send(JSON.stringify(pending));
    refresh();
  }

  function refresh() {
    clearTimeout(timer);
    const deadline = pending?.expires ?? freshUntil;
    timer = setTimeout(() => stop(pending ? 'Change timed out' : 'Control ended'), deadline - Date.now());
    report();
    render();
  }

  function observe(next) {
    const { record, revision, until } = next;
    const now = Date.now();

    if (!Number.isSafeInteger(revision) || revision < 1 || !Number.isSafeInteger(until) ||
        until <= now || until > now + 300_000 || !record ||
        (state && (record.id !== target.id || until !== state.until || revision < state.revision))) {
      return stop('Control ended');
    }

    if (!state) {
      target = devices.find(device => !device.audio && device.id === record.id);

      if (!target) return stop('Control ended');
    }

    state = next;
    freshUntil = Math.min(until, now + 25_000);
    refresh();
  }

  function receive({ data }) {
    let frame;

    try {
      frame = JSON.parse(data);
    } catch (error) {
      if (error instanceof SyntaxError) return stop('Control ended');
      throw error;
    }

    if (frame?.type === 'state') return observe(frame);

    if (frame?.type !== 'result' || !pending || frame.requestId !== pending.requestId) return stop('Control ended');

    if (frame.status === 'denied') return stop('Change denied');

    if (frame.status === 'timeout' || Date.now() >= pending.expires) return stop('Change timed out');

    if (frame.status !== 'confirmed' || state.revision <= pending.revision ||
        state.record.availability !== 'available' || state.record.on !== pending.change.on) {
      return stop('Change not confirmed');
    }

    pending = undefined;
    refresh();
  }

  return {
    // Pins remain ordinary detail links; neither pins nor rooms get actions.
    widgets: {
      row: lights.row,
      detail(node, reading, close) {
        const update = lights.detail(node, reading, close);
        const status = element('output', '');
        node.append(status);

        return device => {
          update(device);
          label(status, device === target ? message : '');
        };
      },
    },
    snapshot() {
      // Open once per fresh viewer session, never on a heartbeat or retry
      // after a command failure. There is no queue to replay after loss.
      if (!online) {
        online = true;
        message = 'Read only';

        if (location.protocol !== 'https:' || document.hidden || !navigator.onLine) return;
        socket = new WebSocket(`wss://${location.host}/control`);
        timer = setTimeout(() => stop(), 10_000);
        socket.onmessage = receive;
        socket.onclose = () => stop(pending ? 'Change not confirmed' : state && 'Control ended');
        window.addEventListener('offline', offline);
      }

      if (state) report();
    },
    disconnect() {
      online = false;
      detach();
      message = 'Offline · last known';
    },
  };
}

start(trial);
