import { coffeeTable, livingRug, sofa } from './day-rooms.js';
import { bedroom, deskChair, writingDesk } from './night-rooms.js';
import { daybed, terrace, washroom } from './daybed.js';
import { dining, kitchenette } from './table-set.js';

const oak = '#bb8759';
const walnut = '#724a35';
const porcelain = '#f6ebd6';

const finishes = {
  wood: ['#ddbd98', '#e3c4a1', '#d9b995', '#e5c7a4', '#dfc19d'],
  stone: ['#d7cebc', '#d1c9ba', '#d9d1c1'],
  deck: ['#ad805b', '#bf906d', '#bd8763'],
};

// Transform a furniture vignette into the room's coordinates before instancing.
function position(g, x, z, turns = 0, scale = 1) {
  const angle = turns * Math.PI / 2;
  const c = Math.cos(angle) * scale;
  const s = Math.sin(angle) * scale;

  const solid = draw => (color, u, y, v, w, h, d = w, yaw = 0, tilt = 0) =>
    draw(color, x + u*c + v*s, y*scale, z + v*c - u*s, w*scale, h*scale, d*scale, yaw + angle, tilt);

  const cylinder = solid(g.cylinder);

  return {
    box: solid(g.box), pad: solid(g.pad), ball: solid(g.ball), cylinder,
    glow: (_, u, y, v, w, h) => cylinder('#ffe1ac', u, y, v, w, h),
    shadow: (u, y, v, w, d, yaw = 0) => g.shadow(x + u*c + v*s, y*scale, z + v*c - u*s, w*scale, d*scale, yaw + angle),
    plant: (u, y, v, h) => g.plant(x + u*c + v*s, y*scale, z + v*c - u*s, h*scale),
  };
}

function lounge(g) {
  livingRug(g);
  sofa(g);
  coffeeTable(g);
  g.shadow(3.14, 0.028, 1.53, 1.05, 1.18);
  g.box(walnut, 3.14, 0.13, 1.54, 0.72, 0.18, 0.7);
  g.pad('#ecd9bc', 3.14, 0.34, 1.54, 0.88, 0.33, 0.78);
  g.pad('#b46444', 3.14, 0.54, 1.54, 0.77, 0.06, 0.33);
  g.cylinder(walnut, 0.47, 0.035, 0.5, 0.39, 0.07);
  g.cylinder('#b98c4c', 0.47, 0.72, 0.5, 0.04, 1.37);
  g.cylinder('#ffe4b8', 0.47, 1.47, 0.5, 0.48, 0.38);
}

function desk(g) {
  const station = position(g, -2.9, 0);

  g.box('#879479', 0, 0.012, 1.52, 2.37, 0.024, 1.64);
  g.box('#e7dcbf', 0, 0.027, 2.2, 2.37, 0.005, 0.05);
  writingDesk(station);
  deskChair(station);
  g.plant(-0.83, 0.77, 0.53, 0.42);
}

function shelf(g) {
  g.shadow(0, 0.005, 0, 1.97, 0.75);
  g.box(walnut, 0, 0.32, 0, 1.78, 0.56, 0.42);
  g.box(oak, 0, 0.63, 0, 1.82, 0.06, 0.45);

  for (const x of [-0.58, 0, 0.58]) {
    g.box('#b17d54', x, 0.35, 0.22, 0.55, 0.45, 0.024);
    g.box('#cba366', x, 0.45, 0.245, 0.16, 0.025, 0.025);
  }

  g.box('#485949', -0.45, 0.696, 0, 0.4, 0.07, 0.3);
  g.box(porcelain, -0.42, 0.767, 0, 0.35, 0.07, 0.26, 0.1);
  g.plant(0.56, 0.66, 0, 0.61);
}

function consoleTable(g) {
  shelf(position(g, 0.21, 0.91, 1));
  g.box('#262d30', 0.15, 1.24, 0.92, 0.09, 0.87, 1.51);
  g.box('#36474b', 0.199, 1.24, 0.92, 0.012, 0.79, 1.43);
}

function chair(g) {
  g.shadow(0, 0.008, 0, 1.2, 1.1);
  g.box(walnut, 0, 0.17, 0, 0.74, 0.29, 0.71);
  g.pad('#bf7953', 0, 0.44, 0, 0.82, 0.26, 0.77);
  g.pad('#ad6046', -0.35, 0.67, 0, 0.21, 0.65, 0.84);
  g.pad(porcelain, -0.14, 0.72, 0.08, 0.24, 0.32, 0.46, -0.18);
}

function counter(g) {
  g.box('#8f9783', 0, 0.41, 0, 1.98, 0.82, 0.62);
  g.box('#eadbc3', 0, 0.86, 0, 2.02, 0.08, 0.67);
}

const pieces = { lounge, desk, bedroom, daybed, terrace, washroom, dining, kitchenette, counter, shelf, chair,
  console: consoleTable, planter: g => g.plant(0, 0, 0, 1) };

export function furnish(g, { rect, finish = 'wood', pieces: items = [] }) {
  const [left, top, right, bottom] = rect;
  const w = right - left;
  const d = bottom - top;
  const tones = finishes[finish];
  const tile = finish === 'stone';
  const rows = Math.max(1, Math.round(d / (tile ? 0.51 : 0.19)));
  const pitch = d / rows;
  const length = tile ? w / Math.max(1, Math.round(w / pitch)) : 1.8;

  g.box('#695343', left + w/2, -0.124, top + d/2, w, 0.2, d);
  g.box(tile ? '#b9ac98' : '#bc946f', left + w/2, -0.019, top + d/2, w, 0.01, d);

  for (let row = 0; row < rows; row++) {
    const start = tile ? 0 : -length * (row % 3) / 3;

    for (let i = 0; start + i*length < w - 0.001; i++) {
      const a = Math.max(0, start + i*length);
      const b = Math.min(w, start + (i+1)*length);

      if (b - a < 0.01) continue;
      g.box(tones[(row*7 + i*3 + row%2) % tones.length], left + (a+b)/2, -0.007,
        top + (row+0.5)*pitch, b-a-0.008, 0.014, pitch-0.008);
    }
  }

  for (const [name, ...pose] of items) pieces[name](position(g, ...pose));
}

export function architecture(g, plan) {
  for (const [x, z, endX, endZ, height] of plan.walls) {
    const w = Math.abs(endX-x) + 0.115;
    const d = Math.abs(endZ-z) + 0.115;
    const cx = (x+endX)/2;
    const cz = (z+endZ)/2;

    g.box('#e5d7bf', cx, (height-0.16)/2, cz, w, height+0.16, d);
    g.box('#fff0d8', cx, height+0.015, cz, w+0.006, 0.03, d+0.006);
    g.box('#c1a585', cx, 0.058, cz, w+0.036, 0.116, d+0.036);
  }

  for (const [x, z, width] of plan.windows) {
    g.box(walnut, x, 0.67, z+0.069, width, 0.68, 0.04);
    g.box('#94b1b3', x, 0.67, z+0.099, width-0.09, 0.58, 0.025);
    g.box(oak, x, 0.67, z+0.12, 0.045, 0.63, 0.03);
    g.box(oak, x, 0.33, z+0.12, width+0.12, 0.066, 0.16);
    g.box('#e6ceac', x, 0.96, z+0.12, width+0.1, 0.14, 0.14);
  }

  for (const [x, z, end] of plan.rails) {
    for (let at = z; at <= end; at += 0.31) g.box('#55534a', x, 0.49, at, 0.035, 0.63, 0.035);

    g.box(walnut, x, 0.8, (z+end)/2, 0.08, 0.066, end-z);
  }
}
