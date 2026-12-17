import { render as atlas } from './atlas.js';
import { render as switchboard } from './switchboard.js';
import { render as daylight } from './daylight.js';
import { start } from './home.js';

const variants = [atlas, switchboard, daylight];
const picker = document.querySelector('.proto-picker');
const highlight = picker.querySelector('.proto-picker-highlight');
const items = [...picker.querySelectorAll('.proto-picker-item')];
let current = 0;
const paint = start(state => state.loading ? '<progress aria-label="Loading home"></progress>' : variants[current](state));

function moveHighlight() {
  const item = items[current];
  highlight.style.width = `${item.offsetWidth}px`;
  highlight.style.transform = `translateX(${item.offsetLeft}px)`;
}

function setActive(i) {
  current = i;
  items.forEach((el, j) => {
    el.toggleAttribute('data-active', j === i);
    if (i === j) el.setAttribute('aria-current', 'true');
    else el.removeAttribute('aria-current');
  });
  document.documentElement.dataset.scheme = items[i].textContent.toLowerCase();
  moveHighlight();
  const url = new URL(location.href);
  url.searchParams.set('v', i + 1);
  history.replaceState(null, '', url);
  paint(false);
  window.scrollTo(0, 0);
}

items.forEach((item, i) => item.addEventListener('click', () => setActive(i)));
window.addEventListener('resize', moveHighlight);
document.addEventListener('keydown', e => {
  if (document.querySelector('dialog').open || e.target.matches('input,textarea,select') || e.target.isContentEditable || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (/^[123]$/.test(e.key)) setActive(Number(e.key) - 1);
  else if (e.key === 'ArrowRight') setActive((current + 1) % variants.length);
  else if (e.key === 'ArrowLeft') setActive((current + variants.length - 1) % variants.length);
  else if (e.key === 'r') paint(false);
});

const requested = Number(new URLSearchParams(location.search).get('v'));
setActive(Number.isInteger(requested) && requested >= 1 && requested <= variants.length ? requested - 1 : 0);
requestAnimationFrame(() => requestAnimationFrame(() => picker.setAttribute('data-ready', '')));
