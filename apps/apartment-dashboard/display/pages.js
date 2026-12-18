import { symbol as icon } from './symbols.js';
import { tone } from './tones.js';
import { lake } from '../shared/lake.js';
import { illumination } from './illumination.js';

export function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

export function label(node, value) {
  if (node.textContent !== value) node.textContent = value;
}

export function link(path, className, symbol, text) {
  const anchor = element('a', className);
  anchor.href = '#' + path;
  if (symbol) anchor.innerHTML = icon(symbol);
  if (text) anchor.append(element('span', '', text));
  return anchor;
}

function state(device) {
  if (device.availability !== 'available') return device.availability === 'unavailable' ? 'Unavailable' : 'Unknown';
  if (device.audio) {
    const { playback } = device;
    return playback ? playback[0].toUpperCase() + playback.slice(1) : 'Playback unknown';
  }
  return device.on == null ? 'Unknown' : device.on ? 'On' : 'Off';
}

function percent(level) {
  return level == null ? 'Unknown' : `${level}%`;
}

function mute(muted) {
  return muted == null ? 'Mute unknown' : muted ? 'Muted' : 'Unmuted';
}

function fixture(device) {
  return device.audio ? 'speaker' : device.icon || 'bulb';
}

function reading(device, showLevel = true) {
  const text = state(device);
  if (device.availability !== 'available') return text;

  if (device.audio) return [text, device.level == null ? '' : `Volume ${percent(device.level)}`,
    device.muted ? 'Muted' : ''].filter(Boolean).join(' · ');
  if (!device.on) return text;
  const color = tone(device);
  return text + (!showLevel || device.level == null ? '' : ` · ${percent(device.level)}`) + (color ? ` · ${color}` : '');
}

function summary(items) {
  if (!items.length) return 'No devices';
  let lights = 0, playing = 0, off = 0, unknown = 0, unavailable = 0;
  for (const { device } of items) {
    if (device.availability === 'unavailable') unavailable++;
    else if (device.availability !== 'available' || device.on == null) unknown++;
    else if (device.audio) playing += Number(device.on);
    else if (device.on) lights++;
    else off++;
  }
  const parts = [];

  if (lights) parts.push(lights === 1 ? '1 light on' : `${lights} lights on`);
  else if (off) parts.push(off === 1 ? 'Light off' : 'Lights off');

  if (playing) parts.push('Playing');
  if (unavailable) parts.push(`${unavailable} unavailable`);
  if (unknown) parts.push(`${unknown} unknown`);
  return parts.join(' · ') || 'Not playing';
}

function paint(node, device) {
  const lit = device.availability === 'available' && device.on === true;
  node.classList.toggle('lit', lit);
  node.classList.toggle('uncertain', device.availability !== 'available' || device.on == null);
  node.dataset.state = device.availability === 'unavailable' ? 'unavailable'
    : device.on == null ? 'unknown' : lit ? 'on' : 'off';
  if (lit && !device.audio) {
    node.style.setProperty('--light', device.color || '#fff0cf');
    node.style.setProperty('--power', (device.level ?? 100) / 100);
  } else {
    node.style.removeProperty('--light');
    node.style.removeProperty('--power');
  }
}

function floorPlan(plan, routes, groups, planUrl, signal, widgets) {
  const frame = element('div', 'map');
  const art = element('div', 'drawing');
  const image = new Image();
  image.alt = 'Floor plan';
  art.append(image);
  frame.append(art);
  frame.hidden = true;
  const light = illumination(art, groups, plan);
  const markers = plan.pins.map(({ id, x, y }) => {
    const item = routes.get(`device/${id}`);
    const pool = light.source({ x, y }, item.device.room);
    const marker = widgets?.toggle ? element('button', 'pin') : link(item.path, 'pin', fixture(item.device));

    if (widgets?.toggle) {
      marker.innerHTML = icon(fixture(item.device));
      marker.onclick = () => {
        if (item.group !== selected) {
          item.group.open(marker);
          marker.focus({ preventScroll: true });
        }
        widgets.toggle(item.device);
      };
    }
    marker.dataset.pin = id;
    const spot = element('div', 'spot');
    spot.style.left = `${x * 100}%`;
    spot.style.top = `${y * 100}%`;
    spot.append(marker);
    art.append(spot);
    return { x, y, marker, pool, item };
  });

  // Never move a pin to invent separation. Give the current room first choice
  // of 48px targets; the light layer and every list entry remain independent.
  let selected, width, height;
  function fit() {
    if (!width || !height) return;
    const placed = [];
    for (const priority of [true, false]) {
      for (const pin of markers) {
        if ((pin.item.group === selected) !== priority) continue;

        const overlaps = placed.some(other => Math.abs(other.x - pin.x) * width < 48 &&
          Math.abs(other.y - pin.y) * height < 48);
        if (!overlaps) placed.push(pin);
        else if (document.activeElement === pin.marker) frame.closest('.page')?.focus({ preventScroll: true });
        pin.marker.hidden = overlaps;
      }
    }
  }
  const observer = new ResizeObserver(([{ contentRect }]) => {
    width = contentRect.width;
    height = contentRect.height;
    fit();
  });
  signal.addEventListener('abort', () => observer.disconnect(), { once: true });
  image.addEventListener('load', () => {
    // Size the overlay to the contained image, excluding letterboxing.
    art.style.setProperty('--ratio', image.naturalWidth / image.naturalHeight);
    frame.hidden = false;
    observer.observe(art);
  }, { signal });
  image.src = planUrl;
  return {
    frame,
    select(group) {
      selected = group;
      light.select(group);
      for (const { marker, item } of markers) marker.classList.toggle('selected', item.group === selected);
      fit();
    },
    render() {
      for (const { marker, pool, item: { device, group } } of markers) {
        widgets?.pin?.(marker, device);
        const text = `${group.name} · ${device.name} · ${reading(device)}`;
        if (marker.title === text) continue;
        marker.title = text;
        marker.setAttribute('aria-label', text);
        paint(marker, device);
        paint(pool, device);
      }
    },
  };
}

