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
  // Pointer clicks and Space activate on release. Invalidate a held press
  // even if the displayed action changes back before release.
  const blocked = () => node.disabled || node.hasAttribute('aria-disabled');
  let pointerReady = false, spaceReady = false;
  function cancel() {
    pointerReady = spaceReady = false;
  }
  node.addEventListener('pointerdown', event => {
    pointerReady = event.isPrimary && event.button === 0 && !blocked();
  });
  node.addEventListener('pointercancel', cancel);
  node.addEventListener('blur', cancel);
  node.addEventListener('keydown', event => {
    if (event.key === 'Enter' && event.repeat) event.preventDefault();
    if (event.key === ' ' && !event.repeat) spaceReady = !blocked();
  });
  node.addEventListener('keyup', event => {
    if (event.key !== ' ') return;
    if (!spaceReady) event.preventDefault();
    spaceReady = false;
  });
  node.addEventListener('click', event => {
    if (event.detail && !pointerReady) return;
    pointerReady = false;
    if (node.isConnected && !blocked()) action();
  });
  return { node, cancel };
}

// Keep the focused control in the tab order during a command. A lost or
// unavailable light, unlike a pending one, is not an actionable target.
function lock(node, available, pending) {
  node.disabled = !available && !pending;
  if (pending) node.setAttribute('aria-disabled', 'true');
  else node.removeAttribute('aria-disabled');
}

function updatePower(power, available, pending) {
  lock(power, available, pending);
  if (power.getAttribute('aria-busy') === String(pending)) return;

  power.setAttribute('aria-busy', pending);
  power.querySelector('svg')?.remove();
  power.insertAdjacentHTML('afterbegin', icon(pending ? 'clock' : 'power'));
}

function powerButton(device, name, controls) {
  let on;
  const { node: power, cancel } = button('light-power', `Power, ${name}`, () => {
    if (device.on === on && controls.available(device)) controls.send(device, { on: !on });
  });
  power.dataset.power = device.id;
  return {
    power,
    update(available, pending) {
      if (!available || pending || device.on !== on) cancel();
      on = device.on;
      updatePower(power, available, pending);
      if (on == null) power.removeAttribute('aria-pressed');
      else power.setAttribute('aria-pressed', on);
    },
  };
}

function needsPower(device, controls) {
  return controls.requiresPower && device.on !== true;
}

function setting(parent, device, controls, key, title, min, max, compact = false) {
  const color = key === 'rgb';
  const brightness = key === 'brightness';
  const field = element('div', `light-field light-${key}`);
  const caption = element('label', '', title);
  const value = brightness ? element('span', 'light-value') : null;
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
    field.append(caption);
    if (value) field.append(value);
    field.append(input);
  }
  parent.append(field);

  function show(reading) {
    if (color) return;

    // Native ranges always have a value, even when the light reports no
    // temperature in RGB mode. Don't present that starting point as a reading.
    input.classList.toggle('light-unset', reading == null);
    const text = reading == null ? 'Not set' : brightness ? `${Math.round(reading)}%` : `${reading} kelvin`;
    input.setAttribute('aria-valuetext', text);
    if (brightness) {
      label(value, reading == null ? '—' : text);
      input.style.setProperty('--fill', `${(input.valueAsNumber - min) / (max - min) * 100}%`);
    }
  }

  function restore() {
    const off = needsPower(device, controls);
    if (color) {
      input.value = (!off && device.color) || '#ffffff';
      return;
    }

    const reading = off ? null : brightness ? device.level : device.kelvin;
    input.value = reading ?? (brightness ? min : 4000);
    show(reading);
  }

  // Input previews stay local. Only a native commit (release, keyboard step,
  // or accepted colour) can send a command. Confirmation comes from the feed.
  let draft, edited = false, drag = null;
  if (!color) {
    input.onpointerdown = event => {
      drag = !needsPower(device, controls) && controls.available(device);
      if (!drag) {
        edited = false;
        event.preventDefault();
        // Keep the release even if the pointer leaves the waiting range.
        input.setPointerCapture(event.pointerId);
      }
    };
    input.onpointerup = input.onlostpointercapture = () => { drag = null; };
  }
  input.onclick = event => {
    if (needsPower(device, controls) || !controls.available(device)) event.preventDefault();
  };
  input.oninput = () => {
    if (needsPower(device, controls)) return reset();
    if (drag === false || !controls.available(device)) {
      if (draft != null) input.value = draft;
      else restore();
      return;
    }
    draft = color ? input.value : input.valueAsNumber;
    edited = true;
    show(draft);
  };
  function reset() {
    edited = false;
    draft = null;
    restore();
  }
  input.onpointercancel = () => {
    if (drag !== false) reset();
    drag = null;
  };
  input.onchange = () => {
    if (needsPower(device, controls)) return reset();
    if (!edited || drag === false || !input.isConnected || !controls.available(device)) return;
    edited = false;
    controls.send(device, { [key]: color ? rgb(draft) : draft });
  };
  return (available, pending) => {
    const off = needsPower(device, controls);
    if (drag && (off || !available || pending)) {
      drag = false;
      edited = false;
    }
    field.classList.toggle('light-inactive', !!off);
    lock(input, !off && available, !off && pending);
    if (brightness) {
      const lit = device.availability === 'available' && device.on === true;
      if (lit && device.color) input.style.setProperty('--light', device.color);
      else input.style.removeProperty('--light');
    }
    if (!off && draft != null && (pending || (edited && available && input.matches(':active')))) return;
    reset();
  };
}

