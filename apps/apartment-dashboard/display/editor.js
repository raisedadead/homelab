import { icon } from '../shared/ui.js';
import { parseRoster } from './feed.js';
import { element, label } from './pages.js';
import { symbol } from './symbols.js';

const limit = 10 * 1024 * 1024;

const printable = name => name.length <= 512 && name.trim() && [...name].length <= 256 &&
  /^[ \p{L}\p{N}\p{M}\p{P}\p{S}]+$/u.test(name);

const coordinate = n => Number.isFinite(n) && n >= 0 && n <= 1;

const fields = (value, keys) => value != null && Object.getPrototypeOf(value) === Object.prototype &&
  Object.keys(value).every(key => keys.includes(key));

const index = items => new Map(items.map(item => [item.id, item]));

// Only presentation overrides cross the file boundary. Restore missing entries
// from the sealed roster, not the current draft or a previous import.
function decode(text, base, digest) {
  if (text.length > limit) return null;
  let data;

  try {
    data = JSON.parse(text);
  } catch (error) {
    if (error instanceof SyntaxError) return null;
    throw error;
  }

  if (!fields(data, ['version', 'mode', 'plan_sha256', 'rooms', 'devices', 'pins']) ||
      data.version !== 1 || data.mode !== 'preview' || data.plan_sha256 !== digest) return null;

  function ordered(source, edits) {
    if (!Array.isArray(edits) || edits.length > source.length) return null;
    const remaining = index(source);
    const items = [];

    for (const edit of edits) {
      if (!fields(edit, ['id', 'name', 'icon']) || !remaining.has(edit.id)) return null;
      items.push({ ...remaining.get(edit.id), ...edit });
      remaining.delete(edit.id);
    }

    for (const item of remaining.values()) items.push({ ...item });

    return items;
  }

  const rooms = ordered(base.rooms, data.rooms);
  const devices = ordered(base.devices, data.devices);

  // The roster parser validates label types, identity, room references and icons.
  if (!rooms || !devices || !parseRoster({ version: 1, rooms, devices }) || !Array.isArray(data.pins)) return null;

  if (!rooms.every(item => printable(item.name)) || !devices.every(item => printable(item.name))) return null;
  const lights = new Set(devices.filter(d => !d.audio).map(d => d.id));
  const pins = index(base.pins);

  for (const pin of data.pins) {
    if (!fields(pin, ['id', 'x', 'y']) || !lights.delete(pin.id)) return null;

    if (!('x' in pin || 'y' in pin)) pins.delete(pin.id);
    else if (coordinate(pin.x) && coordinate(pin.y)) pins.set(pin.id, pin);
    else return null;
  }

  const positions = new Set();

  for (const { x, y } of pins.values()) positions.add(`${x},${y}`);

  return positions.size === pins.size ? { rooms, devices, pins: [...pins.values()] } : null;
}

// A portable file includes every alias, icon and explicit unplacement. Browser
// storage needs only the differences from this exact artwork and roster.
function preferences(layout, digest, base, mode = 'preview') {
  function entries(items, originals) {
    // Listed IDs come first on import, even when the only edit was a name.
    // Omit an untouched list or retain its complete order, never a subset.
    if (originals && items.every(({ id, name, icon }, i) =>
      id === originals[i].id && name === originals[i].name && icon === originals[i].icon)) return [];
    const before = originals && index(originals);
    const edits = [];

    for (const { id, name, icon } of items) {
      const old = before?.get(id);
      const edit = { id };

      if (name !== old?.name) edit.name = name;

      if (icon !== old?.icon) edit.icon = icon;
      edits.push(edit);
    }

    return edits;
  }

  const rooms = entries(layout.rooms, base?.rooms);
  const devices = entries(layout.devices, base?.devices);
  const placed = index(layout.pins);
  const original = base && index(base.pins);
  const pins = [];

  for (const { id, audio } of layout.devices) {
    if (audio) continue;
    const pin = placed.get(id), old = original?.get(id);

    if (!base || pin?.x !== old?.x || pin?.y !== old?.y) pins.push(pin ?? { id });
  }

  if (mode === 'preview' && base && !rooms.length && !devices.length && !pins.length) return null;

  return JSON.stringify({ version: 1, mode, plan_sha256: digest, rooms, devices, pins });
}

