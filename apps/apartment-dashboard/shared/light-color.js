export function white(value) {
  const warm = [255, 158, 73];
  const cool = [208, 231, 255];
  const base = value < 65 ? warm : cool;
  const amount = value < 65 ? 1 - value / 65 : (value - 65) / 35;

  return hex(base.map(channel => Math.round(255 + (channel - 255) * amount)));
}

export function hex(rgb) {
  return '#' + rgb.map(n => n.toString(16).padStart(2, '0')).join('');
}