function deviceCard(widgets) {
  const node = element('dialog', 'detail');
  node.setAttribute('aria-labelledby', 'device-title');
  node.setAttribute('closedby', 'any');
  const header = element('header', 'card-header');
  const close = element('button', 'close-card');
  close.innerHTML = icon('close');
  close.setAttribute('aria-label', 'Close');
  // Cross-origin frames cannot autofocus. The view handles in-frame interaction.
  close.autofocus = self === top;
  close.onclick = () => node.close();
  const location = element('p', 'location');
  const title = element('h2', '');
  title.id = 'device-title';
  const symbol = element('div', 'symbol');
  const status = element('p', 'reading');
  const metrics = element('dl', 'metrics');
  const levelName = element('dt', '');
  const level = element('dd', '');
  const modeName = element('dt', '');
  const mode = element('dd', '');
  metrics.append(levelName, level, modeName, mode);
  const names = element('div', 'card-names');
  names.append(location, title);
  header.append(symbol, names, close);
  node.append(header, status, metrics);
  const controls = widgets?.detail?.(node, status, close);
  const details = element('details', 'technical');
  const disclosure = element('summary', '', 'Details');
  disclosure.insertAdjacentHTML('afterbegin', icon('next'));
  const precise = element('p', '');
  details.append(disclosure, precise);
  node.append(details);
  return {
    node,
    select({ device, group }) {
      details.open = false;
      location.textContent = group.name;
      title.textContent = device.name;
      symbol.innerHTML = icon(fixture(device));
      levelName.textContent = device.audio ? 'Volume' : 'Brightness';
    },
    render(device) {
      paint(symbol, device);
      controls?.(device);
      label(status, state(device));
      const available = device.availability === 'available';
      const lit = available && !device.audio && device.on;
      details.hidden = !lit || !(device.kelvin || device.color);

      if (!details.hidden) {
        label(precise, device.kelvin ? `Temperature · ${device.kelvin} K` : `Colour · ${device.color.toUpperCase()}`);
      }

      level.hidden = levelName.hidden = device.audio ? !available : !lit || device.level == null;
      mode.hidden = modeName.hidden = device.audio ? !available : details.hidden;
      metrics.hidden = level.hidden && mode.hidden;
      if (!level.hidden) label(level, percent(device.level));
      if (!mode.hidden) {
        label(modeName, device.audio ? 'Sound' : device.kelvin ? 'White light' : 'Colour');
        label(mode, device.audio ? mute(device.muted) : tone(device));
        mode.classList.toggle('swatch', !device.audio);
        if (!device.audio) mode.style.setProperty('--light', device.color);
      }
    },
  };
}

function deviceRow(device, group, detail) {
  const path = `device/${device.id}`;
  const row = link(path, 'row', fixture(device));
  row.setAttribute('aria-haspopup', 'dialog');
  row.dataset.device = device.id;
  const value = element('span', 'value');
  row.append(element('strong', '', device.name), value);
  row.insertAdjacentHTML('beforeend', icon('next'));
  const entry = element('li', '');
  entry.append(row);
  return { view: 'device', path, node: detail, name: device.name, device, group, entry, row, value };
}

