import { white } from '../shared/light-color.js';
import { snapshots } from '../shared/snapshots.js';

const byId = id => document.getElementById(id);

function reading(device) {
  if (device.availability === 'unavailable') return 'Unavailable';

  if (device.audio) {
    const playback = device.playback;

    return playback ? playback[0].toUpperCase() + playback.slice(1) : 'Unknown';
  }

  if (device.on == null) return 'Unknown';

  if (!device.on) return 'Off';

  return device.level == null ? 'On' : `${device.level}%`;
}

function details(device) {
  if (device.availability !== 'available') return '';

  if (device.audio) {
    const volume = device.level == null ? 'Volume unknown' : `Volume ${device.level}%`;

    if (device.muted === null) return `${volume} · Mute unknown`;

    return device.muted ? `Muted · ${volume}` : volume;
  }

  if (!device.on) return '';
  const tone = device.kelvin ? `${device.kelvin} K` : device.color;

  if (device.level != null) return tone ?? '';

  return tone ? `Brightness unknown · ${tone}` : 'Brightness unknown';
}

function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS(svg.namespaceURI, 'use');

  use.setAttribute('href', '#' + name);
  svg.setAttribute('aria-hidden', 'true');
  svg.append(use);

  return svg;
}

function button(label, art, action) {
  const el = document.createElement('button');

  el.setAttribute('aria-label', label);

  if (art) el.append(icon(art));
  el.onclick = action;

  return el;
}

function press(el, state) {
  el.setAttribute('aria-pressed', String(state));
}

const timeFormat = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const dateFormat = new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
let timer;

function clock() {
  clearTimeout(timer);

  if (document.hidden) return;
  const now = new Date();

  byId('clock').textContent = timeFormat.format(now);
  byId('date').textContent = dateFormat.format(now);
  timer = setTimeout(clock, 60000 - now.getTime() % 60000);
}

clock();

document.addEventListener('visibilitychange', clock);

