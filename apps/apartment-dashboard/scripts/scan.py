"""Local evidence only: project authored structural surfaces, never infer a room plan."""

import argparse
import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from pxr import Sdf, Usd, UsdGeom
from shapely import Polygon, get_parts, union_all

ROOT = Path(__file__).resolve().parents[1]
COLORS = {'floor': '#e6dcc9', 'wall': '#313d38', 'window': '#308b9e', 'door': '#d27a34'}


def meshes(stage):
    """Yield each authored mesh in world metres, preserving the stage's up axis."""
    if not stage.HasAuthoredMetadata('upAxis') or not UsdGeom.StageHasAuthoredMetersPerUnit(stage):
        raise ValueError('Missing authored units or up axis. Confirm the source before projecting.')
    up = UsdGeom.GetStageUpAxis(stage)
    scale = UsdGeom.GetStageMetersPerUnit(stage)
    if up not in ('Y', 'Z') or not np.isfinite(scale) or scale <= 0:
        raise ValueError('Unsupported coordinate frame')
    cache = UsdGeom.XformCache()
    for prim in stage.Traverse(Usd.TraverseInstanceProxies()):
        if not prim.IsA(UsdGeom.Mesh):
            continue
        mesh = UsdGeom.Mesh(prim)
        vertices = mesh.GetPointsAttr().Get()
        indices = mesh.GetFaceVertexIndicesAttr().Get()
        sizes = mesh.GetFaceVertexCountsAttr().Get()
        if vertices is None or indices is None or sizes is None:
            raise ValueError('Missing default mesh data')
        valid, _ = UsdGeom.Mesh.ValidateTopology(indices, sizes, len(vertices))
        if not valid or any(n < 3 for n in sizes):
            raise ValueError('Invalid mesh topology')
        # USD matrices act on row vectors. Apply translation and parent transforms before scaling.
        transform = np.asarray(cache.GetLocalToWorldTransform(prim))
        points = (np.asarray(vertices) @ transform[:3, :3] + transform[3, :3]) * scale
        if not np.isfinite(points).all():
            raise ValueError('Non-finite world coordinates')
        yield prim.GetName().lower(), points, indices, sizes, mesh.ComputeVisibility() != UsdGeom.Tokens.invisible


def project(stage):
    up = UsdGeom.GetStageUpAxis(stage)
    scale = UsdGeom.GetStageMetersPerUnit(stage)
    surfaces = defaultdict(list)
    counts = Counter()
    for name, points, indices, sizes, visible in meshes(stage):
        counts['meshes'] += 1
        counts['triangles'] += sum(n - 2 for n in sizes)
        kind = next((key for key in COLORS if name.startswith(key)), None)
        if not kind or not visible:
            continue
        counts[kind] += 1
        # Map Y-up into the canonical X/Y plane; SVG flips the vertical axis at display time.
        plane = points[:, [0, 2]] * [1, -1] if up == 'Y' else points[:, :2]
        faces = plane[np.asarray(indices)]
        offset = 0
        for n in sizes:
            polygon = Polygon(faces[offset:offset+n])
            offset += n
            if polygon.area > 1e-10:
                if not polygon.is_valid:
                    raise ValueError('Non-simple projected face; inspect the mesh before use')
                surfaces[kind].append(polygon)
    if not surfaces['floor'] or not surfaces['wall']:
        raise ValueError('No named floor and wall footprints; do not infer them from mesh bounds')
    layers = {kind: union_all(parts, grid_size=0.0001) for kind, parts in surfaces.items()}
    return layers, {'upAxis': up, 'metersPerUnit': scale, 'counts': dict(counts), 'surveyed': False}


def draw(layers):
    left, bottom, right, top = union_all(list(layers.values())).bounds
    width, height = right - left, top - bottom
    factor = min(1100 / width, 720 / height)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 880" font-family="system-ui, sans-serif">',
           '<rect width="1200" height="880" fill="#faf8f2"/>',
           '<text x="40" y="42" font-size="24" fill="#313d38">Scan projection — unverified</text>']
    for index, (kind, color) in enumerate(COLORS.items()):
        if kind not in layers:
            continue
        x = 40 + index * 156
        svg.append(f'<rect x="{x}" y="824" width="22" height="22" fill="{color}"/>')
        svg.append(f'<text x="{x+32}" y="842" font-size="19" fill="#313d38">{kind.title()}</text>')
        for shape in get_parts(layers[kind]):
            paths = []
            for ring in [shape.exterior, *shape.interiors]:
                coords = ' '.join(f'{600+(a-(left+right)/2)*factor:.3f},{436-(b-(top+bottom)/2)*factor:.3f}'
                                  for a, b in ring.coords)
                paths.append(f'M{coords}Z')
            svg.append(f'<path fill="{color}" fill-rule="evenodd" d="{" ".join(paths)}"/>')
    return '\n'.join([*svg, '</svg>'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scan', type=Path)
    source = parser.parse_args().scan.resolve(strict=True)
    if source.suffix.lower() != '.usdz' or not source.is_relative_to(ROOT / 'inputs/scans'):
        parser.error('Expected a local USDZ under inputs/scans/')
    layer = Sdf.Layer.FindOrOpen(str(source))
    if layer.GetExternalReferences():
        raise ValueError('Standalone USDZ required; external layer references are not loaded')
    layers, report = project(Usd.Stage.Open(layer, load=Usd.Stage.LoadNone))
    with source.open('rb') as stream:
        report['sha256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
    os.umask(0o077)
    output = ROOT / 'output/private'
    output.mkdir(parents=True, exist_ok=True)
    (output / f'{source.stem}.svg').write_text(draw(layers))
    (output / f'{source.stem}.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report['counts']))


if __name__ == '__main__':
    main()
