import { icon } from '/preview/compare/ui.js';

import { lake } from '/preview/compare/lake.js';

function element(tag, className, label) {
  const node = document.createElement(tag);
  node.className = className;
  if (label != null) node.textContent = label;
  return node;
}

function label(node, value) {
  if (node.textContent !== value) node.textContent = value;
}

function link(path, className, symbol) {
  const anchor = element('a', className);
  anchor.href = '#' + path;
  if (symbol) anchor.innerHTML = icon(symbol);
  return anchor;
}

function reading(device) {
  const { availability, audio, on, muted, level, playback, kelvin, color } = device;
  if (availability !== 'available') return availability === 'unavailable' ? 'Unavailable' : 'Unknown';
  const percent = level == null ? 'unknown' : `${level}%`;
  if (audio) {
    const state = playback ? playback[0].toUpperCase() + playback.slice(1) : 'Playback unknown';
    return `${state} · Volume ${percent} · ${muted == null ? 'Mute unknown' : muted ? 'Muted' : 'Unmuted'}`;
  }
  const tone = kelvin ? `${kelvin} K` : color;
  const state = on == null ? 'Unknown' : on ? 'On' : 'Off';
  if (on !== true) return state;
  return state + (level == null ? '' : ` · ${percent}`) + (tone ? ` · ${tone}` : '');
}

