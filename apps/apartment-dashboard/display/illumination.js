// Coordinates are fractions of the drawing, not the viewport. No bitmap copies,
// canvas loop or SVG markup from the package enter the document.
function polygon(points) {
  return points.map(([x, y]) => `${x * 100}% ${y * 100}%`).join(',');
}

export function illumination(art, groups, { regions, spill }) {
  const outlines = new Map();
  const shade = document.createElement('div');
  shade.className = 'shade';
  shade.hidden = true;
  art.append(shade);
  for (const [id, group] of groups) {
    const area = regions && Object.hasOwn(regions, id) && regions[id];
    if (!area) continue;
    // Trace each hole from and back to the same corner. The return segment
    // cancels under even-odd filling, including for rooms with several parts.
    const holes = [];
    for (const points of area) {
      const shape = polygon(points);
      holes.push(`${shape},${polygon([points[0]])},0 0`);
      const region = document.createElement('div');
      region.className = 'region';
      region.style.clipPath = `polygon(${shape})`;
      region.onclick = () => group.open();
      art.append(region);
    }
    outlines.set(group, `polygon(evenodd,0 0,100% 0,100% 100%,0 100%,0 0,${holes.join(',')})`);
  }

  return {
    select(group) {
      const outline = outlines.get(group);
      shade.hidden = !outline;

      if (outline) shade.style.clipPath = outline;
    },
    source({ x, y }, room) {
      const pool = document.createElement('div');
      pool.className = 'pool';
      pool.setAttribute('aria-hidden', 'true');
      pool.style.setProperty('--source', `${100 * x}% ${100 * y}%`);
      // Open areas can share a spill boundary while retaining distinct focus regions.
      const bounds = spill && Object.hasOwn(spill, room) ? spill[room]
        : regions && Object.hasOwn(regions, room) && regions[room];
      if (bounds) {
        for (const points of bounds) {
          const surface = document.createElement('div');
          surface.style.clipPath = `polygon(${polygon(points)})`;
          pool.append(surface);
        }
      }
      art.insertBefore(pool, shade);
      return pool;
    },
  };
}