export function start({ roomNames, devices, presets = [], createModel, personal = false, snapshot }) {
  const rooms = Object.keys(roomNames);
  const views = { Home: 'house', Rooms: 'grid', Devices: 'devices' };
  const main = document.querySelector('main');
  const more = byId('more');
  const options = byId('options');
  const tune = byId('tune');
  const reset = byId('reset-view');
  const preview = byId('room-preview');
  const readOnly = snapshot !== undefined;
  const connection = byId('connection');

  if (readOnly) {
    byId('toggle').remove();
    byId('control').querySelector('.range-row').remove();
    byId('tones').remove();
    byId('reading').hidden = false;
    byId('details').hidden = false;
  } else if (presets.length) views.Scenes = 'spark';

  main.classList.toggle('personal', personal);
  byId('presets').hidden = !views.Scenes;
  preview.hidden = !personal;
  const palette = { Amber: '#ffae61', 'Soft white': '#fff1d6', Blue: '#7cbfff', Lilac: '#c894ff', Rose: '#ff8395' };
  const daylight = byId('day');
  const level = byId('level');
  const warmth = byId('warmth');
  const gallery = byId('gallery');
  const markers = new Map();
  const links = new Map();
  let view;
  let day = false;
  let closeup = false;
  let model;

  const lights = devices.filter(d => !d.audio && (readOnly || !d.unavailable));
  const grouped = new Map(rooms.map(id => [id, devices.filter(d => d.room === id)]));
  const lightsByRoom = new Map(rooms.map(id => [id, lights.filter(d => d.room === id)]));
  let active = devices[0];
  let slots = grouped.get(active.room).filter(d => d !== active);

  function groupLights(room) {
    return room ? lightsByRoom.get(room) : lights;
  }

  function select(device, zoom = closeup) {
    if (zoom !== closeup || (zoom && device.room !== active.room)) {
      model.reset(zoom ? device.room : null);
    }

    if (personal) {
      model.select(device.room);

      if (readOnly && device.room !== active.room) queueThumbnails();
    }

    if (zoom) reset.hidden = false;

    if (device.room !== active.room) {
      slots = grouped.get(device.room).filter(d => d !== device);
    } else if (device !== active) {
      // Swap with the selected row. Other switches stay under the same fingers.
      slots[slots.indexOf(device)] = active;
    }

    active = device;
    closeup = zoom;
    showPanel();
    update(false);
  }

  function openRoom(room) {
    switchView('Home');
    select(grouped.get(room)[0], !personal);
  }

  function toggle(device) {
    device.on = !device.on;
    update(!device.audio);
  }

  function matches(room, preset) {
    return groupLights(room).every(device => preset.level === 0 ? !device.on :
      device.on && device.level === preset.level && device.color === preset.colors[device.id]);
  }

  function apply(room, preset) {
    for (const device of groupLights(room)) {
      device.on = preset.level > 0;

      if (device.on) {
        device.level = preset.level;
        device.temperature = preset.temperature;
        device.white = device.whiteOnly || preset.temperature === 65;
        device.color = preset.colors[device.id];
      }
    }

    update();
  }

  function deviceRow(device) {
    const row = document.createElement('div');

    const choose = button(device.name, device.icon, () => {
      select(device);

      if (view === 'Devices' && matchMedia('(max-width: 54rem), (orientation: portrait)').matches) {
        byId('control').scrollIntoView({ block: 'nearest' });
      }

      byId(readOnly ? 'device-name' : 'toggle').focus({ preventScroll: true });
    });

    row.className = 'device';
    row.dataset.device = device.id;
    row.device = device;
    choose.append(device.name);
    choose.disabled = !readOnly && !!device.unavailable;
    row.append(choose, indicator(() => toggle(device)));

    return row;
  }

  function indicator(action) {
    if (readOnly) {
      const value = document.createElement('span');

      value.className = 'reading';

      return value;
    }

    const power = button('', null, action);

    power.className = 'quick';

    return power;
  }

  function showPanel() {
    byId('room-name').textContent = roomNames[active.room];
    byId('device-name').textContent = active.name;
    byId('device-icon').replaceChildren(icon(active.icon));
    byId('others').replaceChildren(...slots.map(deviceRow));

    if (readOnly) return;

    byId('control').querySelector('.range-row').hidden = !!active.unavailable;
    tune.hidden = !!active.audio;
    tune.setAttribute('aria-label', active.whiteOnly ? 'White temperature' : 'Light color and temperature');
    setTones(false);
    byId('colors').hidden = !!(active.audio || active.whiteOnly);
    warmth.hidden = !!active.audio || active.hasTemp === false;
    byId('brightness-icon').toggleAttribute('hidden', !!active.audio);
    byId('mute').hidden = !active.audio;
    level.min = active.audio ? '0' : '1';
    level.setAttribute('aria-label', active.audio ? 'Volume' : 'Brightness');

    for (const el of byId('presets').children) {
      el.setAttribute('aria-label', `${roomNames[active.room]} · ${el.textContent}`);
    }
  }

  function powerState(el, device) {
    if (readOnly) {
      const value = reading(device);

      if (el.textContent !== value) el.textContent = value;

      return;
    }

    el.disabled = !!device.unavailable;

    if (device.unavailable) {
      el.setAttribute('aria-label', `${device.name} unavailable`);
      el.removeAttribute('aria-pressed');
      el.classList.remove('on');
      el.dataset.glyph = 'offline';
      el.textContent = '—';

      return;
    }

    const label = device.audio ? (device.on ? 'Pause' : 'Play') : 'Toggle';
    const glyph = device.audio ? (device.on ? 'pause' : 'play') : 'power';

    el.setAttribute('aria-label', `${label} ${device.name}`);

    if (el.dataset.glyph !== glyph) {
      el.dataset.glyph = glyph;
      el.replaceChildren(icon(glyph));
    }

    if (device.audio) el.removeAttribute('aria-pressed');
    else press(el, device.on);
    el.classList.toggle('on', device.on);
  }

  function updatePanel() {
    const panel = byId('control');
    const tint = active.audio ? '#93bfa9' : active.color;

    panel.style.setProperty('--tint', tint ?? 'var(--accent)');
    panel.classList.toggle('lit', !!active.on);

    if (readOnly) {
      powerState(byId('reading'), active);
      byId('details').textContent = details(active);

      return;
    }

    powerState(byId('toggle'), active);
    level.value = active.level;
    level.style.setProperty('--fill', `${active.level}%`);
    byId('level-text').value = `${active.level}%`;

    if (active.audio) {
      const mute = byId('mute');

      mute.replaceChildren(icon(active.muted ? 'muted' : 'volume'));
      mute.setAttribute('aria-label', active.muted ? 'Unmute' : 'Mute');
    } else {
      warmth.value = active.temperature;
      warmth.classList.toggle('white', active.white);

      for (const el of byId('colors').children) press(el, !active.white && el.value === active.color);
    }
  }

  function update(lightingChanged = true) {
    updatePanel();

    for (const row of document.querySelectorAll('.device')) {
      const { device } = row;

      row.classList.toggle('selected', device === active);
      row.classList.toggle('lit', !!device.on);
      row.style.setProperty('--tint', device.audio ? '#93bfa9' : device.color ?? 'var(--accent)');
      powerState(row.lastElementChild, device);
    }

    for (const [id, marker] of markers) {
      const lamps = groupLights(id);
      const lit = lamps.some(d => d.on);

      if (readOnly) {
        const unknown = !lit && lamps.some(d => d.on == null);

        marker.classList.toggle('unknown', unknown);
        marker.setAttribute('aria-label', unknown ? `${roomNames[id]} · Unknown` : roomNames[id]);
      }

      marker.classList.toggle('lit', lit);
      marker.setAttribute('aria-current', String(id === active.room));
    }

    for (const el of byId('presets').children) el.setAttribute('aria-current', String(matches(active.room, el.preset)));

    if (view === 'Scenes') {
      for (const el of gallery.children) el.setAttribute('aria-current', String(matches(null, el.preset)));
    }

    if (view === 'Rooms') {
      for (const el of gallery.children) {
        const lamps = groupLights(el.dataset.room);
        const any = lamps.some(d => d.on);

        el.classList.toggle('lit', any);

        if (readOnly) {
          el.querySelector('.reading').textContent = any ? 'On' : lamps.some(d => d.on == null) ? 'Unknown' : 'Off';
        } else {
          press(el.lastElementChild, any);
          el.lastElementChild.classList.toggle('on', any);
        }
      }
    }

    if ((personal && !readOnly) || (lightingChanged && (personal || view === 'Rooms'))) queueThumbnails();

    if (lightingChanged) model.update(day);
  }

  let thumbnailFrame;

  function queueThumbnails() {
    cancelAnimationFrame(thumbnailFrame);
    thumbnailFrame = requestAnimationFrame(() => {
      const items = [...gallery.children].filter(card => card.image);

      if (personal && (readOnly || byId('tones').hidden)) {
        const card = items.find(item => item.room === active.room);

        if (card) {
          model.thumbnails(items, day);
          preview.width = card.image.width;
          preview.height = card.image.height;
          preview.getContext('2d').drawImage(card.image, 0, 0);

          return;
        }

        items.push({ room: active.room, image: preview });
      }

      if (items.length) model.thumbnails(items, day);
    });
  }

  function cardFor(name, room, preset) {
    const card = document.createElement('article');
    const choose = button(name, null, () => room ? openRoom(room) : apply(null, preset));
    const title = document.createElement('span');

    const image = document.createElement('canvas');

    image.width = 460;
    image.height = 320;
    image.setAttribute('aria-hidden', 'true');
    card.image = image;
    card.room = room;
    card.preset = preset;
    choose.append(image);

    title.append(name);
    choose.append(title);
    card.append(choose);

    if (room) {
      const power = indicator(() => {
        const list = groupLights(room);
        const on = !list.some(d => d.on);

        for (const d of list) d.on = on;
        update();
      });

      card.dataset.room = room;
      power.hidden = !groupLights(room).length;

      if (readOnly) {
        choose.removeAttribute('aria-label');
        title.append(power);
      } else {
        power.setAttribute('aria-label', `Toggle ${name} lights`);
        power.append(icon('power'));
        card.append(power);
      }
    } else {
      title.prepend(icon(preset.icon));
    }

    return card;
  }

  function deviceGroup(room) {
    const section = document.createElement('section');
    const title = document.createElement('h2');

    title.textContent = roomNames[room];
    section.append(title, ...grouped.get(room).map(deviceRow));

    return section;
  }

  function switchView(name) {
    const moveFocus = document.activeElement !== document.body;

    view = name;
    reset.hidden = true;

    if (personal) model.cancel();

    for (const [key, el] of links) el.setAttribute('aria-current', key === view ? 'page' : 'false');
    byId('stage').hidden = view !== 'Home';
    gallery.hidden = view === 'Home';
    gallery.setAttribute('aria-label', name);
    gallery.classList.toggle('list', view === 'Devices');
    gallery.replaceChildren();
    gallery.scrollTop = 0;

    if (view === 'Home') {
      closeup = false;
      model.reset();
    } else if (view === 'Devices') {
      // Pack the busiest areas into the same grid row, leaving space for small groups.
      const order = personal ? [...rooms].sort((a, b) => grouped.get(b).length - grouped.get(a).length) : rooms;

      gallery.append(...order.map(deviceGroup));
    } else if (view === 'Rooms') {
      for (const room of rooms) gallery.append(cardFor(roomNames[room], room));
    } else {
      for (const preset of presets) gallery.append(cardFor(preset.name, null, preset));
      queueThumbnails();
    }

    update();

    if (moveFocus) {
      const target = view === 'Home' ? byId('stage') : gallery;

      target.focus({ preventScroll: true });
    }
  }

  function setTones(expanded) {
    byId('tones').hidden = !expanded;
    tune.setAttribute('aria-expanded', String(expanded));

    if (personal && !expanded && preview.hidden) queueThumbnails();
    preview.hidden = !personal || expanded;
  }

  function placeOptions() {
    const rect = more.getBoundingClientRect();

    options.style.setProperty('--right', `${Math.max(8, innerWidth - rect.right)}px`);
    options.style.setProperty('--top', `${rect.bottom + 6}px`);
  }

  function optionsMenu() {
    if ('popover' in HTMLElement.prototype) {
      options.addEventListener('beforetoggle', placeOptions);
      options.addEventListener('click', event => {
        if (!event.target.closest('button')) return;
        options.hidePopover();
        more.focus({ preventScroll: true });
      });

      return;
    }

    function disclose(open) {
      options.hidden = !open;
      more.setAttribute('aria-expanded', String(open));

      if (open) placeOptions();
    }

    disclose(false);
    more.onclick = () => disclose(options.hidden);
    document.addEventListener('click', event => {
      if (options.hidden || more.contains(event.target)) return;
      disclose(false);

      if (options.contains(event.target)) more.focus();
    });
    document.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || options.hidden) return;
      disclose(false);
      more.focus();
    });
  }

  function appearance(value) {
    day = value;
    document.body.classList.toggle('day', value);
    press(daylight, value);
    press(byId('evening'), !value);

    if (personal || view === 'Scenes' || view === 'Rooms') queueThumbnails();
    model.update(day);
  }

  function bindActions() {
    document.addEventListener('pointerdown', event => {
      if (!byId('tones').hidden && !byId('control').contains(event.target)) setTones(false);
    });
    tune.onclick = () => {
      setTones(byId('tones').hidden);
    };

    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !byId('tones').hidden) {
        setTones(false);
        tune.focus({ preventScroll: true });
      }
    });

    for (const [name, color] of Object.entries(palette)) {
      const swatch = button(name, null, () => {
        active.color = color;
        active.white = false;
        active.on = true;
        update();
      });

      swatch.value = color;
      swatch.style.setProperty('--swatch', color);
      byId('colors').append(swatch);
    }

    for (const preset of presets) {
      const el = button(preset.name, preset.icon, () => apply(active.room, preset));

      el.preset = preset;
      el.append(preset.name);
      byId('presets').append(el);
    }

    byId('toggle').onclick = () => toggle(active);
    byId('mute').onclick = () => {
      active.muted = !active.muted;
      update(false);
    };

    level.oninput = () => {
      active.level = level.valueAsNumber;

      if (!active.audio) active.on = true;
      update(!active.audio);
    };

    warmth.oninput = () => {
      active.temperature = warmth.valueAsNumber;
      active.color = white(active.temperature);
      active.white = true;
      active.on = true;
      update();
    };
  }

  optionsMenu();
  byId('model').addEventListener('pinchange', queueThumbnails);
  byId('model').addEventListener('orbit', () => { reset.hidden = false; });
  model = createModel(byId('model'), devices, markers, id => {
    if (closeup) {
      closeup = false;
      reset.hidden = true;
      model.reset();
    } else openRoom(id);
  }, () => switchView('Home'));

  for (const id of rooms) {
    const el = button(roomNames[id], 'bulb', () => select(grouped.get(id)[0], false));

    el.hidden = personal;
    markers.set(id, el);
    byId('markers').append(el);
  }

  for (const [key, glyph] of Object.entries(views)) {
    const el = button(key, glyph, () => switchView(key));

    el.append(key);
    document.querySelector('nav').append(el);
    links.set(key, el);
  }

  for (const [id, step] of [['prev', -1], ['next', 1]]) {
    byId(id).onclick = () => select(grouped.get(rooms[(rooms.indexOf(active.room) + step + rooms.length) % rooms.length])[0]);
  }

  daylight.onclick = () => appearance(true);
  byId('evening').onclick = () => appearance(false);
  byId('reset-view').onclick = () => {
    reset.hidden = true;
    closeup = false;
    model.reset();
  };

  if (!readOnly) bindActions();

  if (personal) model.select(active.room);
  showPanel();

  if (!readOnly) {
    switchView('Home');

    return;
  }

  document.title = 'Apartment · Read-only simulation';

  const feed = snapshots(devices, ({ connected, lightingChanged }) => {
    const message = connected ? 'Read only' : 'Offline · last known';

    if (connection.textContent !== message) connection.textContent = message;

    if (connected && view) update(lightingChanged);
  });

  feed.replace(snapshot);
  switchView('Home');

  return feed;
}
