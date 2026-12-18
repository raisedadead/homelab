import { diorama } from './diorama.js';
import { start } from './controls.js';
import { white, hex } from '../shared/light-color.js';

const roomNames = { living: 'Living room', bedroom: 'Bedroom', kitchen: 'Kitchen', office: 'Office' };

// Fictional names, coordinates and states. No entity registry or credentials in the client.
function light(id, room, name, icon, initial, anchor, whiteOnly = false) {
  return { id, room, name, icon, anchor, whiteOnly, on: initial > 0, level: initial || 65,
    temperature: 23, color: white(23), white: true };
}

function speaker(id, room, anchor) {
  return { id, room, name: 'Speaker', icon: 'speaker', audio: true, on: false, muted: false, level: 35, anchor };
}

const devices = [
  light('pendant', 'living', 'Pendant', 'pendant', 75),
  light('floor', 'living', 'Floor lamp', 'lamp', 48),
  light('corner', 'living', 'Wall light', 'bulb', 0, [0.17, 1.58, 3.15]),
  speaker('music', 'living', [0.37, 0.7, 1.96]),
  light('bedside', 'bedroom', 'Bedside lamp', 'lamp', 38),
  light('reading', 'bedroom', 'Reading light', 'bulb', 0, [3.1, 1.28, 0.16], true),
  light('bedroom-main', 'bedroom', 'Ceiling light', 'pendant', 0, [2.7, 2.32, 2.45]),
  light('island', 'kitchen', 'Island', 'pendant', 70),
  light('worktop', 'kitchen', 'Counter light', 'bulb', 0, [1.78, 2.32, 0.6], true),
  light('desk', 'office', 'Desk lamp', 'lamp', 0),
  light('books', 'office', 'Bookshelf', 'bulb', 0, [1.25, 1.98, 0.57]),
  light('study', 'office', 'Ceiling light', 'pendant', 0, [2.8, 2.32, 2.66]),
  speaker('study-music', 'office', [1.97, 0.884, 0.68]),
];

// Separate opt-in entry for replaying ordered synthetic readings, with no command handlers.
export let monitor;

if (new URLSearchParams(location.search).has('monitor')) {
  const snapshot = devices.map(({ id, audio, on, level, muted }) => audio
    ? { id, availability: 'available', playback: on ? 'playing' : 'paused', volume: level, muted }
    : { id, availability: 'available', on, brightness: level, kelvin: 2700 });

  monitor = start({ roomNames, devices, snapshot, createModel: diorama });
} else {
  await simulate().catch(error => {
    document.getElementById('error').textContent = `Could not start the apartment: ${error.message}`;
    document.getElementById('error').hidden = false;
    throw error;
  });
}

async function simulate() {
  const lights = devices.filter(d => !d.audio);
  const response = await fetch('./card.json');

  if (!response.ok) throw new Error(`card.json: HTTP ${response.status}`);
  const config = await response.json();

  const presets = config.presets.map(({ name, tap_action: { data } }) => ({
    name, icon: name.toLowerCase(), color: hex(data.rgb_color), level: data.brightness_pct,
    temperature: Math.max(0, Math.round(65 * (data.rgb_color[2] - 73) / 182)),
  }));

  presets.push({ name: 'Off', icon: 'power', level: 0, color: '#000000' });

  for (const preset of presets) {
    preset.colors = {};

    for (const lamp of lights) {
      preset.colors[lamp.id] = lamp.whiteOnly && preset.level ? white(preset.temperature) : preset.color;
    }
  }

  start({ roomNames, devices, presets, createModel: diorama });
}
