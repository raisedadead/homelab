const byId = id => document.getElementById(id);
const card = byId('floorplan');
const power = byId('light-toggle');
const icons = byId('preset-icons').content;
const brightness = byId('brightness');
const color = byId('color');
const swatches = document.querySelectorAll('.swatches button');
const unavailable = state => state === 'unknown' || state === 'unavailable';
const rgb = hex => hex.match(/[\da-f]{2}/gi).map(pair => parseInt(pair, 16));

const clock = byId('clock');
const timeFormat = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
let clockTimer;

function updateTime() {
  clearTimeout(clockTimer);

  if (document.hidden) return;

  const now = new Date();

  clock.textContent = timeFormat.format(now);
  clockTimer = setTimeout(updateTime, 60000 - now.getTime() % 60000);
}

document.addEventListener('visibilitychange', updateTime);

updateTime();

// The HA frontend normally supplies this element.
customElements.define('ha-icon', class extends HTMLElement {
  connectedCallback() {
    const icon = this.getAttribute('icon') === 'mdi:lightbulb' ? icons.getElementById('lightbulb') : document.querySelector('.thermometer');

    this.replaceChildren(icon.cloneNode(true));
  }
});

function presetControls(presets, callService) {
  return presets.map(({ name, icon, tap_action: action }) => {
    const button = document.createElement('button');
    const [domain, service] = action.perform_action.split('.');
    const { brightness_pct, rgb_color } = action.data;
    const attributes = { brightness: Math.round(brightness_pct * 255 / 100), rgb_color };

    button.type = 'button';
    button.append(icons.getElementById(icon.slice(4)).cloneNode(true), name);
    button.onclick = () => callService(domain, service, { ...action.target, ...attributes });
    byId('presets').append(button);

    return { button, attributes };
  });
}

function showLight({ state, attributes }, presets) {
  const offline = unavailable(state);

  power.disabled = offline;
  byId('settings').disabled = offline;
  byId('light-state').textContent = offline ? state : '';

  if (offline) power.removeAttribute('aria-pressed');
  else power.setAttribute('aria-pressed', state === 'on');

  for (const preset of presets) {
    const active = state === 'on' && attributes.brightness === preset.attributes.brightness &&
      attributes.rgb_color.every((value, i) => value === preset.attributes.rgb_color[i]);

    preset.button.setAttribute('aria-current', String(active));
  }

  const percent = Math.round(attributes.brightness * 100 / 255);
  const label = offline ? '—' : `${percent}%`;

  brightness.value = percent;
  brightness.style.setProperty('--progress', `${(percent - 1) * 100 / 99}%`);
  byId('brightness-label').value = label;
  brightness.setAttribute('aria-valuetext', label);

  color.value = '#' + attributes.rgb_color.map(channel => channel.toString(16).padStart(2, '0')).join('');

  power.style.setProperty('--lamp', color.value);
  power.style.setProperty('--level', state === 'on' ? attributes.brightness / 255 : 0);

  let custom = !offline;

  for (const swatch of swatches) {
    const selected = !offline && swatch.value === color.value;

    swatch.setAttribute('aria-pressed', selected);

    if (selected) custom = false;
  }

  color.parentElement.classList.toggle('selected', custom);
  color.parentElement.style.setProperty('--swatch', color.value);
}

function showTemperature({ state, attributes }) {
  byId('temperature').value = unavailable(state) ? state : `${state}${attributes.unit_of_measurement}`;
}

function showTheme({ state }) {
  const day = state === 'above_horizon';

  document.body.dataset.theme = day ? 'day' : 'amber';
  byId('day').setAttribute('aria-pressed', day);
  byId('amber').setAttribute('aria-pressed', !day);

  // v2.12.4 samples the HA background once. Reuse its viewer and camera on theme changes.
  const viewer = card._modelViewer;

  if (viewer) {
    viewer.scene.background.set(getComputedStyle(card).getPropertyValue('--card-background-color').trim());
    viewer.requestRender();
  }
}

