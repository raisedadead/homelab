import { icon, text } from '../../shared/ui.js';

const disabled = blocked => blocked ? 'disabled' : '';
const row = (symbol, label, value = '') => `<div class="line">${icon(symbol)}<span>${text(label)}</span>${text(value)}</div>`;
const link = (action, symbol, label, value = '') => `<button class="line" ${action}>${icon(symbol)}<span>${text(label)}</span>${text(value)}${icon('next')}</button>`;

function reading(d) {
  if (d.unavailable) return 'Unavailable';
  if (d.audio) return d.muted ? 'Muted' : d.on ? `Playing, ${d.level}%` : 'Paused';
  return d.on ? `${d.level}%` : 'Off';
}

function choices(items, action, offline) {
  return `<div class="choices">${items.map(item => `<button data-${action}="${item.id}" ${disabled(offline)}>${icon(item.icon)}${item.name}</button>`).join('')}</div>`;
}

function deviceDetails(d, offline) {
  const off = disabled(offline || d.unavailable);
  const value = d.audio ? 'Volume' : 'Brightness';
  return `<button class="line" data-toggle="${d.id}" aria-pressed="${d.on}" ${off}>
      ${icon(d.audio ? d.on ? 'pause' : 'play' : 'power')}<span>${d.audio ? d.on ? 'Pause' : 'Play' : d.on ? 'Turn off' : 'Turn on'}</span>${reading(d)}
    </button>${d.unavailable ? '' : `
    <label class="line" for="level">${icon(d.audio ? 'volume' : 'sun')}<span>${value}</span><output data-level="${d.id}">${d.level}%</output></label>
    <input id="level" type="range" data-dim="${d.id}" value="${d.level}" min="${d.audio ? 0 : 1}" max="100" ${off}>
    ${d.audio ? `<button class="line" data-mute="${d.id}" ${off}>${icon('mute')}${d.muted ? 'Unmute' : 'Mute'}</button>` : `
      <label class="line">${icon('bulb')}<span>Light colour</span><input type="color" value="${d.color}" data-color="${d.id}" ${off}></label>`}`}`;
}

function checklist(s, key) {
  const items = s[key];
  const off = disabled(s.offline);
  return `<form data-add="${key}"><input name="item" maxlength="120" required pattern=".*\\S.*" aria-label="New item" placeholder="${key === 'shopping' ? 'New item' : 'New reminder'}" ${off}>
    <button aria-label="Add" ${off}>${icon('plus')}</button></form>
    ${items.length ? items.map(({ name, done, due }, i) => `<button class="line" data-list="${key}" data-item="${i}" aria-pressed="${done}" ${off}>
      ${icon(done ? 'check' : 'clock')}<span>${done ? `<s>${text(name)}</s>` : text(name)}</span>${done ? 'Done' : due || ''}</button>`).join('') : row('check', 'All clear')}`;
}

// A still generated only on request, not a stream or a connection to a camera.
function camera(s) {
  if (s.offline) return row('offline', 'Camera offline');
  if (s.denied) return row('lock', 'Access denied') + link('data-open="demo"', 'settings', 'Demo settings');
  return `<svg viewBox="0 0 400 225" role="img" aria-label="Fictional entrance, closed door and plant" class="still">
    <path fill="var(--muted)" d="M0 0H400V225H0Z"/><path fill="var(--line)" d="M0 0H86V175L0 225ZM400 0H322V175L400 225ZM0 225L86 175H322L400 225Z"/>
    <path fill="var(--bg)" d="M144 14H255V175H144ZM107 150H136L132 175H111ZM121 152Q92 144 96 121Q115 123 121 147Q121 118 142 115Q145 138 121 152Z"/>
    <path fill="var(--panel)" d="M151 20H248V174H151Z"/><path fill="var(--ink)" d="M235 96H240V115H235ZM138 183H258L274 202H120Z"/>
  </svg>${row('camera', 'Sample still', s.time)}`;
}

function detail(s, key, id) {
  const devices = s.devices.filter(d => d.room === id);
  switch (key) {
    case 'rooms': return ['Rooms', s.rooms.map(r => {
      const lights = s.devices.filter(d => d.room === r.id && !d.audio && !d.unavailable && d.on);
      return link(`data-inspect="${r.id}"`, r.icon, r.name, `${lights.length} on`);
    }).join('') + link('data-open="devices"', 'list', 'All devices')];
    case 'inspect': return [s.rooms.find(r => r.id === id).name, choices(s.presets, 'preset', s.offline) + devices.map(deviceLink).join('')];
    case 'devices': return ['All devices', s.devices.map(deviceLink).join('')];
    case 'speaker': return ['Speakers', s.devices.filter(d => d.audio).map(deviceLink).join('')];
    case 'device': {
      const device = s.devices.find(d => d.id === id);
      return [device.name, deviceDetails(device, s.offline)];
    }
    case 'scenes': return ['Whole home', choices(s.scenes, 'scene', s.offline) + link('data-open="automation"', 'home', 'Apple Home')];
    case 'automation': return ['Apple Home', row('scene', 'Scenes', 'Not imported') + row('clock', 'Automations', 'Not imported')];
    case 'weather': return [`${s.weather.temp}°C`, row('cloud', s.weather.condition, `${s.weather.high}° / ${s.weather.low}°`) + row('sun', 'Friday', '26° / 16°') + row('rain', 'Saturday', '22° / 15°')];
    case 'calendar': return [s.date, s.events.length ? s.events.map(e => row('calendar', e.name, e.time)).join('') : row('calendar', 'No events today')];
    case 'shopping': return ['Shopping', checklist(s, key)];
    case 'reminders': return ['Reminders', checklist(s, key)];
    case 'camera': return ['Entrance', camera(s)];
    case 'demo': return ['Fictional home', `<button class="line" data-sim="offline">${icon('offline')}${s.offline ? 'Reconnect' : 'Disconnect'}</button>
      <button class="line" data-sim="denied">${icon('lock')}${s.denied ? 'Allow sample camera' : 'Deny camera'}</button>
      <button class="line" data-sim="empty">${icon('list')}Empty lists and calendar</button>
      <button class="line" data-sim="long">${icon('bulb')}Long device names</button>
      <button class="line" data-sim="failure">${icon('alert')}${s.failSave ? 'Allow list saves' : 'Fail next list save'}</button>
      <button class="line" data-sim="loading">${icon('refresh')}Replay connection</button>
      <button class="line" data-sim="reset">${icon('refresh')}Reset household</button>`];
  }
}

function deviceLink(d) {
  return link(`data-device="${d.id}"`, d.icon, d.name, reading(d));
}

export function panel(s, stack) {
  const { key, id } = stack.at(-1);
  const [title, content] = detail(s, key, id);
  return `<header>${stack.length > 1 ? `<button data-back aria-label="Back">${icon('back')}</button>` : ''}
    <h1 id="detail-title">${text(title)}</h1><form method="dialog"><button aria-label="Close" autofocus>${icon('close')}</button></form></header>
    ${s.offline ? row('offline', 'Offline — last readings') : ''}${content}<output class="result"></output>`;
}
