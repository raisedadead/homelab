export function tone({ kelvin, color }) {
  if (kelvin != null) {
    if (kelvin < 2700) return 'Extra warm white';

    if (kelvin < 3500) return 'Warm white';

    if (kelvin < 4500) return 'Natural white';

    if (kelvin < 5500) return 'Cool white';

    return 'Daylight';
  }

  if (!color) return '';

  const value = parseInt(color.slice(1), 16);
  const r = value >> 16, g = (value >> 8) & 255, b = value & 255;
  const high = Math.max(r, g, b);
  const spread = high - Math.min(r, g, b);

  if (high < 16) return 'Black';

  if (spread < high * .1) return high >= 220 ? 'White' : 'Grey';

  // Hue in sixths of a turn, starting at red.
  const hue = high === r ? (g - b) / spread : high === g ? 2 + (b - r) / spread : 4 + (r - g) / spread;

  if (hue < -.2 || hue >= 4.9) return 'Pink';

  if (hue < .25) return 'Red';

  if (hue < .75) return 'Orange';

  if (hue < 1.25) return 'Yellow';

  if (hue < 2.65) return 'Green';

  if (hue < 3.3) return 'Turquoise';

  if (hue < 4.25) return 'Blue';

  return 'Purple';
}
