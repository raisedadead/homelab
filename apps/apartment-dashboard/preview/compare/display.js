import { render as atlas } from './atlas.js';
import { render as daylight } from './daylight.js';
import { start } from './home.js';

const dialog = document.querySelector('dialog');
const stage = document.querySelector('#stage');
const idleMs = 90_000;
let controls = false;
let timer;
const paint = start(state => {
  document.documentElement.dataset.scheme = controls ? 'atlas' : 'daylight';
  document.title = controls ? 'Room controls | Demo' : 'Home overview | Demo';
  if (state.loading) return '<div class="waiting"><progress aria-label="Loading home"></progress>Connecting</div>';
  return controls ? atlas(state, true) : daylight(state, true);
}, navigate);

function navigate(enter, room) {
  controls = enter;
  paint(false);
  window.scrollTo(0, 0);
  const target = stage.querySelector(enter ? '#at-title' : `[data-enter="${room}"]`);
  target?.focus({ preventScroll: true });
  armIdle();
}

function rest() {
  clearTimeout(timer);
  if (!controls && !dialog.open) return;
  controls = false;
  if (dialog.open) dialog.close();
  else paint(false);
  window.scrollTo(0, 0);
}

// A single deadline, not an idle render loop. Never leave a private panel visible on return.
function armIdle() {
  clearTimeout(timer);
  if (controls || dialog.open) timer = setTimeout(rest, idleMs);
}

for (const type of ['click', 'input', 'keydown', 'scroll', 'pointerdown', 'pointerup']) {
  document.addEventListener(type, armIdle, { passive: true });
}
document.addEventListener('visibilitychange', () => { if (document.hidden) rest(); });
window.addEventListener('pagehide', rest);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !dialog.open && controls) stage.querySelector('[data-rest]')?.click();
});
paint(false);
