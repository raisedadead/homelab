import { hex, white } from './light-color.js';

const playbackStates = new Set(['playing', 'paused', 'idle', 'off']);
const boolean = value => value === true || value === false ? value : null;
const percent = value => Number.isFinite(value) && value >= 0 && value <= 100 ? value : null;
const byte = value => Number.isInteger(value) && value >= 0 && value <= 255;

function lightColor(kelvin) {
  if (kelvin === null) return null;

  // Approximate the controls' warm, neutral and cool whites at 2000, 4000 and 6500 K.
  const value = kelvin < 4000 ? (kelvin - 2000) * 65 / 2000 : 65 + (kelvin - 4000) * 35 / 2500;

  return white(Math.max(0, Math.min(100, value)));
}

export function snapshots(devices, changed) {
  const roster = new Map();
  let connected = false;

  for (const device of devices) {
    const { id } = device;

    if (!id?.trim() || roster.has(id)) throw new TypeError('Expected unique device IDs');

    roster.set(id, { device, record: undefined });
  }

  function replace(records) {
    let dirty = !connected;
    let lightingChanged = false;

    for (const record of records) {
      const slot = roster.get(record?.id);

      // Any repeated ID is ambiguous, regardless of record order.
      if (slot) slot.record = slot.record === undefined ? record : null;
    }

    for (const slot of roster.values()) {
      const { device, record } = slot;
      slot.record = undefined;
      const available = record?.availability === 'available';
      const availability = available ? 'available' : record?.availability === 'unavailable' ? 'unavailable' : 'unknown';
      const audio = device.audio;
      const reading = available ? record : null;
      const playback = audio && playbackStates.has(reading?.playback) ? reading.playback : null;
      const on = audio ? (playback === null ? null : playback === 'playing') : boolean(reading?.on);
      const level = percent(audio ? reading?.volume : reading?.brightness);
      const muted = audio ? boolean(reading?.muted) : null;
      const rgb = reading?.rgb;
      const isRgb = !audio && Array.isArray(rgb) && rgb.length === 3 && byte(rgb[0]) && byte(rgb[1]) && byte(rgb[2]);
      const kelvin = !audio && !isRgb && Number.isFinite(reading?.kelvin) && reading.kelvin > 0 ? reading.kelvin : null;
      const color = isRgb ? hex(rgb) : lightColor(kelvin);

      if (device.availability === availability && device.on === on && device.level === level &&
          device.muted === muted && device.playback === playback && device.kelvin === kelvin && device.color === color) continue;

      if (!audio) {
        const before = device.on ? device.level ?? 0 : 0;
        const after = on ? level ?? 0 : 0;
        lightingChanged ||= before !== after || (after > 0 && device.color !== color);
      }

      dirty = true;
      device.availability = availability;
      device.on = on;
      device.level = level;
      device.muted = muted;
      device.playback = playback;
      device.kelvin = kelvin;
      device.color = color;
    }

    connected = true;

    if (dirty) changed({ connected, lightingChanged });
  }

  function disconnect() {
    if (!connected) return;

    connected = false;
    changed({ connected, lightingChanged: false });
  }

  return { replace, disconnect };
}
