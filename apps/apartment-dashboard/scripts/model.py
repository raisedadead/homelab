"""Build only the checked-in synthetic studio. Coordinates stay in metres throughout."""

import json
import math
import re
from collections import defaultdict
from pathlib import Path

import numpy as np
import trimesh as tm
from shapely import Polygon, box
from shapely.affinity import rotate

ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'synthetic_studio_v1'
Y_UP = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]])


def require(condition, message):
    if not condition:
        raise ValueError(message)


def finite(*values):
    return all(type(v) in (int, float) and math.isfinite(v) for v in values)


def footprint(item):
    x, y, _ = item['position']
    w, d, _ = item['dimensions']
    return rotate(box(x-w/2, y-d/2, x+w/2, y+d/2), item['rotation'])


def measure(references, lengths):
    require(len(references) == len(lengths) and {r['id'] for r in references} == lengths.keys(),
            'Missing or duplicate reference')
    results = []
    for ref in references:
        target = ref['reference_length']
        require(ref['source'] == SOURCE and ref['confidence'] == 'synthetic'
                and finite(target) and target > 0, 'Invalid synthetic reference')
        length = lengths[ref['id']]
        delta = length - target
        results.append(dict(ref, measured_length=length, residual=delta,
                            relative_error=abs(delta)/target,
                            passed=abs(delta) <= .02*target + 1e-12))
    return results


def validate(plan):
    require(plan.get('synthetic') is True and plan['source_ids'] == [SOURCE]
            and plan['schema_version'] == 1 and plan['units'] == 'm'
            and plan['coordinate_frame'] == 'right-handed Z-up'
            and plan['transforms']['source_to_canonical'] == np.eye(4).tolist(),
            'Only the synthetic metre/Z-up fixture is supported')
    require(len(plan['rooms']) == 1 and plan['rooms'][0]['id'] == 'studio', 'Expected the studio')
    ids = {'world'}
    for group in ('rooms', 'walls', 'openings', 'furniture', 'anchors'):
        for item in plan[group]:
            key = item['id']
            require(re.fullmatch('[a-z][a-z0-9_]*', key) and '__' not in key and key not in ids,
                    f'Invalid or duplicate ID: {key}')
            ids.add(key)
    room = plan['rooms'][0]
    pts, h = room['boundary'], room['ceiling_height']
    require(len(pts) == 4 and all(len(p) == 2 and finite(*p) for p in pts), 'Invalid boundary')
    w, d = pts[2]
    require(pts == [[0, 0], [w, 0], [w, d], [0, d]] and min(w, d) > 0
            and room['floor_elevation'] == 0 and finite(h) and h > 0,
            'Expected a counterclockwise rectangle at the origin')
    walls = {a['id']: a for a in plan['walls']}
    order = ('south', 'east', 'north', 'west')
    require(walls.keys() == set(order), 'Missing or unexpected wall')
    for i, name in enumerate(order):
        wall = walls[name]
        t = wall['thickness']
        cut = wall.get('cutaway_height', h)
        require(wall['start'] == pts[i] and wall['end'] == pts[(i+1) % 4]
                and wall['height'] == h and wall['basis'] == 'interior_face'
                and wall['room_ids'] == ['studio'] and finite(t, cut) and 0 < t < min(w, d)
                and 0 < cut <= h and (cut < h) == (i < 2), f'Invalid wall: {name}')
    require(len(plan['openings']) == 2 and {o['type'] for o in plan['openings']} == {'window', 'passage'},
            'Expected one window and one open entrance')
    for o in plan['openings']:
        a, b, sill, height = (o[k] for k in ('offset', 'width', 'sill', 'height'))
        window = o['type'] == 'window'
        require(finite(a, b, sill, height) and a > 0 and b > 0 and height > 0
                and sill + height < h and o['wall_id'] == ('west' if window else 'south')
                and a+b < (d if window else w)
                and (sill > 0 if window else sill == 0 and height > walls['south']['cutaway_height']),
                f'Invalid opening: {o["id"]}')
    area = Polygon(pts)
    occupied = []
    for f in plan['furniture']:
        z = f['position'][2]
        dims = f['dimensions']
        require(f['room_id'] == 'studio' and f['primitive'] in FURNITURE
                and finite(*f['position'], *dims, f['rotation']) and len(dims) == 3
                and min(dims) > 0 and 0 <= z <= h-dims[2], f'Invalid furniture: {f["id"]}')
        bounds = footprint(f)
        require(area.covers(bounds), f'Outside studio: {f["id"]}')
        for name, base, top, other in occupied:
            if z < top and z+dims[2] > base:
                require(not bounds.intersects(other) or bounds.touches(other), f'{name} overlaps {f["id"]}')
        occupied.append((f['id'], z, z+dims[2], bounds))
    expected = {'pendant': ('light', [0, 0, -1]), 'thermometer': ('sensor', [0, -1, 0])}
    require({a['id'] for a in plan['anchors']} == expected.keys(), 'Missing or unexpected device')
    for a in plan['anchors']:
        x, y, z = a['position']
        require((a['device_type'], a['orientation']) == expected[a['id']]
                and a['confidence'] == 'synthetic' and a['room_id'] == 'studio'
                and finite(x, y, z) and 0 < x < w and 0 < y < d and 0 < z < h,
                f'Invalid anchor: {a["id"]}')
    checks = measure(plan['measurements'], {'width': w, 'depth': d, 'height': h, 'diagonal': math.hypot(w, d)})
    return {
        'synthetic': True, 'valid': all(r['passed'] for r in checks), 'measurements': checks,
        'assumptions': plan['assumptions'],
        'anchors': {a['id']: (Y_UP @ a['position']).tolist() for a in plan['anchors']},
    }


