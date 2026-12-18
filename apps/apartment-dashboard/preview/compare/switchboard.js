import { icon, text } from '../../shared/ui.js';

function listKey(id, glyph, name, items) {
  const pending = items.reduce((n, item) => n + !item.done, 0);
  return `<button data-open="${id}" aria-label="${name}, ${pending} remaining">
    ${icon(glyph)}<span>${name}</span><b>${pending}</b>
  </button>`;
}

function header(s) {
  const degrees = `${text(s.weather.temp)}°`;
  const condition = text(s.weather.condition);
  return `<header class="sb-header">
    <button data-open="calendar" aria-labelledby="sb-calendar sb-clock sb-date">
      <span id="sb-calendar" hidden>Calendar</span>
      <time id="sb-clock" data-clock>${text(s.time)}</time><span id="sb-date">${text(s.date)}</span>
    </button>
    <button data-open="weather" aria-label="Weather, ${degrees}, ${condition}">
      ${icon('cloud')}<strong>${degrees}</strong><span>${condition}</span>
    </button>
    <div class="sb-shortcuts">
      ${listKey('shopping', 'bag', 'Shopping', s.shopping)}
      ${listKey('reminders', 'reminder', 'Reminders', s.reminders)}
      <button data-open="camera">${icon('camera')}Camera</button>
    </div>
    <button data-theme-toggle aria-label="Switch to ${s.day ? 'night' : 'day'} theme">
      ${icon(s.day ? 'moon' : 'sun')}
    </button>
  </header>`;
}

function roomSelector(s) {
  return `<section class="sb-rooms" aria-label="Room selector">
    <h1><button data-open="rooms">Rooms ${icon('next')}</button></h1>
    <div class="sb-selector">${s.rooms.map(room => {
      const selected = room.id === s.room;
      const warning = s.devices.some(d => d.room === room.id && d.unavailable);
      return `<button data-room="${text(room.id)}" aria-pressed="${selected}"
          aria-label="${text(room.name)}${warning ? ', device unavailable' : ''}">
        ${icon(room.icon)}${text(room.name)}
        ${warning ? `<span class="sb-alert">${icon('alert')}</span>` : ''}
      </button>`;
    }).join('')}</div>
  </section>`;
}

function channel(d, offline) {
  const id = text(d.id);
  const name = text(d.name);
  const parameter = d.audio ? 'Volume' : 'Brightness';
  const disabled = offline || d.unavailable ? 'disabled' : '';
  const state = d.audio ? (d.on ? 'Playing' : 'Paused') : (d.on ? 'On' : 'Off');
  const glyph = d.audio ? (d.on ? 'pause' : 'play') : 'power';
  const action = d.audio ? `${d.on ? 'Pause' : 'Play'} ${name}` : `${name} power`;
  return `<article class="sb-channel${d.on && !d.unavailable ? ' sb-on' : ''}" aria-label="${name}">
    <button class="sb-name" data-device="${id}" aria-label="${name} controls">
      ${icon(d.audio && d.muted ? 'mute' : d.icon)}${name}${icon('next')}
    </button>
    <div class="sb-reading">
      <span data-level="${id}">${d.unavailable ? '—' : `${d.level}%`}</span>
      ${d.audio && d.muted ? '<span>Muted</span>' : `<span class="sb-parameter">${parameter}</span>`}
    </div>
    <button class="sb-power" data-toggle="${id}" ${disabled}
        aria-label="${action}${d.unavailable ? ', unavailable' : ''}" ${d.audio ? '' : `aria-pressed="${d.on}"`}>
      <span>${icon(d.unavailable ? 'alert' : glyph)}</span>${d.unavailable ? 'Unavailable' : state}
    </button>
    <div class="sb-fader">
      <input type="range" min="${d.audio ? 0 : 1}" max="100" value="${d.level}" data-dim="${id}"
        aria-label="${name} ${parameter.toLowerCase()} in percent" ${disabled}>
    </div>
  </article>`;
}

export function render(s) {
  const room = s.rooms.find(r => r.id === s.room);
  const devices = s.devices.filter(d => d.room === s.room);
  const lit = devices.reduce((n, d) => n + (!d.audio && !d.unavailable && d.on), 0);
  const reading = `${lit} light${lit === 1 ? '' : 's'} on`;
  const disabled = s.offline ? 'disabled' : '';
  return `<div class="switchboard">
    ${header(s)}
    ${roomSelector(s)}
    <section class="sb-console" aria-label="${text(room.name)} controls">
      <div class="sb-tools">
        <h2><button data-inspect="${text(room.id)}" aria-label="${text(room.name)}, ${reading}">
          ${reading}${icon('next')}
        </button></h2>
        <div class="sb-presets" role="group" aria-label="${text(room.name)} lighting">
          ${s.presets.map(p => `<button data-preset="${text(p.id)}" ${disabled}
            aria-label="${text(p.name)}, ${text(room.name)} lights">${icon(p.icon)}${text(p.name)}</button>`).join('')}
        </div>
      </div>
      <div class="sb-bank">${devices.map(d => channel(d, s.offline)).join('')}</div>
    </section>
    <section class="sb-home" aria-label="Whole home lighting scenes">
      <h2><button data-open="scenes" aria-label="Whole home scenes">Whole home ${icon('next')}</button></h2>
      <div class="sb-scenes">${s.scenes.map(scene => `<button data-scene="${text(scene.id)}" ${disabled}
        aria-label="${text(scene.name)}, whole home lighting">${icon(scene.icon)}${text(scene.name)}</button>`).join('')}
      </div>
    </section>
  </div>`;
}
