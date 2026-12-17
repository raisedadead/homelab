"""Build the synthetic storage dashboard and its identical standalone preview card."""

import json
import re
from math import radians, tan
from pathlib import Path

import numpy as np
import trimesh
import yaml
from shapely import Point, Polygon

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"
OUTPUT = ROOT / "output"


def camera_view(bounds, room):
    # Hollako v2.12.4 uses a 45° perspective camera. Pull back and zoom in
    # along the cutaway diagonal to limit perspective without cropping corners.
    target = bounds.mean(axis=0)
    # Aim below mid-height to balance the open foreground against the tall rear walls.
    target[1] = room["floor_elevation"] + round(0.39 * room["ceiling_height"], 2)
    offset = np.array([6, 11, 10])
    position = target + offset
    back = offset / np.linalg.norm(offset)
    right = np.cross([0, 1, 0], back)
    right /= np.linalg.norm(right)
    up = np.cross(back, right)
    corners = trimesh.bounds.corners(bounds) - position
    depth = -(corners @ back)
    # Fit a landscape or nearly square stage, allowing a margin for orbit controls.
    slope = np.maximum(np.abs(corners @ right) / 1.1, np.abs(corners @ up)) / depth
    zoom = 0.9 * tan(radians(45 / 2)) / slope.max()
    return {
        "position": position.round(5).tolist(),
        "target": target.round(5).tolist(),
        "zoom": round(float(zoom), 5),
    }


def marker_for(binding, anchor, scene, room, polygon):
    entity = binding["entity"]
    domain = anchor["device_type"]
    demo = re.fullmatch(r"(light|sensor)\.demo_[a-z0-9]+(?:_[a-z0-9]+)*", entity)
    if not demo or demo[1] != domain:
        raise ValueError(f"Expected a matching demo entity for {anchor['id']}: {entity}")
    tap = "toggle" if domain == "light" else "more-info"
    if binding["tap_action"] != tap or binding["hold_action"] != "more-info":
        raise ValueError(f"Unsupported marker action for {entity}")
    if binding["zone_id"] != room["id"] or anchor["room_id"] != room["id"]:
        raise ValueError(f"Mismatched room for {entity}")

    # The GLTFLoader scene is added unchanged. Use the world-space node origin,
    # not the bounding-box centre (which can move with the fixture's design).
    transform, geometry = scene.graph.get(binding["mesh_node"])
    position = transform[:3, 3]
    x, y, z = anchor["position"]
    if geometry is None or not np.allclose(position, [x, z, -y], rtol=0, atol=1e-5):
        raise ValueError(f"GLB mesh does not match anchor {anchor['id']}")
    height = z - room["floor_elevation"]
    if not polygon.contains(Point(x, y)) or not 0 < height <= room["ceiling_height"]:
        raise ValueError(f"Anchor outside lighting zone: {entity}")

    marker = {key: binding[key] for key in (
        "entity", "name", "icon", "marker_display", "tap_action", "hold_action"
    )}
    marker.update(zip("xyz", position.round(5).tolist()))
    if domain == "light":
        # The stock spot distance is 150 model units and the automatic radius
        # has a 10-unit minimum. Both overwhelm a metre-scale studio.
        marker.update(
            light_type="spot",
            light_intensity=100,
            light_radius=round(height * tan(radians(58)), 2),
            render_params={
                "distance": round(height * 1.6, 3),
                "floor_outer_size": 2.2,
                "floor_outer_brightness": 0.12,
                "floor_saturation": 1.0,
                "wall_intensity_scale": 0.5,
            },
        )
    return marker


