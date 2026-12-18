# Dashboard artwork

Draw the apartment once. Keep each movable object separate. A light moving across a room should change a coordinate, not a picture. Replacing a chair should change the chair, not the floor underneath it.

The [display](../../apps/apartment-dashboard/README.md) reads one passive SVG with separate light positions and optional room outlines. Keep the editable source even when exporting a single drawing. The [interactive review](../../apps/apartment-dashboard/README.md#try-the-lighting-controls-offline) lets you try the effects without connecting to the home.

## What belongs in each layer

| Back to front | Keep here | Leave out |
|---|---|---|
| Shell | Continuous floors, walls, windows and closed doors | Furniture, labels, lamp glow |
| Furnishings | One reusable object per rug, chair, bed, plant or fixture, with its own shadow | Surrounding floor, other objects, room-wide shadows |
| Room masks | A clean outline per selectable area, aligned to the shell | Permanent dimming or selection borders |
| Light positions | A stable device key and a point measured against the whole drawing | Names as keys, guessed positions, current state |
| Effects and controls | Light spread, selected-room emphasis, status and touch targets | Anything baked into the exported drawing |

Fix the canvas and scale before drawing. Use the upper-left corner as the origin, right for positive X and down for positive Y. Give each object a footprint, pivot, position, rotation and stacking order. Keep the asset separate from its placement: two chairs can share one drawing. Do not crop the canvas when an object moves.

In a private source file, `layers.regions` maps each room key to a list of polygons. A polygon is a list of `[x, y]` pairs between 0 and 1. Trace the visible interior, not a box around the pins. `layers.spill` uses the same format for rooms where light can pass through an opening. Use `{}` if all lights stop at the room outline. Keep both layers independent of room names, device order and the illustration.

- **Move a light:** edit its private pin. On a fictional 1000 × 800 canvas, a point 350 units from the left and 480 from the top is `(0.35, 0.60)`. Move its glow and touch target together. Move a physical lamp illustration separately if needed. Never change the device binding to move a pin.
- **Replace a chair:** reuse its pivot and orientation. Swap only that instance's asset reference. If the new chair is wider, check clearance and its shadow against neighboring objects. Recompose the export from unchanged sources; don't redraw the room.
- **Select a room:** dim the surroundings through a mask, not a second copy of the floor plan. Keep other pins identifiable and usable. Clearing selection must restore the original scene.

## Match the illustration

Use a straight-down orthographic view. Parallel edges stay parallel. Keep doors flush and closed, with no swing arcs. Use warm, matte materials, subtle grain, rounded upholstery and soft contact shadows. Detail should distinguish wood from cloth at dashboard scale without competing with the controls.

Use the [shared material palette](../../apps/apartment-dashboard/config/materials.json) in sRGB. Start with plaster and linen for light surfaces, oak and walnut for wood, sage or pine for fabric, and small clay or brass accents. Reserve bright, saturated colors for device state. Match an approved neighboring object for edge thickness, texture scale, light direction and shadow softness. Don't introduce a new camera, sun direction or palette for each object.

Keep ambient shading neutral. A switchable light contributes no permanent warm tint. For the light layer, use reported RGB or white temperature, vary intensity with brightness and soften the falloff with distance. Respect walls, allow light through openings and preserve the surface texture beneath overlapping colors. Off means no glow. Do not depict missing or stale readings as confirmed light.

## Generate one asset

Prefer an existing vector or a small edit to it. If generating a new illustration, use a fictional reference object, never a household screenshot or floor plan. Keep the style instructions fixed and change only the object description. Example:

> Draw one compact sage armchair, viewed directly from above, backrest at the top. Rounded linen cushions, narrow walnut trim, subtle seams, matte finish. Match the reference chair's proportions, edge weight and soft contact shadow. Center the footprint on a transparent canvas with room for the shadow. No floor, room, neighboring furniture, text, perspective, glow or selection outline.

Save the editable original, reference revision, prompt, tool version and seed if available. Reuse the approved output rather than relying on the same prompt to produce identical pixels. Keep object IDs local to the art, not Home Assistant entity IDs. For the current SVG export, use passive vector shapes, local references and unique definition IDs. Don't embed raster images, scripts, remote resources or fonts.

## Review a change

1. Start a new revision. Keep the last approved drawing and source files untouched. For an existing flattened illustration, isolate only the object being changed and repair the floor exposed beneath it once.
2. Compare before and after at the same size, theme and simulated state. Check a phone and a laptop, day and night. Unchanged assets must have identical hashes. Differences should stay inside the old and new footprints plus their shadows or light spread.
3. Check the object over light and dark backgrounds for clipped shadows and pale fringes. Try the light off, dim, bright, warm, cool and colored. Check that unplaced lights remain available in the list.
4. Keep household artwork, coordinates, bindings, generation references and review images on encrypted storage outside Git. Back up the editable sources and placement preferences together. Publish only reusable guidance and fictional examples.
