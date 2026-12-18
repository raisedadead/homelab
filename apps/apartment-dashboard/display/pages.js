import { icon } from '../shared/ui.js';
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

function tone(device) {
  return device.kelvin ? `${device.kelvin} K` : device.color;
}

function reading(device, showLevel = true) {
  const text = state(device);
  if (device.availability !== 'available') return text;
  if (device.audio) return `${text} · Volume ${percent(device.level)} · ${mute(device.muted)}`;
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
  if (lights) parts.push(`${lights} ${lights === 1 ? 'light' : 'lights'} on`);
  else if (off) parts.push(`${off} ${off === 1 ? 'light' : 'lights'} off`);
  if (playing) parts.push(`${playing} playing`);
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

function floorPlan(plan, routes, groups, strip, planUrl, planLink, signal, widgets) {
  const frame = element('div', 'map');
  const art = element('div', 'drawing');
  const image = new Image();
  image.alt = 'Floor plan';
  art.append(image);
  frame.append(art);
  frame.hidden = planLink.hidden = true;
  const light = illumination(art, strip, groups, plan);
  const markers = plan.pins.map(({ id, x, y }) => {
    const item = routes.get(`device/${id}`);
    const pool = light.source({ x, y }, item.device.room);
    const marker = widgets ? element('button', 'pin') : link(item.path, 'pin', 'bulb');
    if (widgets) {
      marker.innerHTML = icon('bulb');
      marker.onclick = () => {
        if (item.group !== selected) {
          item.group.tab.click();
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
  // of 44px targets; the light layer and every list entry remain independent.
  let selected, width, height;
  function fit() {
    if (!width || !height) return;
    const placed = [];
    for (const priority of [true, false]) {
      for (const pin of markers) {
        if ((pin.item.group === selected) !== priority) continue;
        const overlaps = placed.some(other => Math.abs(other.x - pin.x) * width < 44 &&
          Math.abs(other.y - pin.y) * height < 44);
        if (!overlaps) placed.push(pin);
        else if (document.activeElement === pin.marker) selected.tab.focus();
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
    frame.hidden = planLink.hidden = false;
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
        widgets?.pin(marker, device);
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

function devicePage(widgets) {
  const node = element('section', 'detail');
  const location = element('p', 'location');
  const title = element('h1', '');
  const symbol = element('div', 'symbol');
  const status = element('p', 'reading');
  const metrics = element('dl', 'metrics');
  const levelName = element('dt', '');
  const level = element('dd', '');
  const modeName = element('dt', '');
  const mode = element('dd', '');
  metrics.append(levelName, level, modeName, mode);
  node.append(symbol, location, title, status, metrics);
  const controls = widgets?.detail(node);
  return {
    node,
    select({ device, group }) {
      location.textContent = group.name;
      title.textContent = device.name;
      symbol.innerHTML = icon(device.audio ? 'speaker' : 'bulb');
      levelName.textContent = device.audio ? 'Volume' : 'Brightness';
    },
    render(device) {
      paint(symbol, device);
      controls?.(device);
      label(status, state(device));
      const available = device.availability === 'available';
      level.hidden = levelName.hidden = !available || (!device.audio && (!device.on || device.level == null));
      mode.hidden = modeName.hidden = !available || (!device.audio && (!device.on || !device.color));
      metrics.hidden = level.hidden && mode.hidden;
      if (!level.hidden) label(level, percent(device.level));
      if (!mode.hidden) {
        label(modeName, device.audio ? 'Sound' : device.kelvin ? 'Temperature' : 'Colour');
        label(mode, device.audio ? mute(device.muted) : tone(device));
        mode.classList.toggle('swatch', !device.audio);
        if (!device.audio) mode.style.setProperty('--light', device.color);
      }
    },
  };
}

function deviceRow(device, group, detail) {
  const path = `device/${device.id}`;
  const row = link(path, 'row', device.audio ? 'speaker' : 'bulb');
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
    label(value, reading(device, !entry.classList.contains('light-dimmer')));
    paint(row, device);
    controls?.();
  }
}

export function createPages({ rooms, devices, plan }, planUrl, signal, widgets) {
  const overview = element('section', 'daylight');
  overview.innerHTML = `<header>${lake}<div class="sky">
    <h1 class="visually-hidden">Home</h1><div class="tools"><p></p></div><time></time>
    </div></header>`;
  const home = element('nav', 'home');
  home.setAttribute('aria-label', 'Home');
  const grid = element('div', 'rooms');
  const actions = element('div', 'actions');
  home.append(grid, actions);
  overview.append(home);

  const atlas = element('section', 'atlas');
  const strip = element('nav', 'strip');
  strip.setAttribute('aria-label', 'Rooms');
  const panel = element('section', 'panel');
  const heading = element('h1', '');
  const count = element('p', 'summary');
  const list = element('ul', 'list');
  panel.append(heading, count, list);
  const roomControls = widgets?.room(panel, heading);
  const catalog = element('section', 'catalog');
  const sections = element('div', 'sections');
  catalog.append(element('h1', '', 'All devices'), sections);
  const detail = devicePage(widgets);
  const routes = new Map();
  routes.set('overview', { path: 'overview', view: 'overview', node: overview, name: 'Home' });
  routes.set('devices', { path: 'devices', view: 'devices', node: catalog, name: 'All devices' });

  const groups = new Map();
  for (const { id, name } of rooms) {
    const path = `plan/${id}`;
    const tile = link(path, 'room', 'home');
    const tab = link(path, 'tab');
    tab.dataset.room = tile.dataset.room = id;
    tab.append(element('span', '', name));
    const value = element('span', 'value');
    tile.append(element('strong', '', name), value);
    grid.append(tile);
    strip.append(tab);
    const group = { view: 'plan', path, node: atlas, name, tab, value, items: [] };
    groups.set(id, group);
    routes.set(path, group);
  }
  for (const device of devices) {
    const group = groups.get(device.room);
    const item = deviceRow(device, group, detail.node);
    item.controls = widgets?.row(item);
    group.items.push(item);
    routes.set(item.path, item);
  }
  for (const group of groups.values()) {
    if (!group.items.length) continue;
    const section = element('section', 'panel');
    const title = element('h2', '');
    const room = link(group.path, 'section-link', null, group.name);
    room.insertAdjacentHTML('beforeend', icon('next'));
    title.append(room);
    group.list = element('ul', 'list');
    section.append(title, group.list);
    sections.append(section);
  }
  const firstRoom = groups.get(rooms[0].id);
  let map;
  if (plan) {
    const planLink = link(firstRoom.path, 'primary', 'home', 'Floor plan');
    map = floorPlan(plan, routes, groups, strip, planUrl, planLink, signal, widgets);
    actions.append(planLink);
    atlas.append(map.frame);
  }
  atlas.append(strip, panel);
  actions.append(link('devices', 'all', 'list', 'All devices'));

  return {
    routes, firstRoom, panel, strip,
    tools: overview.querySelector('.tools'),
    time: overview.querySelector('time'),
    date: overview.querySelector('.tools p'),
    select(target) {
      if (target.view === 'plan') {
        strip.querySelector('[aria-current]')?.removeAttribute('aria-current');
        target.tab.setAttribute('aria-current', 'page');
        heading.textContent = target.name;
        list.replaceChildren(...target.items.map(item => item.entry));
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
          for (const group of groups.values()) label(group.value, summary(group.items));
          break;
        case 'plan':
          label(count, summary(target.items));
          renderRows(target);
          roomControls?.(target);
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