function mount({ card: config, presets }) {
  const { entity: light, name } = config.markers.find(marker => marker.entity.startsWith('light.'));
  const { entity: sensor } = config.markers.find(marker => marker.entity.startsWith('sensor.'));
  const sun = config.ambient_darkness.entity;

  const states = {
    [light]: {
      entity_id: light, state: 'on',
      attributes: {
        friendly_name: name, supported_color_modes: ['rgb'], color_mode: 'rgb',
        brightness: 191, rgb_color: rgb(swatches[0].value),
      },
    },
    [sensor]: {
      entity_id: sensor, state: '22.5',
      attributes: { friendly_name: 'Temperature', device_class: 'temperature', unit_of_measurement: '°C' },
    },
    [sun]: { entity_id: sun, state: 'below_horizon', attributes: {} },
  };

  const controls = presetControls(presets, callService);
  const render = { [light]: value => showLight(value, controls), [sensor]: showTemperature, [sun]: showTheme };

  document.querySelector('h1').textContent = config.brightness_zones[0].name;
  byId('pendant-title').textContent = name;

  // Marker actions, the side panel and simulated external updates share one state path.
  function setState(entity, state, attributes = {}) {
    if (!Object.hasOwn(states, entity)) throw new Error(`No mock entity: ${entity}`);

    states[entity] = {
      entity_id: entity, state: String(state), attributes: { ...states[entity].attributes, ...attributes },
    };
    render[entity](states[entity]);

    // The card replaces the marker buttons on each update. Preserve keyboard focus.
    const focused = card.shadowRoot.activeElement?.dataset.entity;

    card.hass = mockHass;

    if (focused) {
      card.shadowRoot.querySelector(`[data-entity="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
    }
  }

  function callService(domain, service, { entity_id, ...data }) {
    if (entity_id !== light || !['light', 'homeassistant'].includes(domain)) {
      throw new Error(`Unsupported mock target: ${domain}.${service} for ${entity_id}`);
    }

    const current = states[light].state;

    if (unavailable(current)) return;

    switch (service) {
      case 'toggle': return setState(light, current === 'on' ? 'off' : 'on');
      case 'turn_off': return setState(light, 'off');
      case 'turn_on': return setState(light, 'on', data);
      default: throw new Error(`Unsupported mock action: ${domain}.${service}`);
    }
  }

  const mockHass = { user: { is_admin: false }, states, setState, callService };

  card.setConfig(config);
  card.shadowRoot.append(document.querySelector('link[rel="stylesheet"]').cloneNode());
  card.hass = mockHass;

  for (const entity of Object.keys(states)) render[entity](states[entity]);

  // The user can switch to daylight while the GLB is still loading.
  const ready = new MutationObserver(() => {
    ready.disconnect();
    showTheme(states[sun]);
  });

  ready.observe(card.shadowRoot.querySelector('[data-model-status]'), {
    attributes: true, attributeFilter: ['hidden'],
  });

  card.addEventListener('hass-more-info', event => {
    const panel = byId(event.detail.entityId === light ? 'pendant' : 'sensor');

    panel.focus();
    panel.scrollIntoView({ block: 'nearest' });
  });

  // The card opens details on pointerup. The following synthetic mouse press
  // would move focus back to the marker before the reading can be seen.
  card.shadowRoot.addEventListener('mousedown', event => {
    if (event.target.closest('.model-marker') && document.activeElement.matches('#sensor, #pendant')) {
      event.preventDefault();
    }
  });

  byId('amber').onclick = () => setState(sun, 'below_horizon');
  byId('day').onclick = () => setState(sun, 'above_horizon');
  power.onclick = () => callService('light', 'toggle', { entity_id: light });
  brightness.oninput = () => callService('light', 'turn_on', {
    entity_id: light, brightness: Math.round(brightness.valueAsNumber * 255 / 100),
  });

  const changeColor = hex => callService('light', 'turn_on', { entity_id: light, rgb_color: rgb(hex) });

  color.oninput = () => changeColor(color.value);

  for (const swatch of swatches) {
    swatch.style.setProperty('--swatch', swatch.value);
    swatch.onclick = () => changeColor(swatch.value);
  }

  window.mockHass = mockHass;
}

try {
  const [, response] = await Promise.all([
    import('./Home-Assistant-3D-Floorplan.js'),
    fetch('./card.json'),
  ]);

  if (!response.ok) throw new Error(`card.json: HTTP ${response.status}`);

  mount(await response.json());
} catch (error) {
  byId('error').textContent = `Could not start the local preview: ${error.message}`;
  byId('error').hidden = false;

  throw error;
}