function summary(devices) {
  if (!devices.length) return 'No devices';
  let lights = 0, playing = 0, off = 0, unknown = 0, unavailable = 0;
  for (const d of devices) {
    if (d.availability === 'unavailable') unavailable++;
    else if (d.availability !== 'available' || d.on == null) unknown++;
    else if (d.audio) playing += Number(d.on);
    else if (d.on) lights++;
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

function floorPlan(pins, devices) {
  const frame = element('div', 'map');
  const art = element('div', 'drawing');
  const image = new Image();
  image.alt = 'Floor plan';
  art.append(image);
  frame.append(art);
  frame.hidden = true;
  const markers = pins.map(({ id, x, y }) => {
    const { device, path } = devices.get(id);
    const marker = link(path, 'pin', device.audio ? 'speaker' : 'bulb');
    marker.dataset.pin = id;
    marker.style.left = `${x * 100}%`;
    marker.style.top = `${y * 100}%`;
    art.append(marker);
    return { marker, device };
  });
  image.onload = () => {
    // Size the overlay to the contained image, excluding letterboxing.
    art.style.setProperty('--ratio', image.naturalWidth / image.naturalHeight);
    frame.hidden = false;
  };
  image.src = '/plan.svg';
  return { frame, markers };
}

export function createView(root, roster) {
  const { rooms, devices, plan } = roster;
  const listeners = new AbortController();
  const { signal } = listeners;
  const theme = document.documentElement.dataset;
  const overview = element('section', 'daylight');
  overview.innerHTML = `<header>${lake}<div class="sky">
    <h1>Home</h1><time></time><p></p></div></header>`;
  const grid = element('nav', 'rooms');
  grid.setAttribute('aria-label', 'Rooms');
  overview.append(grid);

  const toggle = element('button', 'theme');
  toggle.dataset.themeToggle = '';
  function setTheme(day) {
    theme.theme = day ? 'day' : 'night';
    toggle.innerHTML = icon(day ? 'moon' : 'sun');
    toggle.setAttribute('aria-label', day ? 'Switch to night' : 'Switch to day');
  }
  setTheme(!matchMedia('(prefers-color-scheme: dark)').matches);
  toggle.onclick = () => setTheme(theme.theme !== 'day');

  const atlas = element('section', 'atlas');
  const strip = element('nav', 'strip');
  strip.setAttribute('aria-label', 'Rooms');
  const layout = element('div', 'layout');
  const panel = element('div', 'panel');
  const heading = element('h1', '');
  const list = element('div', 'list');
  panel.append(heading, list);
  const detail = element('section', 'detail');
  const title = element('h1', '');
  const status = element('p', 'reading');
  const location = element('p', '');
  detail.append(location, title, status);
  const bar = element('header', 'bar');
  const back = link('overview', 'back', 'back');
  back.dataset.back = '';
  const previous = element('span', '');
  back.append(previous);
  const clock = link('overview', 'clock', 'clock');
  clock.setAttribute('aria-label', 'Return to overview');
  const time = element('time', '');
  clock.append(time);
  bar.append(back, clock);
  const page = element('div', 'page');
  page.tabIndex = -1;
  root.replaceChildren(toggle, page);

  const groups = new Map(rooms.map(({ id, name }) => {
    const path = `plan/${id}`;
    const tile = link(path, 'room', 'home');
    const tab = link(path, 'tab');
    tab.dataset.room = tile.dataset.room = id;
    tab.textContent = name;
    const count = element('span', '');
    tile.append(element('strong', '', name), count);
    grid.append(tile);
    strip.append(tab);
    return [id, { name, path, tab, count, members: [], rows: [] }];
  }));
  const items = new Map(devices.map(device => {
    const path = `device/${device.id}`;
    const group = groups.get(device.room);
    const row = link(path, 'row', device.audio ? 'speaker' : 'bulb');
    row.dataset.device = device.id;
    const value = element('span', '');
    row.append(element('strong', '', device.name), value);
    group.members.push(device);
    group.rows.push(row);
    return [device.id, { path, device, group, row, value }];
  }));
  const map = plan && floorPlan(plan.pins, items);
  if (map) layout.append(map.frame);
  layout.append(panel);
  atlas.append(strip, layout);

  let selected, current;
  function render() {
    if (signal.aborted) return;
    if (current) return label(status, reading(current.device));
    if (!selected) {
      for (const group of groups.values()) label(group.count, summary(group.members));
      return;
    }
    for (const d of selected.members) {
      const { value, row } = items.get(d.id);
      label(value, reading(d));
      row.classList.toggle('lit', d.availability === 'available' && d.on === true);
    }
    if (!map) return;
    for (const { marker, device } of map.markers) {
      const text = `${groups.get(device.room).name} · ${device.name} · ${reading(device)}`;
      if (marker.title !== text) {
        marker.title = text;
        marker.setAttribute('aria-label', text);
        marker.classList.toggle('lit', device.availability === 'available' && device.on === true);
        marker.style.setProperty('--light', device.color || '#ffd18b');
        marker.style.setProperty('--power', (device.level ?? 0) / 100);
      }
      marker.classList.toggle('selected', groups.get(device.room) === selected);
    }
  }

  const day = new Intl.DateTimeFormat(undefined, { dateStyle: 'full' });
  const hour = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  let tick, idle;
  function updateClock() {
    clearTimeout(tick);
    const now = new Date();
    label(time, hour.format(now));
    label(overview.querySelector('time'), time.textContent);
    label(overview.querySelector('p'), day.format(now));
    if (!document.hidden) tick = setTimeout(updateClock, 60000 - now.getTime() % 60000);
  }
  function activity() {
    clearTimeout(idle);
    // Back can leave private Forward entries even when Daylight is visible.
    if (!document.hidden && (selected || current || positions.size)) idle = setTimeout(reset, 90000);
  }

  // Only opaque keys enter the URL. A fresh session invalidates earlier
  // private entries, even when Back traverses to the same fragment again.
  let session, path, origin;
  const destinations = new Map([['overview', overview]]);
  for (const group of groups.values()) destinations.set(group.path, group);
  for (const item of items.values()) destinations.set(item.path, item);
  const positions = new Map();
  function show(next, restore = false) {
    const target = destinations.get(next);
    const oldGroup = selected;
    current = target.device ? target : null;
    selected = current || target === overview ? null : target;
    path = next;
    const view = current ? 'device' : selected ? 'plan' : 'overview';
    root.dataset.view = view;
    if (selected) {
      strip.querySelector('[aria-current]')?.removeAttribute('aria-current');
      selected.tab.setAttribute('aria-current', 'page');
      heading.textContent = selected.name;
      list.replaceChildren(...selected.rows);
      if (!selected.rows.length) list.append('No devices');
      previous.textContent = 'Home';
      back.href = '#overview';
      if (!oldGroup) page.replaceChildren(bar, atlas);
    } else if (current) {
      location.textContent = current.group.name;
      title.textContent = current.device.name;
      previous.textContent = 'Rooms';
      back.href = '#' + origin;
      page.replaceChildren(bar, detail);
    } else page.replaceChildren(overview);
    render();
    const saved = restore && positions.get(path);
    root.scrollTop = saved?.top ?? 0;
    if (selected) {
      list.scrollTop = saved?.list ?? 0;
      strip.scrollTop = saved?.strip ?? selected.tab.offsetTop - (strip.clientHeight - selected.tab.offsetHeight) / 2;
    }
    const focus = saved?.focus?.isConnected ? saved.focus : selected && oldGroup ? selected.tab : page;
    focus.focus({ preventScroll: true });
    activity();
  }
  function reset() {
    session = crypto.randomUUID();
    positions.clear();
    origin = null;
    history.replaceState({ session, path: 'overview' }, '', '#overview');
    show('overview');
  }
  function remember(focus) {
    positions.set(path, { top: root.scrollTop, list: list.scrollTop, strip: strip.scrollTop, focus });
  }
  function goBack() {
    if (current || selected) history.back();
  }
  root.addEventListener('click', event => {
    const anchor = event.target.closest('a');
    if (!anchor || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (anchor === back) return goBack();
    if (anchor === clock) return reset();
    const next = anchor.hash.slice(1);
    if (path === next) return;
    remember(anchor);
    const switching = selected && anchor.dataset.room != null;
    origin = switching ? 'overview' : path;
    const state = { session, path: next, origin };
    if (switching) history.replaceState(state, '', anchor.hash);
    else history.pushState(state, '', anchor.hash);
    show(next);
  }, { signal });
  window.addEventListener('popstate', ({ state }) => {
    if (document.hidden || state?.session !== session || !destinations.has(state.path)) return reset();
    remember(document.activeElement);
    origin = state.origin;
    show(state.path, true);
  }, { signal });
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape') goBack();
  }, { signal });
  for (const type of ['keydown', 'pointerdown', 'wheel', 'touchmove']) {
    window.addEventListener(type, activity, { passive: true, signal });
  }
  window.addEventListener('pagehide', reset, { signal });
  window.addEventListener('pageshow', updateClock, { signal });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) reset();
    updateClock();
  }, { signal });
  render.destroy = () => {
    listeners.abort();
    clearTimeout(idle);
    clearTimeout(tick);
    history.replaceState(null, '', '#overview');
    root.replaceChildren();
    delete root.dataset.view;
  };
  // A new tab can open a link directly. Reloads and restored history entries
  // instead start on Daylight, without resurrecting a private selection.
  const initial = !history.state && !document.hidden && window.location.hash.slice(1);
  const target = destinations.get(initial);
  updateClock();
  reset();
  if (target && target !== overview) {
    const group = target.group ?? target;
    origin = 'overview';
    history.pushState({ session, path: group.path, origin }, '', '#' + group.path);
    if (target.device) {
      origin = group.path;
      history.pushState({ session, path: initial, origin }, '', '#' + initial);
    }
    show(initial);
  }
  return render;
}