def make_card(plan, config, scene):
    if plan["synthetic"] is not True or config["synthetic"] is not True or plan["units"] != "m":
        raise ValueError("This pilot requires a synthetic metre-scale plan and mock bindings")
    if config["ambient_entity"] != "sun.sun":
        raise ValueError("Only the mock sun.sun may drive ambient light")
    room, = plan["rooms"]
    polygon = Polygon(room["boundary"])
    if not polygon.is_valid or polygon.is_empty or room["id"] not in scene.graph.nodes:
        raise ValueError("Expected a valid room boundary and matching GLB floor node")
    anchors = {anchor["id"]: anchor for anchor in plan["anchors"]}
    bindings = config["bindings"]
    if sorted(b["anchor_id"] for b in bindings) != sorted(anchors):
        raise ValueError("Each fixture needs exactly one marker binding")
    # The card keys markers by entity; duplicate keys would silently overwrite.
    if len({b["entity"] for b in bindings}) != len(bindings):
        raise ValueError("Hollako requires unique marker entities")
    markers = [
        marker_for(binding, anchors[binding["anchor_id"]], scene, room, polygon)
        for binding in bindings
    ]
    # Keep the card's shade/glow surfaces off the coplanar wall faces on mobile GPUs.
    zone_boundary = polygon.buffer(-0.01, join_style="mitre").exterior
    if not zone_boundary.is_ccw:
        zone_boundary = zone_boundary.reverse()
    zone = {
        "id": room["id"],
        "name": room["name"],
        "color": "#ffbd74",
        "lighting_mode": "positional",
        "elevation": room["floor_elevation"],
        "height": room["ceiling_height"],
        "day_opacity": 0,
        "night_opacity": 0.18,
        # Native exporter uses the two non-vertical axes, X and Z for this GLB.
        "points": [{"x": x, "z": -y} for x, y in zone_boundary.coords[:-1]],
    }
    card = {
        "type": "custom:home-assistant-3d-floorplan",
        "model": "/local/apartment.glb",
        "view_mode": "3d",
        "three_bundle_urls": ["/local/three.bundle.min.js"],
        # In 2.12.4 only quality positions replacement markers on every render.
        # Cap the GPU work separately; throttling overlays can strand them at (0,0).
        "model_performance_profile": "quality",
        "model_pixel_ratio": 0.7,
        "model_antialias": False,
        "allow_edit": False,
        "persist_layout": False,
        "show_labels": False,
        "marker_size": 38,
        "default_view": camera_view(scene.bounds, room),
        "ambient_darkness": {"entity": config["ambient_entity"]},
        "markers": markers,
        "brightness_zones": [zone],
    }
    # Fail locally if the bundle is missing, rather than importing CDN modules.
    for module in ("three", "gltf_loader", "obj_loader", "orbit_controls"):
        card[f"{module}_urls"] = []
        card[f"{module}_url"] = ""
    return card


def make_sidebar(card, presets):
    light, = (m for m in card["markers"] if m["entity"].startswith("light."))
    sensor, = (m for m in card["markers"] if m["entity"].startswith("sensor."))
    if len(presets) != 3:
        raise ValueError("Expected three lighting presets")
    buttons = []
    for preset in presets:
        if preset.keys() != {"name", "icon", "brightness_pct", "rgb_color"}:
            raise ValueError("Presets may only specify name, icon, brightness_pct and rgb_color")
        brightness = preset["brightness_pct"]
        rgb = preset["rgb_color"]
        if type(brightness) is not int or not 1 <= brightness <= 100:
            raise ValueError("Preset brightness_pct must be an integer from 1 to 100")
        if not (
            isinstance(rgb, list) and len(rgb) == 3
            and all(type(c) is int and 0 <= c <= 255 for c in rgb)
        ):
            raise ValueError("Preset rgb_color must contain three integers from 0 to 255")
        buttons.append({
            "type": "button",
            "name": preset["name"],
            "icon": preset["icon"],
            "tap_action": {
                "action": "perform-action",
                "perform_action": "light.turn_on",
                "target": {"entity_id": light["entity"]},
                "data": {"brightness_pct": brightness, "rgb_color": rgb},
            },
        })
    sidebar = {
        "type": "vertical-stack",
        "view_layout": {"position": "sidebar"},
        "cards": [
            {
                "type": "tile",
                "entity": light["entity"],
                "name": light["name"],
                "features": [{"type": "light-brightness"}],
            },
            {"type": "grid", "columns": 3, "cards": buttons},
            {"type": "tile", "entity": sensor["entity"], "name": sensor["name"]},
        ],
    }
    return sidebar, buttons


def main():
    plan = json.loads((CONFIG / "floorplan.json").read_text())
    config = yaml.safe_load((CONFIG / "bindings.yaml").read_text())
    scene = trimesh.load_scene(OUTPUT / "apartment.glb", process=False, merge_primitives=True)
    card = make_card(plan, config, scene)
    room, = plan["rooms"]
    sidebar, presets = make_sidebar(card, config["presets"])
    view = {"title": room["name"], "path": room["id"], "type": "sidebar", "cards": [card, sidebar]}
    dashboard = {"title": f"Synthetic {room['name'].lower()}", "views": [view]}
    preview = OUTPUT / "preview"
    preview.mkdir(exist_ok=True)
    payload = {"card": card, "presets": presets}
    (preview / "card.json").write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n")
    (OUTPUT / "dashboard.yaml").write_text(yaml.safe_dump(dashboard, sort_keys=False))


if __name__ == "__main__":
    main()
