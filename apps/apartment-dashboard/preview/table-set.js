const walnut = '#70452f';
const linen = '#efdec1';
const brass = '#c49858';
const clay = '#b96b4b';
const sage = '#82917b';

function flatweave(g) {
  g.shadow(0, 0.002, 0, 3.3, 2.36);
  g.box('#c7a780', 0, 0.009, 0, 3.2, 0.018, 2.26);
  g.box(linen, 0, 0.02, 0, 3.14, 0.004, 2.2);

  for (const side of [-1, 1]) {
    g.box(clay, side * 1.48, 0.024, 0, 0.054, 0.004, 2.2);
    g.box(walnut, side * 1.41, 0.024, 0, 0.022, 0.004, 2.2);

    for (let i = -6; i <= 6; i++) {
      g.box('#e2cca9', side * 1.625, 0.007, i * 0.17, 0.05, 0.014, 0.09);
    }
  }
}

function chair(g, x, side) {
  const z = side * 0.74;
  g.shadow(x, 0.026, z, 0.76, 0.79);
  g.cylinder(walnut, x, 0.399, z, 0.51, 0.054, 0.48);
  g.cylinder('#c98b62', x, 0.461, z, 0.49, 0.07, 0.46);

  // The rear legs carry the turned ends of the bentwood back.
  for (const hand of [-1, 1]) {
    const post = x + hand * 0.165;
    g.cylinder(walnut, post, 0.197, side * 0.61, 0.042, 0.35);
    g.cylinder(walnut, post, 0.38, side * 0.915, 0.042, 0.716);
    g.pad(walnut, post, 0.77, side * 0.91, 0.204, 0.15, 0.066, hand * side * 0.69);
  }

  g.pad(walnut, x, 0.77, side * 0.972, 0.218, 0.15, 0.066);
}

function placeSetting(g, x, side) {
  const z = side * 0.303;
  g.shadow(x, 0.783, z, 0.45, 0.39);
  g.cylinder('#fff3de', x, 0.795, z, 0.31, 0.03);
  g.cylinder('#e6d9c3', x, 0.813, z, 0.224, 0.006);
  g.box(sage, x, 0.825, z, 0.095, 0.018, 0.24, 0.24);

  for (const dx of [-0.205, 0.205]) {
    g.box(brass, x + dx, 0.788, z, 0.024, 0.016, 0.23);
  }
}

function centerpiece(g) {
  g.shadow(0, 0.795, 0, 0.39, 0.24);
  g.ball(clay, 0, 0.884, 0, 0.205, 0.196, 0.205);
  g.cylinder(clay, 0, 0.998, 0, 0.094, 0.088);
  g.cylinder('#536449', 0, 1.084, 0, 0.025, 0.094);
  g.ball('#536449', -0.105, 1.093, -0.045, 0.252, 0.047, 0.102, -0.4);
  g.ball('#69745b', 0.084, 1.107, -0.068, 0.244, 0.058, 0.112, 0.68);
  g.ball(sage, 0.104, 1.131, 0.048, 0.257, 0.056, 0.112, -0.43);
  g.ball('#94a17b', -0.054, 1.147, 0.064, 0.202, 0.063, 0.09, 0.87);
}

export function dining(g) {
  flatweave(g);
  g.shadow(0, 0.026, 0, 2.94, 1.57);
  g.pad(walnut, 0, 0.74, 0, 2.48, 0.08, 1.04);
  g.box(linen, 0, 0.786, 0, 2.5, 0.012, 0.248);

  for (const side of [-1, 1]) {
    g.box(walnut, side * 0.39, 0.361, 0, 0.104, 0.678, 0.7);
    g.box(linen, side * 1.244, 0.67, 0, 0.012, 0.22, 0.248);
    g.box(clay, side * 1.154, 0.794, 0, 0.035, 0.004, 0.248);

    for (const x of [-0.78, 0, 0.78]) {
      chair(g, x, side);
      placeSetting(g, x, side);
    }
  }

  centerpiece(g);
}

export function kitchenette(g) {
  const stone = '#e6d9c3';
  g.shadow(0, 0.003, 0.31, 2.4, 0.62);
  g.box('#494c41', 0, 0.05, 0.27, 2.29, 0.1, 0.5);
  g.box('#5b6656', 0, 0.48, 0.277, 2.38, 0.76, 0.554);

  for (const x of [-0.9, -0.3, 0.3, 0.9]) {
    g.box(sage, x, 0.48, 0.574, 0.584, 0.748, 0.04);
    g.box(brass, x, 0.788, 0.606, 0.19, 0.024, 0.024);
  }

  // Four stone edges leave the basin recessed below the worktop.
  g.box(stone, 0, 0.89, 0.07, 2.4, 0.06, 0.14);
  g.box(stone, 0, 0.89, 0.58, 2.4, 0.06, 0.08);
  g.box(stone, -0.9, 0.89, 0.34, 0.6, 0.06, 0.4);
  g.box(stone, 0.6, 0.89, 0.34, 1.2, 0.06, 0.4);
  g.box('#313b39', -0.3, 0.865, 0.34, 0.6, 0.01, 0.4);
  g.cylinder('#91998d', -0.3, 0.873, 0.26, 0.066, 0.006);
  g.cylinder(brass, -0.3, 1.057, 0.078, 0.036, 0.274);
  g.box(brass, -0.3, 1.212, 0.18, 0.036, 0.036, 0.24);
  g.cylinder(brass, -0.3, 1.161, 0.282, 0.036, 0.066);
}
