# Dashboard artwork

Draw the room once. Keep each movable object separate. Moving a light should change a coordinate, not the picture. Replacing a chair should not change the floor beneath it.

## Retained examples

- [Fictional floor plan](../../artwork/floorplan.json) for geometry and placement, [material palette](../../artwork/materials.json) for sRGB colors and finishes, and [fictional display drawing](../../artwork/display.svg) for passive SVG.
- [Daylight lake](../../artwork/daylight-lake.webp) for raster artwork, [dawn](../../artwork/dawn.xml) for a vector backdrop, and [brightness](../../artwork/brightness.xml), [normal](../../artwork/normal.xml) and [recovery](../../artwork/recovery.xml) for Android vector icons.

## Build in layers

| Layer | What belongs there |
|---|---|
| Shell | Floors, walls, windows and closed doors |
| Furnishings | One reusable asset per object, with its own contact shadow |
| Room masks | Interior outlines aligned to the shell, with separate polygons for spill through openings |
| Light positions | A stable key and a point relative to the whole canvas |
| Effects and controls | Live glow, selection, status and touch targets, never baked into the art |

Fix the canvas and scale before drawing. Use the upper left as the origin, with X to the right and Y down. Give each object a footprint, pivot, rotation and stacking order; keep its placement separate from the drawing. For masks and light positions, normalize coordinates against the full canvas: a point at `(350, 480)` on a 1000 × 800 drawing is `(0.35, 0.60)`. Move the glow and touch target together without changing the binding. When replacing furniture, reuse the pivot and check clearances and shadows.

Use a straight-down view, warm matte surfaces and soft contact shadows. Match neighboring objects for edge weight, texture scale and light direction. Keep ambient shading neutral. Dynamic glow should respect walls and openings, preserve surface detail and disappear when a light is off. Don't depict stale readings as confirmed state.

## Revise and review

Start with an existing vector when possible. When generating a new object, use a fictional reference and ask for one object on a transparent canvas without flooring, text or glow. Keep the editable original, reference revision and generation settings. Export SVG with passive shapes, local references and unique definition IDs; omit scripts, embedded raster images, and remote assets or fonts.

Compare revisions at the same size and simulated state. Check edges and shadows over light and dark backgrounds, and make sure changes stay within the object, shadow or light footprint. Keep household artwork, coordinates, bindings and review images in encrypted storage outside Git. Publish only reusable guidance and fictional examples.
