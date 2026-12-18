import { icon } from '../shared/ui.js';
import { layoutEditor } from './editor.js';
import { framePreview } from './frame-preview.js';
import { parseRoster } from './feed.js';
import { lightControls } from './light-controls.js';
import { element, label } from './pages.js';
import { simulation } from './simulation.js';
import { createView } from './view.js';

// This entry point is bundled only for explicitly interactive, networkless files.
const data = document.querySelector('#fixture');
const { roster, plan, readings, profiles, layout } = JSON.parse(data.textContent);
data.remove();
const config = parseRoster(roster);
if (!config || !Array.isArray(readings)) throw new Error('Invalid review');

// Seed the lighting from simulation profiles, never guessed device bindings.
const lights = config.devices.filter(d => !d.audio);
const mapped = new Set(config.plan?.pins.map(pin => pin.id));
const placed = lights.filter(d => mapped.has(d.id));
const demo = placed.find(d => profiles?.[d.id]?.color) ?? placed[0] ?? lights[0];
if (profiles) {
  const byId = new Map(readings.map(record => [record.id, record]));
  for (const [index, device] of lights.entries()) {
    const record = byId.get(device.id);
    const profile = profiles[device.id];
    record.on = device.room === demo?.room || index % 4 !== 3;
    if (!profile.brightness) delete record.brightness;
    if (profile.color && (device === demo || index % 3 === 2)) {
      record.rgb = device === demo ? [255, 155, 71] : [98, 173, 255];
      delete record.kelvin;
    } else if (profile.white) record.kelvin = index % 2 ? 3100 : 5400;
    else delete record.kelvin;
  }
}

const indicator = document.querySelector('#connection');
const cardStatus = element('span', 'scenario-message');
let render;
function refresh() {
  const { online, message } = controls;
  indicator.dataset.state = online ? 'preview' : 'stale';
  indicator.toggleAttribute('data-feedback', !!message);
  const feedback = `Simulated · ${message || (online ? 'Lighting' : 'Offline')}`;
  label(cardStatus, feedback);
  render?.();
}
const controls = simulation(config.devices, readings, refresh, profiles ?? undefined);
const scenarios = element('label', 'scenarios');
scenarios.innerHTML = icon('settings');

scenarios.append(cardStatus);

const editor = layoutEditor(roster, plan, layout, mount);

indicator.replaceChildren(scenarios, editor.trigger);
const select = element('select', '');
select.setAttribute('aria-label', 'Simulate a change');
scenarios.append(select);
for (const [value, name] of Object.entries({
  '': 'Simulation', external: 'External switch', unavailable: 'Light unavailable',
  deny: 'Deny next change', timeout: 'Timeout next change', offline: 'Disconnect', recover: 'Reconnect and clear errors',
})) select.add(new Option(name, value));
select.options[0].disabled = true;
let subject;
select.onchange = () => {
  const targeted = select.value === 'external' || select.value === 'unavailable';
  controls.scenario(select.value, targeted ? subject : undefined);
  select.value = '';
};
const widgets = {
  ...lightControls(controls),
  frame: framePreview(),
  moveScenarios(card) {
    if (card) {
      cardStatus.setAttribute('role', 'status');
      card.append(scenarios);
    } else {
      cardStatus.removeAttribute('role');
      indicator.prepend(scenarios);
    }
  },
  start: 'home',
  cancel() { controls.cancel(); },
  select(target) {
    editor.close();
    editor.trigger.hidden = target.path !== 'home';
    if (target.view === 'device') subject = target.device.audio ? null : target.device;
    else if (target.view === 'plan') subject = target.items.find(item => !item.device.audio)?.device;
    else subject = demo;
    for (const option of select.options) {
      if (option.value === 'external' || option.value === 'unavailable') option.disabled = !subject;
    }
  },
  toggle(device) {
    if (controls.available(device)) controls.send(device, { on: !device.on });
  },
  pin(marker, device) {
    marker.setAttribute('aria-busy', String(controls.pending(device)));
    marker.setAttribute('aria-disabled', String(!controls.available(device)));
    marker.setAttribute('aria-pressed', String(device.on === true));
  },
};

// The simulation owns device identity and readings. Rebuild only the view,
// keeping its controls, the scenario picker and the single Frame menu alive.
const byId = new Map(config.devices.map(device => [device.id, device]));

function mount({ rooms, devices, pins }) {
  if (render) {
    render.destroy();
    history.replaceState(null, '', '#home');
  }

  const ordered = devices.map(({ id, name, icon }) => Object.assign(byId.get(id), { name, icon }));
  // Match package ordering so overlapping targets have the same priority
  // immediately after a move, after reload, and in a rebuilt preview.
  const spots = new Map(pins.map(pin => [pin.id, pin]));
  const drawing = pins.length ? { pins: ordered.map(d => spots.get(d.id)).filter(Boolean), ...roster.plan.layers } : null;
  render = createView(document.querySelector('#stage'), { rooms, devices: ordered, plan: drawing }, plan, widgets);
  refresh();
}
document.title = 'Lighting review';

mount(editor.initial);