function colors(parent, device, controls) {
  const updatePicker = setting(parent, device, controls, 'rgb', 'Colour');
  const choices = element('div', 'light-palette');

  const swatches = palette.map(color => {
    const { node: swatch } = button('light-swatch', tone({ color }), () => {
      if (!needsPower(device, controls) && controls.available(device) && !(device.on && !device.kelvin && device.color === color)) {
        controls.send(device, { rgb: rgb(color) });
      }
    });
    swatch.dataset.swatch = color;
    swatch.style.setProperty('--swatch', color);
    choices.append(swatch);
    return swatch;
  });
  parent.append(choices);
  return (available, pending) => {
    updatePicker(available, pending);
    const off = needsPower(device, controls);
    for (const swatch of swatches) {
      lock(swatch, !off && available, !off && pending);
      const selected = !off && !device.kelvin && device.color === swatch.dataset.swatch;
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
    row({ entry, row, name: title, device, group }) {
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

          if (!!profile !== !!next) row.lastElementChild.outerHTML = icon(next ? 'settings' : 'next');
          profile = next;

          if (!profile) return;
          const name = `${title}, ${group.name}`;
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

    room(panel) {
      // A live room can include lights whose capabilities haven't arrived yet.
      // Membership is fixed by the roster; eligibility is checked on every render.
      const member = controls.member ?? controls.capabilities;
      let selected, lights, turnOn;
      const states = [];
      function state(device) {
        if (controls.pending(device)) return 'pending';
        return controls.available(device) ? !!device.on : null;
      }

      const { node: power, cancel } = button('light-room', 'Room lights', () => {
        // Include unavailable members in the result, never in the dispatch.
        if (!power.hidden && lights.every((device, i) => state(device) === states[i])) {
          controls.room(lights, turnOn);
        }
      });
      power.dataset.roomPower = '';
      const caption = element('span', '');
      power.append(caption);
      panel.append(power);
      return group => {
        const changed = group !== selected;
        if (changed) {
          cancel();
          selected = group;
          lights = [];
          states.length = 0;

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

        let available = 0, lit = 0, pending = false;

        // Compare by roster position: two lights can swap without changing the count.
        for (let i = 0; i < lights.length; i++) {
          const device = lights[i];
          const next = state(device);
          if (states[i] !== next) cancel();
          states[i] = next;
          if (next === 'pending') pending = true;
          else if (next === null) continue;
          available++;
          if (device.on) lit++;
        }

        updatePower(power, available > 0, pending);
        // Keep the command intact while individual lights acknowledge it.
        if (pending && !changed) return;

        turnOn = !lit;
        const count = lit || available;
        const text = !count ? 'No lights available'
          : `Turn ${count} ${count === 1 ? 'light' : 'lights'} ${turnOn ? 'on' : 'off'}`;
        label(caption, text);
        power.setAttribute('aria-label', `${text}, ${group.name}`);
      };
    },

    detail(node, reading, close) {
      const header = close.parentElement;
      const settings = element('div', 'light-settings');
      node.append(settings);
      let selected, profile, toggle;
      const updates = [];
      return device => {
        // Bind handlers to one device, never to a mutable current selection.
        // Reuse its controls through feed updates, including during a drag.
        const next = controls.capabilities(device);

        if (profile || next) reading.classList.toggle('visually-hidden', !!next && device.on != null);
        if (selected !== device || profile !== next) {
          if (toggle?.power === document.activeElement || settings.contains(document.activeElement)) {
            close.focus({ preventScroll: true });
          }
          selected = device;
          profile = next;
          updates.length = 0;
          toggle?.power.remove();
          settings.replaceChildren();
          node.classList.toggle('light-detail', !!profile);
          toggle = profile ? powerButton(device, header.querySelector('h2').textContent, controls) : null;
          if (!toggle) return;
          (header.querySelector('.clock') ?? close).before(toggle.power);
          updates.push(toggle.update);
          if (profile.brightness) updates.push(setting(settings, device, controls, 'brightness', 'Brightness', 1, 100));

          if (profile.white) updates.push(setting(settings, device, controls, 'kelvin', 'White light', profile.min ?? 2000, profile.max ?? 6500));
          if (profile.color) updates.push(colors(settings, device, controls));
        }
        refresh(device, updates);
      };
    },
  };
}
