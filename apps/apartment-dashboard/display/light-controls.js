import { icon } from '../shared/ui.js';
import { element, label } from './pages.js';

const palette = [
  ['Coral', '#ff705e'], ['Apricot', '#ffac69'], ['Honey', '#ffdf78'], ['Mint', '#7ce2a5'],
  ['Lagoon', '#4fd8d9'], ['Sky', '#6da6ff'], ['Lavender', '#b099ff'], ['Rose', '#ff89b3'],
];

function rgb(color) {
  const value = parseInt(color.slice(1), 16);
  return [value >> 16, (value >> 8) & 255, value & 255];
}

function button(className, name, action) {
  const node = element('button', className);
  node.type = 'button';
  node.setAttribute('aria-label', name);
  node.onclick = () => {
    if (node.isConnected && !node.hasAttribute('aria-disabled')) action();
  };
  return node;
}

// Keep the focused control in the tab order during a command. A lost or
// unavailable light, unlike a pending one, is not an actionable target.
function lock(node, available, pending) {
  node.disabled = !available && !pending;
  if (pending) node.setAttribute('aria-disabled', 'true');
  else node.removeAttribute('aria-disabled');
}

function powerButton(device, name, controls) {
  const power = button('light-power', `Power, ${name}`, () => {
    if (controls.available(device)) controls.send(device, { on: !device.on });
  });
  power.dataset.power = device.id;
  return {
    power,
    update(available, pending) {
      lock(power, available, pending);
      if (device.on == null) power.removeAttribute('aria-pressed');
      else power.setAttribute('aria-pressed', device.on);
      if (power.getAttribute('aria-busy') !== String(pending)) {
        power.setAttribute('aria-busy', pending);
        power.innerHTML = icon(pending ? 'more' : 'power');
      }
    },
  };
}

function setting(parent, device, controls, key, title, min, max, compact = false) {
  const color = key === 'rgb';
  const field = element('div', `light-field light-${key}`);
  const caption = element('label', '', title);
  const value = element('span', 'light-value');
  const input = element('input', color ? 'light-picker' : 'light-range');
  input.type = color ? 'color' : 'range';
  input.dataset.setting = key;
  caption.htmlFor = input.id = compact ? `brightness-${device.id}` : `light-${key}`;
  if (!color) {
    input.min = min;
    input.max = max;
  }
  if (compact) {
    caption.className = 'visually-hidden';
    field.innerHTML = icon('sun');
    field.append(caption, input, value);
  } else field.append(caption, value, input);
  parent.append(field);

  function show(reading) {
    const text = reading == null ? '—' : color ? reading : key === 'kelvin' ? `${reading} K` : `${Math.round(reading)}%`;
    label(value, text);
    if (!color) input.setAttribute('aria-valuetext', reading == null ? 'Not set' : text);
    if (key === 'brightness') input.style.setProperty('--fill', `${(input.valueAsNumber - min) / (max - min) * 100}%`);
  }

  function restore() {
    const reading = key === 'brightness' ? device.level : color ? (device.kelvin ? null : device.color) : device.kelvin;
    input.value = reading ?? (color ? device.color || '#ffffff' : key === 'kelvin' ? 4000 : min);
    show(reading);
  }

  // Input previews stay local. Only a native commit (release, keyboard step,
  // or accepted colour) can send a command. Confirmation comes from the feed.
  let draft;
  input.onclick = event => {
    if (!controls.available(device)) event.preventDefault();
  };
  input.oninput = () => {
    if (!controls.available(device)) {
      if (draft != null) input.value = draft;
      else restore();
      return;
    }
    draft = color ? input.value : input.valueAsNumber;
    show(draft);
  };
  input.onpointercancel = () => {
    draft = null;
    restore();
  };
  input.onchange = () => {
    if (!input.isConnected || !controls.available(device)) return;
    controls.send(device, { [key]: color ? rgb(input.value) : input.valueAsNumber });
  };
  return (available, pending) => {
    lock(input, available, pending);
    if (draft != null && (pending || (available && input.matches(':active')))) return;
    draft = null;
    restore();
  };
}

