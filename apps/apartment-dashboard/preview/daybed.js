const teak = '#a76943';
const clay = '#bd6949';
const linen = '#f3e9d6';
const moss = '#69745b';
const graphite = '#393b36';
const porcelain = '#fffaf0';
const brass = '#bd9159';

export function daybed(g) {
  g.shadow(0, 0.003, 1.025, 1.1, 2.05);
  g.box('#70452f', 0, 0.07, 1.03, 0.9, 0.14, 1.78);
  g.pad('#bc9877', 0, 0.225, 1.04, 1.08, 0.19, 2);
  g.pad('#d2af8d', 0, 0.5, 0.07, 1.1, 0.8, 0.14);
  g.pad(linen, 0, 0.42, 1.08, 1, 0.21, 1.9);
  g.pad('#fff6e6', 0, 0.625, 0.356, 0.79, 0.21, 0.41, 0.035);
  g.pad(clay, -0.09, 0.655, 0.635, 0.45, 0.26, 0.22, -0.12);
  g.pad('#e7d6bc', 0, 0.574, 1.38, 1.04, 0.11, 1.31);
  g.pad(linen, 0, 0.658, 0.85, 1.04, 0.066, 0.24);

  // Fold the wool back on itself and let one end fall over the right rail.
  g.pad(moss, 0.025, 0.655, 1.666, 1.05, 0.06, 0.56);
  g.pad(moss, 0.52, 0.507, 1.666, 0.06, 0.304, 0.55);
  g.pad('#899372', 0.025, 0.707, 1.503, 1.04, 0.054, 0.22);
  g.box('#d8c69e', 0.025, 0.735, 1.538, 0.94, 0.005, 0.022);
}

function terraceChair(g, side) {
  const z = 1.3 + side * 0.55;
  const back = z + side * 0.18;

  g.shadow(0, 0.003, z, 0.64, 0.61);

  for (const x of [-0.177, 0.177]) {
    g.box(teak, x, 0.38, back, 0.036, 0.76, 0.036);
    g.box(teak, x, 0.21, z - side * 0.15, 0.036, 0.42, 0.036);
  }

  g.box(teak, 0, 0.415, z, 0.43, 0.05, 0.39);
  g.pad(clay, 0, 0.466, z - side * 0.018, 0.42, 0.062, 0.36);
  g.pad(teak, 0, 0.745, back, 0.45, 0.15, 0.054);
}

export function terrace(g) {
  g.plant(-0.29, 0, 0.32, 0.76);
  g.plant(0.31, 0, 2.32, 0.63);
  terraceChair(g, -1);
  terraceChair(g, 1);
  g.shadow(0, 0.003, 1.3, 0.84, 0.84);
  g.cylinder(graphite, 0, 0.02, 1.3, 0.39, 0.04);
  g.cylinder(graphite, 0, 0.365, 1.3, 0.065, 0.65);
  g.cylinder(teak, 0, 0.703, 1.3, 0.65, 0.04);
  g.cylinder(linen, 0, 0.73, 1.3, 0.62, 0.014);
  g.cylinder(moss, -0.1, 0.782, 1.4, 0.11, 0.09);
  g.cylinder('#55392a', -0.1, 0.828, 1.4, 0.084, 0.004);
}

export function washroom(g) {
  // A small six-tile mat in front of the vanity.
  g.box(linen, 0.47, 0.009, 0.845, 0.72, 0.018, 0.48);

  for (const x of [0.235, 0.47, 0.705]) {
    for (const z of [0.728, 0.962]) {
      g.box('#91a79c', x, 0.021, z, 0.218, 0.008, 0.218);
    }
  }

  g.shadow(0.47, 0.003, 0.3, 0.94, 0.6);
  g.box('#77523b', 0.47, 0.1, 0.24, 0.68, 0.2, 0.39);
  g.box('#bd8c61', 0.47, 0.47, 0.26, 0.82, 0.56, 0.47);
  g.box(brass, 0.47, 0.65, 0.51, 0.25, 0.025, 0.04);
  g.box('#d6c8b4', 0.47, 0.775, 0.265, 0.86, 0.05, 0.52);
  g.ball(porcelain, 0.47, 0.864, 0.305, 0.57, 0.2, 0.36);
  g.cylinder(porcelain, 0.47, 0.94, 0.305, 0.57, 0.056, 0.36);
  g.cylinder('#c1d1cb', 0.47, 0.968, 0.305, 0.48, 0.006, 0.28);
  g.cylinder(brass, 0.47, 0.923, 0.08, 0.045, 0.246);
  g.box(brass, 0.47, 1.035, 0.153, 0.045, 0.035, 0.16);

  g.shadow(0.78, 0.003, 1.45, 0.68, 0.8);
  g.pad(porcelain, 0.78, 0.39, 1.725, 0.43, 0.78, 0.2);
  g.cylinder(brass, 0.78, 0.782, 1.725, 0.066, 0.012);
  g.cylinder('#e6e1d6', 0.78, 0.16, 1.476, 0.31, 0.32, 0.39);
  g.ball(porcelain, 0.78, 0.315, 1.426, 0.403, 0.24, 0.53);
  g.cylinder('#c4c9c1', 0.78, 0.41, 1.426, 0.4, 0.038, 0.53);
  g.cylinder(porcelain, 0.78, 0.446, 1.426, 0.41, 0.044, 0.54);
}
