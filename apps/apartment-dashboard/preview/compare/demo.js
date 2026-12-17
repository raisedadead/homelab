function device(id, room, name, icon, level, on = true, unavailable = false) {
  return { id, room, name, icon, level, on, unavailable, audio: icon === 'speaker', muted: false, color: '#ffce82' };
}

export function household() {
  return {
    day: false, offline: false, denied: false, room: 'living', time: '18:04', date: 'Thu, 17 Dec',
    rooms: [
      { id: 'living', name: 'Living room', icon: 'sofa' }, { id: 'bedroom', name: 'Bedroom', icon: 'bed' },
      { id: 'kitchen', name: 'Kitchen', icon: 'coffee' }, { id: 'office', name: 'Office', icon: 'desk' },
    ],
    devices: [
      device('pendant', 'living', 'Pendant', 'pendant', 72),
      device('floor', 'living', 'Floor lamp', 'lamp', 45),
      device('corner', 'living', 'Corner light', 'bulb', 80, false),
      device('music', 'living', 'Stereo', 'speaker', 32),
      device('left', 'bedroom', 'Bedside left', 'lamp', 25),
      device('right', 'bedroom', 'Bedside right', 'lamp', 25, false),
      device('ceiling', 'bedroom', 'Ceiling', 'pendant', 80, false),
      device('island', 'kitchen', 'Island', 'pendant', 65),
      device('counter', 'kitchen', 'Counter', 'bulb', 90),
      device('radio', 'kitchen', 'Radio', 'speaker', 15, false),
      device('task', 'office', 'Desk lamp', 'lamp', 55, false),
      device('wall', 'office', 'Wall light', 'bulb', 50, false),
      device('shelf', 'office', 'Bookshelf', 'bulb', 45, false, true),
    ],
    scenes: [
      { id: 'morning', name: 'Morning', icon: 'sun' }, { id: 'cinema', name: 'Cinema', icon: 'film' },
      { id: 'quiet', name: 'Wind down', icon: 'moon' }, { id: 'away', name: 'All off', icon: 'power' },
    ],
    presets: [
      { id: 'read', name: 'Read', icon: 'book' }, { id: 'relax', name: 'Relax', icon: 'leaf' },
      { id: 'off', name: 'Off', icon: 'power' },
    ],
    weather: { temp: 24, high: 27, low: 17, condition: 'Partly cloudy' },
    events: [{ name: 'Pottery class', time: '18:30' }, { name: 'Dinner at Juniper', time: '20:15' }],
    shopping: [{ name: 'Sourdough', done: false }, { name: 'Olive oil', done: false }, { name: 'Coffee', done: true }],
    reminders: [{ name: 'Return library books', due: '17:00', done: false }, { name: 'Water plants', due: 'Tomorrow', done: false }],
  };
}

// A zero target powers down without losing the last brightness. Speakers are never part of a lighting scene.
const scenes = {
  morning: { living: 80, bedroom: 65, kitchen: 95, office: 70 },
  cinema: { living: 12, bedroom: 0, kitchen: 0, office: 0 },
  quiet: { living: 20, bedroom: 15, kitchen: 10, office: 0 },
  away: { living: 0, bedroom: 0, kitchen: 0, office: 0 },
};

export function applyLighting(s, action) {
  if (s.offline) return;
  const scope = action.scene ? scenes[action.scene] : { [s.room]: { read: 85, relax: 30, off: 0 }[action.preset] };
  let skipped = 0;
  for (const d of s.devices) {
    const level = scope[d.room];
    if (d.audio || level === undefined) continue;
    if (d.unavailable) { skipped++; continue; }
    d.on = level > 0;
    if (d.on) d.level = level;
  }
  const choice = action.scene ? s.scenes.find(c => c.id === action.scene) : s.presets.find(c => c.id === action.preset);
  const target = action.scene ? 'Whole home' : s.rooms.find(r => r.id === s.room).name;
  return `${target}: ${choice.name}${skipped ? ` (${skipped} unavailable)` : ''}`;
}