export function layoutEditor(roster, image, { digest, scope }, apply) {
  const base = { rooms: roster.rooms, devices: roster.devices, pins: roster.plan.pins };
  const key = `display:layout:${scope}`;
  let revision, dialog;

  try {
    revision = localStorage.getItem(key);
  } catch (error) {
    if (!(error instanceof DOMException)) throw error;
  }

  let saved = revision ? decode(revision, base, digest) : base;
  const trigger = element('button', 'edit-layout');
  trigger.dataset.editLayout = '';
  trigger.setAttribute('aria-haspopup', 'dialog');
  trigger.innerHTML = `${icon('pin')}Edit layout`;
  trigger.onclick = () => {
    dialog = editorDialog(saved ?? base, base, image, digest, save);
    dialog.onclose = event => {
      event.target.remove();

      if (dialog === event.target) dialog = null;
    };

    if (!saved) dialog.querySelector('[role=status]').textContent = 'Stored layout is invalid. Showing the original.';

    if (revision === undefined) dialog.querySelector('[role=status]').textContent = 'Storage blocked. Export to keep changes.';
    document.body.append(dialog);
    dialog.showModal();
  };

  function save(draft, temporary, blocked) {
    if (!temporary) {
      const next = preferences(draft, digest, base);

      try {
        if (localStorage.getItem(key) !== revision) return 'Layout changed elsewhere. Export your draft before reloading.';

        if (next === null) localStorage.removeItem(key);
        else localStorage.setItem(key, next);

        if (localStorage.getItem(key) !== next) return 'Could not verify the save. Export your draft before reloading.';
        revision = next;
      } catch (error) {
        if (!(error instanceof DOMException)) throw error;
        blocked();

        return 'Storage blocked. Export a copy or apply until reload.';
      }
    }

    saved = draft;
    dialog.close();
    apply(saved);
    trigger.focus({ preventScroll: true });
  }

  return { trigger, get initial() { return saved ?? base; }, close() { dialog?.close(); } };
}

// This entry point is bundled only by the offline operator CLI. The browser
// returns a single preferences document, never a file handle or a write API.
export function authorLayout({ current, base, image, digest, icons }) {
  return new Promise(resolve => {
    const dialog = editorDialog(current, base, image, digest, draft => {
      dialog.inert = true;
      resolve(preferences(draft, digest, base, 'live'));
    }, icons);
    dialog.onclose = () => resolve(null);
    document.body.append(dialog);
    dialog.showModal();
  });
}

