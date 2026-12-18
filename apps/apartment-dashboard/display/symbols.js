import { icon } from '../shared/ui.js';

function drawing(outline, emitter) {
  const light = emitter ? `<path class="emitter" fill="none" d="${emitter}"/>` : '';

  return `<svg aria-hidden="true" width="1.25em" height="1.25em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${light}<path fill="none" d="${outline}"/></svg>`;
}

const symbols = {
  home: icon('home'),
  photo: drawing('M2 4H22V20H2ZM5 7H19V17H5ZM5 16L10 11L14 15L16 13L19 16M15 10H15.5'),
  clock: drawing('M21 12A9 9 0 1 1 3 12A9 9 0 1 1 21 12M12 6V12L16 14'),
  screensaver: drawing(
    'M3 11V6Q3 4 5 4H20Q22 4 22 6V17Q22 19 20 19H14M10 14L15 9L22 16M9 8.5A1.5 1.5 0 1 1 6 8.5A1.5 1.5 0 1 1 9 8.5M11 18H2M6 14L2 18L6 22',
  ),
  devices: icon('list'),
  frame: drawing('M4 4H20Q22 4 22 6V18Q22 20 20 20H4Q2 20 2 18V6Q2 4 4 4ZM5 7H19V17H5Z'),
  close: icon('close'),
  power: icon('power'),
  wifi: drawing('M2 8Q12 -1 22 8M5 12Q12 5 19 12M8 16Q12 12 16 16M12 20V19.5'),
  exit: drawing('M10 3H4V21H10M9 12H22M17 7L22 12L17 17'),
  dim: drawing('M2 18H22M6 15A6 6 0 0 1 18 15M12 4V6M4 7L5.5 8.5M20 7L18.5 8.5M9 21H15'),
  gear: drawing(
    'M10 2H14L15 5L17 6L20 5L22 9L19.5 11V13L22 15L20 19L17 18L15 19L14 22H10L9 19L7 18L4 19L2 15L4.5 13V11L2 9L4 5L7 6L9 5ZM15 12A3 3 0 1 1 9 12A3 3 0 1 1 15 12Z',
  ),
  back: icon('back'),
  next: icon('next'),
  sun: icon('sun'),
  moon: icon('moon'),
  settings: icon('settings'),

  room: drawing('M3 21H6V3H18V21H21M6 3L14 5V19L6 21M11 12V12.5'),
  bed: drawing('M3 12V6Q3 4 5 4H19Q21 4 21 6V12M6 12V9Q6 8 7 8H11Q12 8 12 9V12M12 9Q12 8 13 8H17Q18 8 18 9V12M2 20V14Q2 12 4 12H20Q22 12 22 14V20M2 17H22'),
  dining: drawing('M4 3V8A3 3 0 0 0 10 8V3M7 3V8M7 11V21M19 21V3Q14 6 14 14H19'),
  sofa: icon('sofa'),
  desk: icon('desk'),
  diya: drawing(
    'M2 12Q12 16 22 12C20 17 17 20 12 20S4 17 2 12ZM9 21H15M5 6L6 7M19 6L18 7',
    'M12 2C12 5 9 6 9 8A3 3 0 0 0 15 8Q15 5 12 2Z',
  ),

  floorLamp: drawing('M12 10V22M7 22H17M16 10V13', 'M8 2H16L19 10H5Z'),
  bedside: drawing('M10 13C10 16 7 17 9 21H15C17 17 14 16 14 13M7 21H17', 'M7 3H17L20 13H4Z'),
  ceiling: drawing('M2 4H22M4 4V8H20V4M12 17V21M6 16L4 19M18 16L20 19', 'M5 8H19C19 16 5 16 5 8Z'),
  wall: drawing('M3 3V21M3 12H6V20H3M6 16H12Q15 16 15 13V12M12 12H18', 'M15 12A5 5 0 1 1 15 2A5 5 0 1 1 15 12Z'),
  panelLight: drawing(
    'M8 6V6.5M12 6V6.5M16 6V6.5M8 10V10.5M12 10V10.5M16 10V10.5M12 14V22M6 22L12 17L18 22',
    'M6 2H18Q20 2 20 4V12Q20 14 18 14H6Q4 14 4 12V4Q4 2 6 2Z',
  ),
  bulb: drawing('M9 19H15M10.5 22H13.5', 'M9 16C9 14 5 13 5 9A7 7 0 0 1 19 9C19 13 15 14 15 16Z'),
  speaker: icon('speaker'),
};

export function symbol(name) {
  return Object.hasOwn(symbols, name) ? symbols[name] : symbols.room;
}
