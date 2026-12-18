import { icon } from '../shared/ui.js';
import { element, label } from './pages.js';
import { tone } from './tones.js';

const palette = [
  '#ff705e', '#ffac69', '#ffdf78', '#7ce2a5', '#4fd8d9', '#6da6ff', '#b099ff', '#ff89b3',
];

function rgb(color) {
  const value = parseInt(color.slice(1), 16);
  return [value >> 16, (value >> 8) & 255, value & 255];
}

function button(className, name, action) {
  const node = element('button', className);
  node.type = 'button';
  node.setAttribute('aria-label', name);
  // A hold or press begun while waiting must not reverse a later confirmation.
  let blockedPress = false;
  node.addEventListener('pointerdown', () => { blockedPress = node.hasAttribute('aria-disabled'); });
  node.addEventListener('keydown', event => {
    if ((event.key === 'Enter' && event.repeat) ||
        (event.key === ' ' && node.hasAttribute('aria-disabled'))) event.preventDefault();
  });
  node.addEventListener('click', event => {
    if (event.detail && blockedPress) return;

    if (node.isConnected && !node.disabled && !node.hasAttribute('aria-disabled')) action();
  });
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
  power.innerHTML = icon('power');
  return {
    power,
    update(available, pending) {
      lock(power, available, pending);
      if (device.on == null) power.removeAttribute('aria-pressed');
      else power.setAttribute('aria-pressed', device.on);
      power.setAttribute('aria-busy', pending);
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
  } else {
    field.append(caption, value, input);

    if (color) {
      value.id = 'light-colour-name';
      input.setAttribute('aria-describedby', value.id);
    } else if (key === 'kelvin') {
      field.append(element('span', 'light-warm', 'Warm'), element('span', 'light-cool', 'Cool'));
    }
  }
  parent.append(field);

  const brightness = key === 'brightness';

  function show(reading, source) {
    let text;

    if (reading == null) text = brightness ? '—' : '';
    else if (brightness) text = `${Math.round(reading)}%`;
    else text = tone(source ?? (color ? { color: reading } : { kelvin: reading }));
    label(value, text);

    if (!color) {
      const precise = reading == null ? 'Not set' : brightness ? text : `${text}, ${reading} kelvin`;
      input.setAttribute('aria-valuetext', precise);
    }

    if (brightness) input.style.setProperty('--fill', `${(input.valueAsNumber - min) / (max - min) * 100}%`);
  }

  function restore() {
    const reading = key === 'brightness' ? device.level : color ? (device.kelvin ? null : device.color) : device.kelvin;
    input.value = reading ?? (color ? device.color || '#ffffff' : key === 'kelvin' ? 4000 : min);
    show(reading, device);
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
    if (draft == null || !input.isConnected || !controls.available(device)) return;
    controls.send(device, { [key]: color ? rgb(draft) : draft });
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

  const swatches = palette.map(color => {
    const name = tone({ color });
    const swatch = button('light-swatch', name, () => {
      if (controls.available(device) && !(device.on && !device.kelvin && device.color === color)) {
        controls.send(device, { rgb: rgb(color) });
      }
    });
    swatch.title = name;
    swatch.dataset.swatch = color;
    swatch.style.setProperty('--swatch', color);
    choices.append(swatch);
    return swatch;
  });
  parent.append(choices);
  return (available, pending) => {
    updatePicker(available, pending);
    for (const swatch of swatches) {
      lock(swatch, available, pending);
      const selected = !device.kelvin && device.color === swatch.dataset.swatch;
      swatch.setAttribute('aria-pressed', selected);

      if (selected !== swatch.hasChildNodes()) swatch.innerHTML = selected ? icon('check') : '';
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
    row({ entry, row, device, group }) {
      let profile;
      const updates = [];

      return () => {
        const next = controls.capabilities(device);

        // Profile identity is stable through readings, but a grant can arrive
        // or be withdrawn while this row is visible.
        if (profile !== next) {
          if (profile) {
            const focused = entry.contains(document.activeElement);
            entry.replaceChildren(row);
            entry.classList.remove('light-row', 'light-dimmer');
            updates.length = 0;

            if (focused) row.focus({ preventScroll: true });
          }

          profile = next;

          if (!profile) return;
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

        refresh(device, updates);
      };
    },

    room(panel, heading) {
      // A live room can include lights whose capabilities haven't arrived yet.
      // Membership is fixed by the roster; eligibility is checked on every render.
      const member = controls.member ?? controls.capabilities;
      const header = element('div', 'light-header');
      let selected, lights, turnOn;

      const power = button('light-room', 'Room lights', () => {
        // Include unavailable members in the result, never in the dispatch.
        if (!power.hidden) controls.room(lights, turnOn);
      });
      power.dataset.roomPower = '';
      const caption = element('span', '');
      power.innerHTML = icon('power');
      power.append(caption);
      panel.insertBefore(header, heading);
      header.append(heading, power);
      return group => {
        if (group !== selected) {
          selected = group;
          lights = [];

          for (const { device } of group.items) {
            if (device.room !== group.items[0].device.room) {
              lights.length = 0;
              break;
            }

            if (member(device)) lights.push(device);
          }
        }

        power.hidden = lights.length < 2;

        if (power.hidden) return;

        let available = 0, lit = 0, pending = 0;

        for (const device of lights) {
          if (controls.pending(device)) pending++;
          else if (controls.available(device)) {
            available++;

            if (device.on) lit++;
          }
        }

        turnOn = !lit;
        const count = lit || available;

        const text = pending ? `${pending} pending` : !count ? 'No lights ready'
          : `Turn ${count} ${count === 1 ? 'light' : 'lights'} ${turnOn ? 'on' : 'off'}`;
        label(caption, text);
        power.setAttribute('aria-label', `${text}, ${group.name}`);
        power.setAttribute('aria-busy', pending > 0);
        lock(power, available > 0, pending > 0);
      };
    },

    detail(node, reading, close) {
      const line = element('div', 'light-status');
      reading.before(line);
      line.append(reading);
      const settings = element('div', 'light-settings');
      node.append(settings);
      let selected, profile;
      const updates = [];
      return device => {
        // Bind handlers to one device, never to a mutable current selection.
        // Reuse its controls through feed updates, including during a drag.
        const next = controls.capabilities(device);

        if (selected !== device || profile !== next) {
          if (line.contains(document.activeElement) || settings.contains(document.activeElement)) {
            close.focus({ preventScroll: true });
          }
          selected = device;
          profile = next;
          updates.length = 0;
          line.replaceChildren(reading);
          settings.replaceChildren();
          node.classList.toggle('light-detail', !!profile);
          if (!profile) return;
          const { power, update } = powerButton(device, device.name, controls);
          line.append(power);
          updates.push(update);
          if (profile.brightness) updates.push(setting(settings, device, controls, 'brightness', 'Brightness', 1, 100));

          if (profile.white) updates.push(setting(settings, device, controls, 'kelvin', 'White light', profile.min ?? 2000, profile.max ?? 6500));
          if (profile.color) updates.push(colors(settings, device, controls));
        }
        refresh(device, updates);
      };
    },
  };
}