function renderRows(group) {
  for (const { device, value, row, entry, controls } of group.items) {
    controls?.();
    label(value, reading(device, !entry.classList.contains('light-dimmer')));
    paint(row, device);
  }
}

export function createPages({ rooms, devices, plan }, planUrl, signal, widgets, navigate) {
  const overview = element('section', 'daylight');
  overview.innerHTML = `<header>${lake}<div class="sky">
    <h1 class="visually-hidden">Clock</h1><div class="tools"><p></p></div><time></time>
    </div></header>`;
  const home = element('nav', 'home');
  home.setAttribute('aria-label', 'Your rooms');
  const grid = element('div', 'rooms');
  home.append(grid);
  overview.append(home);

  const atlas = element('section', 'atlas');
  const choices = element('nav', 'choices');
  choices.setAttribute('aria-label', 'Choose a room');
  const panel = element('section', 'panel');
  const heading = element('h1', '');
  const count = element('p', 'summary');
  const list = element('ul', 'list');
  panel.append(heading, count, list);
  const roomControls = widgets?.room?.(panel, heading);
  const catalog = element('section', 'catalog');
  const sections = element('div', 'sections');
  catalog.append(element('h1', '', 'Devices'), sections);
  const detail = deviceCard(widgets);
  const routes = new Map();
  routes.set('overview', { path: 'overview', view: 'overview', node: overview, name: 'Clock' });
  routes.set('devices', { path: 'devices', view: 'devices', node: catalog, name: 'Devices' });
  const directory = { path: 'home', view: 'plan', node: atlas, name: 'Home', items: [] };
  routes.set(directory.path, directory);
  const roomIndex = element('section', 'panel directory');
  roomIndex.append(element('h1', '', 'Rooms'), choices);

  const groups = new Map();

  for (const { id, name, icon: glyph = 'room' } of rooms) {
    const path = `plan/${id}`;
    const tile = link(path, 'room', glyph);
    tile.dataset.room = id;
    tile.append(element('strong', '', name), element('span', 'value'));
    const choice = tile.cloneNode(true);
    choice.insertAdjacentHTML('beforeend', icon('next'));
    grid.append(tile);
    choices.append(choice);

    const group = {
      view: 'plan', path, node: atlas, name, id, glyph, items: [],
      glance: tile.querySelector('.value'), summary: choice.querySelector('.value'),
      open: from => navigate(group, from ?? choice),
    };
    groups.set(id, group);
    routes.set(path, group);
  }
  for (const device of devices) {
    const group = groups.get(device.room);
    const item = deviceRow(device, group, detail.node);
    item.controls = widgets?.row?.(item);
    group.items.push(item);
    routes.set(item.path, item);
  }
  for (const group of groups.values()) {
    if (!group.items.length) continue;
    const section = element('section', 'panel');
    const title = element('h2', '');
    const room = link(group.path, 'section-link', group.glyph, group.name);
    room.insertAdjacentHTML('beforeend', icon('next'));
    title.append(room);
    group.list = element('ul', 'list');
    section.append(title, group.list);
    sections.append(section);
  }

  const map = plan && floorPlan(plan, routes, groups, planUrl, signal, widgets);

  if (map) atlas.append(map.frame);
  atlas.append(roomIndex);
  let activePanel = roomIndex;

  return {
    routes, directory, card: detail.node,
    get panel() { return activePanel; },
    time: overview.querySelector('time'),
    date: overview.querySelector('.tools p'),
    select(target) {
      if (target.view === 'plan') {
        const all = target === directory;
        const next = all ? roomIndex : panel;

        if (activePanel !== next) activePanel.replaceWith(next);
        activePanel = next;

        if (!all) {
          panel.dataset.activeRoom = target.id;
          heading.innerHTML = icon(target.glyph);
          heading.append(element('span', '', target.name));
          list.replaceChildren(...target.items.map(item => item.entry));
        }
        map?.select(target);
      } else if (target.view === 'devices') {
        // Reparent the same links so Back restores the exact originating row.
        for (const group of groups.values()) {
          if (group.list) group.list.replaceChildren(...group.items.map(item => item.entry));
        }
      } else if (target.view === 'device') detail.select(target);
    },
    render(target) {
      switch (target.view) {
        case 'overview':
          for (const group of groups.values()) label(group.glance, summary(group.items));
          break;
        case 'plan':
          if (target === directory) {
            for (const group of groups.values()) label(group.summary, summary(group.items));
          } else {
            label(count, summary(target.items));
            renderRows(target);
            roomControls?.(target);
          }
          map?.render();
          break;
        case 'devices':
          for (const group of groups.values()) renderRows(group);
          break;
        case 'device':
          detail.render(target.device);
          break;
      }
    },
  };
}