function colors(parent, device, controls) {
  const updatePicker = setting(parent, device, controls, 'rgb', 'Colour');
  const choices = element('div', 'light-palette');
  const swatches = palette.map(([name, color]) => {
    const swatch = button('light-swatch', name, () => {
      if (controls.available(device)) controls.send(device, { rgb: rgb(color) });
    });
    swatch.title = name;
    swatch.dataset.swatch = color;
    swatch.style.setProperty('--swatch', color);
    swatch.innerHTML = icon('check');
    choices.append(swatch);
    return swatch;
  });
  parent.append(choices);
  return (available, pending) => {
    updatePicker(available, pending);
    for (const swatch of swatches) {
      lock(swatch, available, pending);
      swatch.setAttribute('aria-pressed', !device.kelvin && device.color === swatch.dataset.swatch);
    }
  };
}

export function lightControls(controls) {
  function refresh(device, updates) {
    if (!updates.length) return;
    const available = controls.available(device);
    const pending = controls.pending(device);
    for (const update of updates) update(available, pending);
  }

  return {
    row({ entry, device, group }) {
      const profile = controls.capabilities(device);
      const updates = [];
      if (profile) {
        const name = `${device.name}, ${group.name}`;
        const { power, update } = powerButton(device, name, controls);
        entry.classList.add('light-row');
        entry.append(power);
        updates.push(update);
        if (profile.brightness) {
          entry.classList.add('light-dimmer');
          updates.push(setting(entry, device, controls, 'brightness', `Brightness, ${name}`, 1, 100, true));
        }
      }
      return () => refresh(device, updates);
    },

    room(panel, heading) {
      const header = element('div', 'light-header');
      let selected, lights, turnOn;
      const power = button('light-room', 'Room lights', () => controls.room(lights, turnOn));
      power.dataset.roomPower = '';
      power.innerHTML = icon('power');
      const action = element('span', '');
      power.append(action);
      panel.insertBefore(header, heading);
      header.append(heading, power);
      return group => {
        if (group !== selected) {
          selected = group;
          lights = group.items.map(item => item.device).filter(device => controls.capabilities(device));
          power.hidden = !lights.length;
        }
        if (!lights.length) return;
        let available = false, pending = false;
        turnOn = true;
        for (const device of lights) {
          if (controls.pending(device)) pending = true;
          else if (controls.available(device)) {
            available = true;
            if (device.on) turnOn = false;
          }
        }
        const text = pending ? 'Updating' : !available ? 'Power' : turnOn ? 'All on' : 'All off';
        label(action, text);
        power.setAttribute('aria-label', `${text}, ${group.name} lights`);
        power.setAttribute('aria-busy', pending);
        lock(power, available, pending);
      };
    },

    detail(node) {
      const reading = node.querySelector('.reading');
      const line = element('div', 'light-status');
      reading.before(line);
      line.append(reading);
      const settings = element('div', 'light-settings');
      node.append(settings);
      let selected;
      const updates = [];
      return device => {
        // Bind handlers to one device, never to a mutable current selection.
        // Reuse its controls through feed updates, including during a drag.
        if (selected !== device) {
          selected = device;
          updates.length = 0;
          line.replaceChildren(reading);
          settings.replaceChildren();
          const profile = controls.capabilities(device);
          node.classList.toggle('light-detail', !!profile);
          if (!profile) return;
          const { power, update } = powerButton(device, device.name, controls);
          line.append(power);
          updates.push(update);
          if (profile.brightness) updates.push(setting(settings, device, controls, 'brightness', 'Brightness', 1, 100));
          if (profile.white) updates.push(setting(settings, device, controls, 'kelvin', 'White temperature', profile.min ?? 2000, profile.max ?? 6500));
          if (profile.color) updates.push(colors(settings, device, controls));
        }
        refresh(device, updates);
      };
    },
  };
}