def palette(config):
    materials = {}
    for name, hex_color in config['palette_srgb'].items():
        rgb = np.frombuffer(bytes.fromhex(hex_color[1:]), dtype=np.uint8) / 255
        linear = np.where(rgb <= .04045, rgb/12.92, ((rgb+.055)/1.055)**2.4)
        finish = {'metallicFactor': 0., 'roughnessFactor': config['roughness']}
        finish.update(config['finishes'].get(name, {}))
        materials[name] = tm.visual.material.PBRMaterial(name=name, baseColorFactor=linear, **finish)
    return materials


# Reuse unit primitives. Flat normals keep sharp joinery and faceted upholstery distinct.
BLOCK = tm.creation.box().triangles.reshape(-1, 3)
DISC = tm.creation.cylinder(radius=.5, height=1, sections=24).triangles.reshape(-1, 3)
BALL = tm.creation.icosphere(subdivisions=1).triangles.reshape(-1, 3)
PAD = np.sign(BALL) * np.abs(BALL)**.35 * .5
BALL = BALL * .5


class Assembly:
    """One canonical object, batched by finish. The first finish owns the semantic mesh ID."""

    def __init__(self):
        self.parts = defaultdict(list)

    def add(self, finish, centre, size, shape=BLOCK, angles=None):
        points = shape * size
        if angles:
            points = points @ tm.transformations.euler_matrix(*np.radians(angles))[:3, :3].T
        self.parts[finish].append(points + centre)

    def place(self, scene, materials, name, origin, rotation=0, dimensions=None):
        batches = {key: np.concatenate(parts) for key, parts in self.parts.items()}
        if dimensions is not None:
            # Fit the complete decorated asset to its declared envelope and base-centre pivot.
            lo = np.min([p.min(axis=0) for p in batches.values()], axis=0)
            hi = np.max([p.max(axis=0) for p in batches.values()], axis=0)
            for p in batches.values():
                p -= [(lo[0]+hi[0])/2, (lo[1]+hi[1])/2, lo[2]]
                p *= dimensions / (hi-lo)
        basis = Y_UP @ tm.transformations.euler_matrix(0, 0, math.radians(rotation))[:3, :3]
        matrix = tm.transformations.translation_matrix(Y_UP @ origin)
        for i, (finish, points) in enumerate(batches.items()):
            node = name if not i else f'{name}__{finish}'
            mesh = tm.Trimesh(vertices=points @ basis.T, faces=np.arange(len(points)).reshape(-1, 3),
                              process=False, visual=tm.visual.TextureVisuals(material=materials[finish]))
            mesh.vertex_normals = np.repeat(mesh.face_normals, 3, axis=0)
            scene.add_geometry(mesh, node_name=node, geom_name=node, transform=matrix)


