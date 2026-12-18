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
  return device.on && showLevel && device.level != null ? `${text} · ${percent(device.level)}` : text;
}

function summary(node, items) {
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
  const issues = [];
  if (!items.length) issues.push('No devices');
  if (unavailable) issues.push(`${unavailable} unavailable`);
  if (unknown) issues.push(`${unknown} unknown`);
  if (!parts.length && !issues.length) parts.push('Not playing');

  label(node.firstChild, parts.join(' · ') + (parts.length && issues.length ? ' · ' : ''));
  label(node.lastChild, issues.join(' · '));
  node.classList.toggle('visually-hidden', !issues.length);
}

function summaryNode(tag, className) {
  const node = element(tag, className);
  node.append(element('span', 'visually-hidden'), element('span', ''));
  return node;
}

function reportState(node, device) {
  const lit = device.availability === 'available' && device.on === true;
  node.classList.toggle('lit', lit);
  node.classList.toggle('uncertain', device.availability !== 'available' || device.on == null);
  node.dataset.state = device.availability === 'unavailable' ? 'unavailable'
    : device.on == null ? 'unknown' : lit ? 'on' : 'off';
  return lit;
}

function paint(node, device) {
  if (reportState(node, device) && !device.audio) {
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
      marker.setAttribute('aria-haspopup', 'dialog');
      marker.setAttribute('aria-description', 'Press and hold to toggle');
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
      for (const { marker, pool, item: { device, group, name } } of markers) {
        widgets?.pin?.(marker, device);
        const color = device.on && device.color ? ` · ${tone(device)}` : '';
        const text = `${group.name} · ${name} · ${reading(device)}${color}`;
        if (marker.getAttribute('aria-label') === text &&
            (!color || marker.style.getPropertyValue('--light') === device.color)) continue;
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
  names.append(title);
  header.append(symbol, names, close);
  node.append(header, status, metrics);
  const controls = widgets?.detail?.(node, status, close);
  const details = element('details', 'technical');
  const disclosure = element('summary', '', 'Details');
  disclosure.insertAdjacentHTML('afterbegin', icon('next'));
  const location = element('p', '');
  const precise = element('p', '');
  details.append(disclosure, location, precise);
  node.append(details);
  return {
    node,
    select({ device, group, name, sharedName }) {
      details.open = false;
      location.textContent = `Room · ${group.name}`;
      title.textContent = sharedName ? `${name} · ${group.name}` : name;
      if (sharedName) node.removeAttribute('aria-description');
      else node.setAttribute('aria-description', group.name);
      symbol.innerHTML = icon(fixture(device));
      levelName.textContent = device.audio ? 'Volume' : 'Brightness';
    },
    render(device) {
      controls?.(device);
      label(status, state(device));
      const available = device.availability === 'available';
      const lit = available && !device.audio && device.on;
      details.hidden = device.audio;
      precise.hidden = !lit || !device.color;

      if (!precise.hidden) {
        label(precise, device.kelvin ? `Temperature · ${device.kelvin} K` : `Colour · ${device.color.toUpperCase()}`);
      }

      level.hidden = levelName.hidden = device.audio ? !available : !lit || device.level == null;
      mode.hidden = modeName.hidden = device.audio ? !available : precise.hidden;
      metrics.hidden = level.hidden && mode.hidden;
      if (!level.hidden) label(level, percent(device.level));
      if (!mode.hidden) {
        label(modeName, device.audio ? 'Sound' : 'Colour');
        if (device.audio) label(mode, mute(device.muted));
        else {
          if (!mode.firstElementChild) mode.replaceChildren(element('span', 'swatch'));
          swatch(mode.firstElementChild, device);
        }
      }
    },
  };
}

function swatch(node, device) {
  node.style.setProperty('--light', device.color);
  node.setAttribute('role', 'img');
  node.setAttribute('aria-label', tone(device));
}

function deviceRow(device, group, detail) {
  const path = `device/${device.id}`;
  const row = link(path, 'row', fixture(device));
  row.setAttribute('aria-haspopup', 'dialog');
  row.dataset.device = device.id;
  const value = element('span', 'value');
  const title = element('strong', '', device.name);
  row.append(title, value);
  row.insertAdjacentHTML('beforeend', icon('next'));
  const entry = element('li', '');
  entry.append(row);
  return { view: 'device', path, node: detail, name: device.name, device, group, entry, row, title, value };
}

function renderRows(group) {
  for (const { device, value, row, title, entry, controls } of group.items) {
    controls?.();
    const lit = reportState(row, device);
    const dimmer = entry.classList.contains('light-dimmer');
    const switched = entry.classList.contains('light-row') && !row.classList.contains('uncertain');
    const levelOnly = switched && !dimmer && lit && device.level != null;
    label(value, levelOnly ? percent(device.level) : reading(device, !dimmer));
    value.classList.toggle('visually-hidden', switched && !levelOnly);
    const color = lit && !device.audio && device.color;
    const coloredRail = color && dimmer && device.level != null;
    if (color && !coloredRail) {
      if (!title.firstElementChild) title.append(element('span', 'swatch'));
      swatch(title.firstElementChild, device);
    } else title.firstElementChild?.remove();
    if (coloredRail) row.setAttribute('aria-description', tone(device));
    else row.removeAttribute('aria-description');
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
  const count = summaryNode('p', 'summary');
  const list = element('ul', 'list');
  panel.append(heading, count, list);
  const roomControls = widgets?.room?.(panel);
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
    tile.append(element('strong', '', name), summaryNode('span', 'value'));
    const choice = tile.cloneNode(true);
    choice.insertAdjacentHTML('beforeend', icon('next'));
    grid.append(tile);
    choices.append(choice);

    const group = {
      view: 'plan', path, node: atlas, name, id, glyph, items: [],
      glance: tile.querySelector('.value'), summary: choice.querySelector('.value'),
      open: () => navigate(group, choice),
    };
    groups.set(id, group);
    routes.set(path, group);
  }
  const names = new Map();
  for (const device of devices) {
    const group = groups.get(device.room);
    const item = deviceRow(device, group, detail.node);
    if (!names.has(device.name)) names.set(device.name, new Map());
    const byRoom = names.get(device.name);
    // Only repeated names need a suffix, starting at 1 in each room.
    byRoom.set(group, byRoom.has(group) ? 1 : 0);
    group.items.push(item);
    routes.set(item.path, item);
  }
  for (const group of groups.values()) {
    if (!group.items.length) continue;
    for (const item of group.items) {
      const byRoom = names.get(item.name);
      let next = byRoom.get(group);
      if (next) {
        // Reserve original names across rooms, including already numbered fixtures.
        while (names.has(`${item.name} ${next}`)) next++;
        item.name += ` ${next}`;
        byRoom.set(group, next + 1);
        item.title.textContent = item.name;
      }
      item.sharedName = byRoom.size > 1;
      if (item.sharedName) item.title.after(element('span', 'visually-hidden', `, ${group.name}`));
      item.controls = widgets?.row?.(item);
    }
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
          for (const group of groups.values()) summary(group.glance, group.items);
          break;
        case 'plan':
          if (target === directory) {
            for (const group of groups.values()) summary(group.summary, group.items);
          } else {
            summary(count, target.items);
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