function editorDialog(current, base, image, digest, save, icons) {
  const dialog = element('dialog', 'layout-editor');
  dialog.setAttribute('aria-labelledby', 'layout-title');

  const field = (key, title) => `
    <section class="layout-field">
      <label for="layout-${key}">${title}</label>
      <div class="layout-order">
        <select id="layout-${key}"></select>
        <button aria-label="Move ${key} up" title="Move ${key} up">${icon('down')}</button>
        <button aria-label="Move ${key} down" title="Move ${key} down">${icon('down')}</button>
      </div>
      <label for="${key}-name">${title} name</label>
      <input id="${key}-name" type="text" autocomplete="off" spellcheck="false" maxlength="256">
      ${icons ? `<label for="${key}-icon">${title} icon</label><select id="${key}-icon"></select>` : ''}
    </section>`;

  dialog.innerHTML = `
    <header><h2 id="layout-title">Edit layout</h2><button data-cancel autofocus>${icon('close')}Cancel</button></header>
    <div class="layout-workspace">
      <div class="layout-fields">${field('room', 'Room')}${field('fixture', 'Fixture')}</div>
      <div class="layout-summary" hidden></div>
      <section class="layout-placement">
        <button class="layout-plan" aria-label="Place pin on floor plan" aria-describedby="layout-hint"><img alt=""></button>
        <div class="layout-pin-tools"><output></output><button data-unplace>${icon('minus')}Unplace</button></div>
        <p id="layout-hint">Tap the plan to place or move the pin. Use arrow keys for small moves or Enter to place at the centre.</p>
      </section>
    </div>
    <div class="layout-actions">
      <button data-reset>${icon('refresh')}Reset</button>
      <button data-preview>${icon('eye')}Preview</button>
      <button data-save>${icon('check')}Save</button>
    </div>
    <p role="status"></p>
    <footer>
      ${icons ? '<p>Save updates preferences on this Mac. The published display stays unchanged.</p>' : `
      <p>Save in this browser only. Exported files include names and positions. Keep them private.</p>
      <div class="layout-actions">
        <button data-import>${icon('arrow')}Import</button>
        <input type="file" accept=".json,application/json" hidden>
        <button data-export>${icon('arrow')}Export</button>
      </div>`}
    </footer>`;
  const find = selector => dialog.querySelector(selector);
  const status = find('[role=status]');
  const plan = find('.layout-plan');
  const output = find('output');
  const unplace = find('[data-unplace]');
  const preview = find('[data-preview]');
  const summary = find('.layout-summary');
  const fields = find('.layout-fields');
  const picture = find('img');
  picture.src = image;
  let draft = structuredClone(current);
  let room, fixture;

  function picker(section, source, choose) {
    const select = section.querySelector('select');
    const name = section.querySelector('input');
    const buttons = section.querySelectorAll('button');
    const originals = index(source);
    let selected, items;
    const glyph = section.querySelector('select[id$="-icon"]');

    if (glyph) {
      const choices = section === fields.firstElementChild ? icons.room : icons.fixture;
      glyph.add(new Option('Use original', ''));

      for (const key of choices) {
        const title = key[0].toUpperCase() + key.slice(1).replace(/[A-Z]/g, letter => ` ${letter.toLowerCase()}`);
        glyph.add(new Option(title, key));
      }

      glyph.onchange = () => {
        selected.icon = glyph.value || originals.get(selected.id).icon;
        draw();
      };
    }

    function show(list, item = list[0]) {
      section.hidden = !item;
      selected = item;
      items = list;
      name.setCustomValidity('');

      if (!item) return;
      select.replaceChildren(...list.map(({ id, name }, i) => new Option(`${i + 1}. ${name}`, id)));
      select.value = item.id;
      name.value = item.name;
      name.placeholder = originals.get(item.id).name;
      if (glyph) glyph.value = item.icon ?? '';
      buttons[0].setAttribute('aria-disabled', item === list[0]);
      buttons[1].setAttribute('aria-disabled', item === list.at(-1));
    }

    name.oninput = () => {
      const value = name.value.trim() || name.placeholder;
      name.setCustomValidity(printable(value) ? '' : 'Use printable characters only.');

      if (!name.validity.valid) return;
      selected.name = value;
      select.selectedOptions[0].textContent = `${select.selectedIndex + 1}. ${value}`;
    };

    select.onchange = () => {
      if (valid()) choose(items[select.selectedIndex]);
      else select.value = selected.id;
    };

    buttons.forEach((button, i) => {
      button.onclick = () => {
        if (button.getAttribute('aria-disabled') === 'true' || !valid()) return;
        const other = items[select.selectedIndex + (i ? 1 : -1)];
        const all = items === draft.rooms ? draft.rooms : draft.devices;
        const a = all.indexOf(selected), b = all.indexOf(other);
        [all[a], all[b]] = [other, selected];
        update(room, fixture);
        label(status, `Moved to position ${select.selectedIndex + 1} of ${items.length}.`);
      };
    });

    return show;
  }

  const valid = () => [...fields.querySelectorAll('input')].every(input => input.reportValidity());
  const showRoom = picker(fields.firstElementChild, base.rooms, item => update(item));
  const showFixture = picker(fields.lastElementChild, base.devices, item => update(room, item));

  function update(group = draft.rooms[0], device) {
    room = group;
    const members = draft.devices.filter(d => d.room === room.id);
    fixture = device ?? members[0];
    showRoom(draft.rooms, room);
    showFixture(members, fixture);
    draw();
  }

  function draw() {
    const editing = summary.hidden;
    const movable = fixture && !fixture.audio;
    plan.disabled = !editing || !movable;
    find('#layout-hint').hidden = plan.disabled;
    find('.layout-pin-tools').hidden = !editing;
    const pins = index(draft.pins);
    const current = pins.get(fixture?.id);
    unplace.hidden = !movable;
    unplace.disabled = !current;
    label(output, !movable ? 'No light selected' : current ?
      `Left ${+(current.x * 100).toFixed(1)}% · Top ${+(current.y * 100).toFixed(1)}%` : 'Not placed');

    for (const mark of plan.querySelectorAll('.layout-mark')) mark.remove();
    summary.replaceChildren();
    let count = 0;

    function drawItem(item) {
      const pin = pins.get(item.id);

      if (pin) count++;

      if (!editing) summary.append(element('p', '', `${pin ? count : 'List only'} · ${item.name}`));

      if (!pin) return;
      const mark = element('span', 'layout-mark');
      mark.setAttribute('aria-hidden', 'true');

      if (editing && pin === current) {
        mark.classList.add('selected');
        mark.innerHTML = symbol(item.icon ?? 'bulb');
      } else if (!editing) mark.textContent = count;
      mark.style.left = `${pin.x * 100}%`;
      mark.style.top = `${pin.y * 100}%`;
      plan.append(mark);
    }

    if (editing) draft.devices.forEach(drawItem);
    else {
      const groups = new Map(draft.rooms.map(group => [group.id, []]));

      for (const device of draft.devices) groups.get(device.room).push(device);

      for (const group of draft.rooms) {
        summary.append(element('h3', '', group.name));
        groups.get(group.id).forEach(drawItem);
      }
    }
  }

  function place(x, y) {
    const id = fixture.id;
    const clamp = n => Math.round(Math.max(0, Math.min(1, n)) * 10000) / 10000;
    const pin = { id, x: clamp(x), y: clamp(y) };

    if (draft.pins.some(p => p.id !== id && p.x === pin.x && p.y === pin.y)) {
      label(status, 'Another pin is here. Choose a different spot.');

      return;
    }

    draft.pins = draft.pins.filter(p => p.id !== id);
    draft.pins.push(pin);
    label(status, '');
    draw();
  }

  plan.onclick = event => {
    if (!event.detail) return place(.5, .5);
    const rect = picture.getBoundingClientRect();
    place((event.clientX - rect.left) / rect.width, (event.clientY - rect.top) / rect.height);
  };

  plan.onkeydown = event => {
    const delta = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];

    if (!delta) return;
    event.preventDefault();
    const pin = draft.pins.find(p => p.id === fixture.id);
    const step = event.shiftKey ? .05 : .01;
    place((pin?.x ?? .5) + delta[0] * step, (pin?.y ?? .5) + delta[1] * step);
  };

  unplace.onclick = () => {
    draft.pins = draft.pins.filter(p => p.id !== fixture.id);
    plan.focus();
    draw();
  };

  function mode(editing) {
    fields.hidden = !editing;
    summary.hidden = editing;
    preview.innerHTML = editing ? `${icon('eye')}Preview` : `${icon('pin')}Edit`;
    label(find('h2'), editing ? 'Edit layout' : 'Layout preview');
    dialog.scrollTop = 0;
  }

  preview.onclick = () => {
    if (!valid()) return;
    mode(!summary.hidden);
    draw();
    find('[data-cancel]').focus({ preventScroll: true });
  };

  function replace(layout, message) {
    draft = layout;
    mode(true);
    update();
    label(status, message);
  }

  find('[data-reset]').onclick = () => replace(structuredClone(base), 'Original layout restored in draft. Save to keep it.');
  find('[data-cancel]').onclick = () => dialog.close();
  const saveButton = find('[data-save]');
  let temporary = false;
  saveButton.onclick = () => {
    if (!valid()) return;

    const error = save(draft, temporary, () => {
      temporary = true;
      label(saveButton, 'Apply until reload');
    });

    if (error) label(status, error);
  };

  update();

  if (icons) return dialog;

  find('[data-export]').onclick = () => {
    if (!valid()) return;
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([preferences(draft, digest)], { type: 'application/json' }));
    link.download = 'display-preferences.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };

  const file = find('[type=file]');
  find('[data-import]').onclick = () => file.click();
  file.onchange = async () => {
    const source = file.files[0];
    file.value = '';

    if (!source) return;
    label(status, 'Reading layout…');
    fields.inert = true;
    plan.inert = true;
    unplace.inert = true;

    for (const button of dialog.querySelectorAll('.layout-actions button')) button.disabled = true;
    const text = source.size <= limit ? await source.text().catch(() => null) : null;

    if (!dialog.open) return;
    fields.inert = plan.inert = unplace.inert = false;

    for (const button of dialog.querySelectorAll('.layout-actions button')) button.disabled = false;
    const layout = text && decode(text, base, digest);

    if (layout) replace(layout, 'Imported into draft. Save to keep it.');
    else label(status, 'Invalid layout or wrong plan or devices. Draft unchanged.');
  };

  return dialog;
}