def flooring(obj, w, d, walls):
    left, right = walls['west']['thickness'], walls['east']['thickness']
    front, back = walls['south']['thickness'], walls['north']['thickness']
    obj.add('graphite', ((w+right-left)/2, (d+back-front)/2, -.085), (w+left+right, d+front+back, .15))
    rows = round(d/.18)
    for i in range(rows):
        x = 0
        for j in range(5):
            end = min(w, (j+1-(i*3 % 7)/7)*w/4)
            color = ('oak', 'honey', 'wheat', 'ash', 'honey')[(i*2+j*3+i//4) % 5]
            obj.add(color, ((x+end)/2, (i+.5)*d/rows, -.005), (end-x-.005, d/rows-.005, .01))
            if end == w:
                break
            x = end


def partition(obj, wall, walls, opening):
    # Local +X runs along the interior face, with plaster extending into -Y.
    name, t = wall['id'], wall['thickness']
    h = wall.get('cutaway_height', wall['height'])
    start, end = 0, math.dist(wall['start'], wall['end'])
    if name in ('north', 'south'):
        start -= walls['west' if name == 'south' else 'east']['thickness']
        end += walls['east' if name == 'south' else 'west']['thickness']

    def span(a, b, bottom, top):
        obj.add('limewash' if name == 'north' else 'plaster', ((a+b)/2, -t/2, (bottom+top)/2),
                (b-a, t, top-bottom))
        if top == h:
            obj.add('linen', ((a+b)/2, -t/2, h-.006), (b-a, t+.014, .016))
        if bottom == 0:
            obj.add('walnut', ((a+b)/2, .01, .042), (b-a, .02, .084))

    if not opening:
        span(start, end, 0, h)
        return
    a, width, z, size = (opening[k] for k in ('offset', 'width', 'sill', 'height'))
    b = a+width
    span(start, a, 0, h)
    span(b, end, 0, h)
    if opening['type'] == 'window':
        span(a, b, 0, z)
        span(a, b, z+size, h)
        obj.add('oak', ((a+b)/2, 0, z), (width+.14, t+.15, .055))
        for k in range(4):
            obj.add('graphite', (a+k*width/3, -t/2, z+size/2), (.04, .062, size))
        obj.add('graphite', ((a+b)/2, -t/2, z+size*.75), (width, .062, .04))
        obj.add('teak', ((a+b)/2, .05, z+size), (width+.13, .09, .11))
        for k in range(4):
            obj.add('linen', ((a+b)/2, .03, z+size-.065-k*.049), (width, .06, .029), angles=(23,0,0))


def seating(obj, seats):
    width = .8*seats+.32
    frame, fabric = ('taupe', 'sand') if seats == 3 else ('walnut', 'clay')
    obj.add(frame, (0,0,.25), (width,1,.23), PAD)
    for sign in (-1, 1):
        x = sign*(width/2-.09)
        obj.add(frame, (x,0,.48), (.2,.99,.48), PAD)
        for y in (-.37, .37):
            obj.add('walnut', (x,y,.095), (.09,.09,.19))
    for k in range(seats):
        x = .8*(k-(seats-1)/2)
        obj.add(fabric, (x,-.08,.45), (.8,.84,.24), PAD)
        obj.add(fabric, (x,.35,.72), (.8,.28,.65), PAD, (-10,0,0))
    for sign, color in ((1,'ochre'),(-1,'pine')) if seats == 3 else ((1,'linen'),):
        obj.add(color, (sign*(width/2-.4),.09,.74), (.43,.2,.46), PAD, (-14,sign*16,sign*9))


def rug(obj):
    obj.add('sage', (0,0,.4), (3,2,.8))
    for sign in (-1, 1):
        for x, width, color in ((1.42,.036,'linen'), (1.32,.088,'pine'), (1.21,.025,'linen')):
            obj.add(color, (x*sign,0,.9), (width,2,.2))
        for k in range(-3,4):
            obj.add('linen', (sign*.96,k*.28,.9), (.13,.13,.2), angles=(0,0,45))


def table(obj):
    obj.add('walnut', (0,0,.2), (.78,.53,.4), DISC)
    for k in range(24):
        a = k*math.pi/12
        obj.add('teak', (.38*math.cos(a),.26*math.sin(a),.2), (.045,.045,.38))
    obj.add('ash', (0,0,.42), (1.25,.76,.075), DISC)
    obj.add('pine', (-.19,0,.48), (.32,.24,.045), angles=(0,0,9))
    obj.add('linen', (-.18,.014,.52), (.265,.2,.04), angles=(0,0,-6))
    obj.add('linen', (.24,-.04,.53), (.135,.135,.15), DISC)
    obj.add('walnut', (.24,-.04,.606), (.112,.112,.005), DISC)


def bookcase(obj):
    obj.add('walnut', (0,.225,.7), (.88,.03,1.4))
    for sign in (-1, 1):
        obj.add('teak', (.42*sign,0,.7), (.04,.48,1.4))
    for row in range(5):
        z = .02 + row*.34
        obj.add('teak', (0,0,z), (.8,.48,.04))
        if row == 4:
            break
        for j in range(8-row%3):
            height = .19 + .028*((row+j*3)%4)
            color = ('pine','sand','linen','clay','ochre')[(row*2+j)%5]
            obj.add(color, (-.355+j*.089,-.064,z+.02+height/2), (.08,.29,height))


def art(obj):
    obj.add('walnut', (0,0,.54), (2,.05,1.08))
    obj.add('linen', (0,-.03,.54), (1.94,.02,1.02))
    obj.add('ochre', (-.31,-.044,.69), (.49,.49,.012), DISC, (90,0,0))
    for x, z, w, h, color, y in ((.28,.39,1.14,.52,'sage',-.054),
                                 (-.39,.3,.96,.36,'clay',-.066), (.08,.19,1.19,.22,'pine',-.078)):
        obj.add(color, (x,y,z), (w,h,.01), DISC, (90,0,0))


def plant(obj):
    obj.add('sand', (0,0,.2), (.46,.46,.4), DISC)
    obj.add('linen', (0,0,.38), (.5,.5,.075), DISC)
    obj.add('walnut', (0,0,.42), (.43,.43,.016), DISC)
    obj.add('pine', (0,0,.8), (.035,.035,.83))
    for i in range(15):
        a = math.radians(i*137.5)
        tilt = math.radians(68-i*3)
        reach = .27*math.sin(tilt)
        centre = (reach*math.cos(a), reach*math.sin(a), .5+i*.05+.27*math.cos(tilt))
        obj.add(('pine','leaf','moss')[i%3], centre, (.085,.225,.585), BALL, (0,68-i*3,i*137.5))


FURNITURE = {'sofa': lambda obj: seating(obj, 3), 'armchair': lambda obj: seating(obj, 1),
             'rug': rug, 'coffee_table': table, 'bookcase': bookcase, 'art': art, 'plant': plant}


def scene_for(plan, materials):
    scene = tm.Scene()
    room = plan['rooms'][0]
    w, d = room['boundary'][2]
    walls = {a['id']: a for a in plan['walls']}
    holes = {a['wall_id']: a for a in plan['openings']}
    obj = Assembly()
    flooring(obj, w, d, walls)
    obj.place(scene, materials, room['id'], (0,0,0))
    for wall in walls.values():
        obj = Assembly()
        partition(obj, wall, walls, holes.get(wall['id']))
        dx, dy = np.subtract(wall['end'], wall['start'])
        obj.place(scene, materials, wall['id'], [*wall['start'], 0], math.degrees(math.atan2(dy,dx)))
    for item in plan['furniture']:
        obj = Assembly()
        FURNITURE[item['primitive']](obj)
        obj.place(scene, materials, item['id'], item['position'], item['rotation'], item['dimensions'])
    for a in plan['anchors']:
        obj = Assembly()
        if a['device_type'] == 'light':
            gap = room['ceiling_height'] - a['position'][2]
            require(gap > .15, 'Insufficient pendant clearance')
            obj.add('opal', (0,0,0), (.19,.19,.19), BALL)
            obj.add('brass', (0,0,.068), (.38,.38,.04), DISC)
            obj.add('brass', (0,0,.116), (.12,.12,.08), DISC)
            obj.add('graphite', (0,0,(gap+.15)/2), (.013,.013,gap-.15))
        else:
            obj.add('linen', (0,0,0), (.21,.21,.086), DISC, (90,0,0))
            obj.add('graphite', (0,-.044,0), (.154,.154,.006), DISC, (90,0,0))
            obj.add('sage', (0,-.048,0), (.016,.006,.108), angles=(0,27,0))
        obj.place(scene, materials, a['id'], a['position'])
    return scene


def overlay(plan, checks):
    w, d = plan['rooms'][0]['boundary'][2]
    # Plan geometry uses metres; labels are outside the reflected coordinate frame.
    W, D = w*120, d*120
    out = [(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-92 -93 {W+395} {D+182}" '
            'font-family="sans-serif" font-size="14" fill="#263831">'),
           '<title>Studio — synthetic dimension checks, metres</title>',
           '<rect x="-100%" y="-100%" width="200%" height="200%" fill="#f8f5eb"/>',
           '<text x="0" y="-59" font-size="20">Studio · Synthetic only</text>',
           f'<g transform="translate(0 {D}) scale(120 -120)" stroke="#495d51" stroke-width=".012">',
           f'<rect width="{w}" height="{d}" fill="#fffdfa" stroke-width=".07"/>']
    for opening in plan['openings']:
        start, size = opening['offset'], opening['width']
        path = f'M0 {d-start} v-{size}' if opening['type']=='window' else f'M{start} 0 h{size}'
        out.append(f'<path d="{path}" stroke="#a4c7c4" stroke-width=".075"/>')
    for item in plan['furniture']:
        points = ' '.join(f'{x:.4f},{y:.4f}' for x,y in footprint(item).exterior.coords)
        out.append(f'<polygon points="{points}" fill="#ccd5c6"><title>{item["id"]}</title></polygon>')
    out += [f'<path d="M0 0 L{w} {d}" stroke-dasharray=".055 .06"/></g>',
            (f'<path d="M0 -12 v-22 m0 11 h{W} m0 -11 v22 M-12 0 h-22 m11 0 v{D} m-11 0 h22" '
             'stroke="#495d51" fill="none"/>'),
            f'<text x="{W/2}" y="-32">{w:.2f} m</text>',
            f'<text x="-78" y="{D/2}">{d:.2f} m</text>',
            f'<text y="{D+29}">Origin (0, 0)</text><path d="M0 {D+54} h120" stroke="#263831" stroke-width="5"/>',
            f'<text x="130" y="{D+59}">1 m</text>']
    for a in plan['anchors']:
        x, y, z = a['position']
        out += [f'<circle cx="{120*x}" cy="{D-120*y}" r="7" fill="#ac5617"/>',
                f'<text x="{120*x+12}" y="{D-120*y+5}">{a["id"]} · {z:g} m up</text>']
    out.append(f'<g transform="translate({W+35} 25)"><text font-weight="bold">Reference checks · ±2%</text>')
    for i, r in enumerate(checks):
        color = '#306348' if r['passed'] else '#b32c24'
        out.append(f'<text y="{35+i*57}" fill="{color}">{r["id"].title()}: {r["measured_length"]:.4f} m '
                   f'· {"PASS" if r["passed"] else "FAIL"}</text><text y="{55+i*57}">'
                   f'Ref {r["reference_length"]:g} m · Δ {r["residual"]:+.4f} m</text>')
    return '\n'.join([*out, '</g></svg>'])


def main():
    config, output = ROOT/'config', ROOT/'output'
    plan = json.loads((config/'floorplan.json').read_text())
    report = validate(plan)
    scene = scene_for(plan, palette(json.loads((config/'materials.json').read_text())))
    report.update(triangles=sum(len(m.faces) for m in scene.geometry.values()), bounds=scene.bounds.tolist())
    (output/'preview').mkdir(exist_ok=True, parents=True)
    (output/'geometry.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    (output/'preview'/'measurements.svg').write_text(overlay(plan, report['measurements']))
    if not report['valid']:
        raise SystemExit('Synthetic references outside ±2%; see output/geometry.json')
    (output/'apartment.glb').write_bytes(tm.exchange.gltf.export_glb(scene, include_normals=True))


if __name__ == '__main__':
    main()
