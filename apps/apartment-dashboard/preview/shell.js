const plaster = {
  bedroom: '#e5dfd1',
  office: '#d9ddd0',
  living: '#eee4d5',
  kitchen: '#e7e1d7',
};

const oak = ['#ddbd98', '#e2c49f', '#d8b994', '#e4c7a4', '#dbbc99', '#dfc19d', '#e6c9a7'];
const limestone = ['#d6d1c5', '#dcd6c9', '#d8d2c6', '#d4cfc4', '#dad5cb'];
const boardStarts = [0.38, 1.05, 1.72, 0.71, 1.56, 0.49, 1.24, 1.82, 0.86];

function floor(g, id, west, north) {
  // Only the perimeter gets the extra half-wall of foundation.
  const x = west ? 2.465 : 2.535;
  const z = north ? 1.965 : 2.035;
  const stone = id === 'kitchen';
  const colors = stone ? limestone : oak;
  const pitch = stone ? 0.5 : 0.2;
  const joint = stone ? 0.01 : 0.005;

  g.box('#544439', x, -0.12, z, 5.07, 0.2, 4.07);
  g.box(stone ? '#ada799' : '#b39678', x, -0.015, z, 5.07, 0.01, 4.07);

  for (let row = 0; row < 4 / pitch; row++) {
    const back = row === 0 && north ? -0.07 : row * pitch + joint / 2;
    const front = row === 4 / pitch - 1 && !north ? 4.07 : (row + 1) * pitch - joint / 2;
    let start = 0;
    let end = stone ? pitch : boardStarts[row % boardStarts.length];

    for (let col = 0; start < 5; col++) {
      const left = start === 0 && west ? -0.07 : start + joint / 2;
      const right = end === 5 && !west ? 5.07 : end - joint / 2;
      const color = colors[(row * 3 + col * 2 + Math.floor(row * col / 3)) % colors.length];

      g.box(color, (left + right) / 2, -0.005, (back + front) / 2, right - left, 0.01, front - back);
      start = end;
      end += stone ? pitch : 1.8;

      if (end > 4.7) end = 5;
    }
  }
}

function windowBay(piece, start, end, bottom, top) {
  const frame = '#80664e';
  const rail = 0.05;
  const split = start + (end - start) * 0.38;
  const low = bottom + rail;
  const high = top - rail;

  piece('#ba9069', start, end, bottom, low, 0.04, 0.22);
  piece(frame, start, end, high, top, 0, 0.1);
  piece(frame, start, start + rail, low, high, 0, 0.1);
  piece(frame, end - rail, end, low, high, 0, 0.1);
  piece(frame, split - 0.02, split + 0.02, low, high, 0, 0.085);
  piece('#a8c3c4', start + rail, split - 0.02, low, high, -0.025, 0.014);
  piece('#bed3d3', split + 0.02, end - rail, low, high, -0.025, 0.014);

  // Folded linen Roman shade with a narrow timber hem.
  piece('#c9b596', start - 0.05, end + 0.05, top + 0.02, top + 0.1, 0.115, 0.09);

  for (let fold = 0; fold < 4; fold++) {
    const edge = top + 0.02 - fold * 0.068;

    piece('#f2e6ce', start - 0.025, end + 0.025, edge - 0.068, edge, 0.105 + fold * 0.012, 0.048);
  }

  piece('#ae8962', start - 0.025, end + 0.025, top - 0.28, top - 0.252, 0.14, 0.052);
}

function wall(g, id, left, start, end, exterior) {
  const height = exterior ? 2.45 : 1.12;
  const body = height - 0.035;
  const paint = plaster[id];

  // Distances run along the wall; positive offsets point into the room.
  function piece(color, from, to, bottom, top, offset = 0, depth = 0.14) {
    const center = (from + to) / 2;
    const y = (bottom + top) / 2;

    if (left) g.box(color, offset, y, center, depth, top - bottom, to - from);
    else g.box(color, center, y, offset, to - from, top - bottom, depth);
  }

  function trim(from, to) {
    const a = Math.max(from, left ? 0.07 : 0.09);
    const b = Math.min(to, left ? 3.93 : 4.91);
    const middle = (a + b) / 2;

    piece('#f6edde', from, to, body, height);
    piece('#c4ac90', a, b, 0, 0.095, 0.08, 0.02);

    if (left) g.shadow(0.11, 0.002, middle, 0.22, b - a);
    else g.shadow(middle, 0.002, 0.11, b - a, 0.22);
  }

  if (!exterior) {
    const door = left ? 2.65 : 3.75;
    const far = door + 0.95;

    piece(paint, start, door - 0.04, 0, body);
    piece('#ac8967', door - 0.04, door, 0, height, 0, 0.17);
    piece('#ac8967', far, far + 0.04, 0, height, 0, 0.17);
    piece(paint, far + 0.04, end, 0, body);
    trim(start, door - 0.04);
    trim(far + 0.04, end);

    return;
  }

  trim(start, end);

  if (left && id === 'bedroom') {
    piece(paint, start, end, 0, body);

    return;
  }

  const a = left ? 0.6 : 3.1;
  const b = left ? 2.45 : 4.65;
  const sill = left ? 0.85 : 0.95;
  const lintel = left ? 2.15 : 2.1;

  piece(paint, start, a, 0, body);
  piece(paint, b, end, 0, body);
  piece(paint, a, b, 0, sill);
  piece(paint, a, b, lintel, body);
  windowBay(piece, a, b, sill, lintel);
}

export function shell(g, id) {
  const west = id === 'bedroom' || id === 'living';
  const north = id === 'bedroom' || id === 'office';
  // The tall outer walls run through T-junctions. At the central cross the
  // back walls run through, and the two shorter left walls butt against them.
  const westCorner = north ? -0.07 : 0.07;
  const westEnd = north ? 4 : 4.07;
  const start = west ? westCorner : 0;
  const end = west ? 5 : 5.07;
  const leftStart = id === 'living' ? 0 : 0.07;
  const leftEnd = west ? westEnd : 3.93;

  floor(g, id, west, north);
  wall(g, id, false, start, end, north);
  wall(g, id, true, leftStart, leftEnd, west);

  if (!north) {
    g.box(plaster[id], (start + end) / 2, 0.05, 4, end - start, 0.1, 0.14);
    g.box('#f6edde', (start + end) / 2, 0.12, 4, end - start, 0.04, 0.14);
    g.shadow(2.5, 0.002, 3.89, 4.82, 0.22);
  }

  if (!west) {
    g.box(plaster[id], 5, 0.05, 2, 0.14, 0.1, 3.86);
    g.box('#f6edde', 5, 0.12, 2, 0.14, 0.04, 3.86);
    g.shadow(4.89, 0.002, 2, 0.22, 3.82);
  }
}
