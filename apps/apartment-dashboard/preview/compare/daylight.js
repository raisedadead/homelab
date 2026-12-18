import { icon, text } from '../../shared/ui.js';

import { lake } from '../../shared/lake.js';

function roomButton(room, devices, offline, display) {
  let lights = 0;
  let missing = 0;
  let playing = false;
  for (const device of devices) {
    if (device.room !== room.id) continue;
    if (device.unavailable) missing++;
    else if (device.audio) playing ||= device.on && !device.muted;
    else if (device.on) lights++;
  }
  const lighting = lights ? `${lights} light${lights === 1 ? '' : 's'} on` : 'Lights off';
  const status = offline ? 'Offline' : missing ? `${missing} unavailable` : lighting;
  const music = !offline && playing;
  return `<button type="button" data-${display ? 'enter' : 'inspect'}="${text(room.id)}"
    aria-label="${text(room.name)}, ${status}${music ? ', music playing' : ''}">
    ${icon(room.icon)}
    <span>${text(room.name)}<span class="dl-state${missing && !offline ? ' dl-alert' : ''}">
      ${missing && !offline ? icon('alert') : ''}${status}${music ? icon('music') : ''}
    </span></span>
  </button>`;
}

function listButton(id, glyph, label, items) {
  const count = items.reduce((total, item) => total + !item.done, 0);
  return `<button type="button" data-open="${id}" aria-label="${label}, ${count} remaining">
    ${icon(glyph)}<span class="dl-label">${label}</span><span class="dl-count">${count}</span>
  </button>`;
}

export function render(s, display = false) {
  const { temp, condition, high, low } = s.weather;
  const events = s.events.length;
  const schedule = events ? `${events} event${events === 1 ? '' : 's'}` : 'No events';
  const theme = s.day ? 'night' : 'day';
  return `<div class="daylight">
    <div class="dl-sky">
      ${lake}
      <div class="dl-bounds">
        <header class="dl-tools">
          <button type="button" data-open="calendar" aria-label="Calendar, ${text(s.date)}, ${schedule}">
            ${icon('calendar')}<span>${text(s.date)}</span><span class="dl-schedule">${schedule}</span>
          </button>
          ${listButton('reminders', 'reminder', 'Reminders', s.reminders)}
          ${listButton('shopping', 'bag', 'Shopping', s.shopping)}
          <button type="button" data-open="camera" aria-label="Camera" title="Camera">${icon('camera')}</button>
          ${display ? `<button type="button" data-open="demo" aria-label="Demo settings">${icon('settings')}</button>` : ''}
          <button type="button" data-theme-toggle aria-label="Switch to ${theme} mode" title="Switch to ${theme} mode">${icon(s.day ? 'moon' : 'sun')}</button>
        </header>
        <time data-clock>${text(s.time)}</time>
        <button class="dl-weather" type="button" data-open="weather"
          aria-label="Weather, ${text(temp)} degrees, ${text(condition)}, high ${text(high)}, low ${text(low)}">
          ${icon('cloud')}<span class="dl-temp">${text(temp)}°</span>
          <span>${text(condition)}<span class="dl-range"><span>High ${text(high)}°</span><span>Low ${text(low)}°</span></span></span>
        </button>
      </div>
    </div>
    <nav class="dl-bounds dl-home" aria-label="Home controls">
      <div class="dl-rooms">${s.rooms.map(room => roomButton(room, s.devices, s.offline, display)).join('')}</div>
      <div class="dl-actions">
        ${display ? `<button type="button" data-enter="">${icon('home')}Floor plan</button>` : `<button type="button" data-open="rooms">${icon('home')}All rooms</button>`}
        <button type="button" data-open="scenes">${icon('scene')}<span>Scenes<span class="dl-state">Whole home</span></span></button>
      </div>
    </nav>
  </div>`;
}
