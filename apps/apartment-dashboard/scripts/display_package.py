"""Compile reviewed private display inputs into a new, immutable package directory.

Source v1: mode (preview/live), plan_sha256, rooms, devices, normalized pins
and bindings. A live binding records id, verified: true and the stable HA
registry_id (never the mutable entity name). Preview has no bindings.
Preferences v1 pin the same mode and art. Ordered rooms/devices contain id and
an optional name override. A pin with just id removes that placement.

Only roster.json and plan.svg are browser assets. Checksums detect mixed
revisions, not authenticity: the local inputs and release path must be trusted.
"""

import argparse
import json
import math
import os
import re
import stat
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from hashlib import sha256
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
CHECKOUT = APP.parent.parent if APP.parent.name == 'apps' else APP
MAX_BYTES = 10 * 1024 * 1024
HA_KEY = re.compile(r'd[0-9a-f]{12}')
DIGEST = re.compile(r'[0-9a-f]{64}')


def _require(ok, message='Invalid display package'):
    if not ok:
        raise ValueError(message)


def _fields(obj, *names):
    _require(isinstance(obj, dict) and obj.keys() == set(names))


def _encode(value):
    return (json.dumps(value, sort_keys=True, allow_nan=False, separators=(',', ':')) + '\n').encode()


def _decode(data):
    def unique(pairs):
        obj = dict(pairs)
        _require(len(obj) == len(pairs), 'Duplicate JSON key')
        return obj

    try:
        return json.loads(data.decode('utf-8'), object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise ValueError('Invalid display JSON') from None


def _digest(data):
    return sha256(data).hexdigest()


def _private(directory: Path):
    path = directory.resolve(strict=True)
    info = path.stat()
    _require(path == directory.absolute() and not path.is_relative_to(CHECKOUT)
             and stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
             'Use a private directory outside the checkout, without symlinks')


def _read(path: Path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as file:
        info = os.fstat(file.fileno())
        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                 and not info.st_mode & 0o077 and info.st_size <= MAX_BYTES, 'Unsafe private file')
        data = file.read(info.st_size + 1)
        _require(len(data) == info.st_size, 'Private file changed during read')
        return data


def _create(path: Path, data: bytes):
    _require(len(data) <= MAX_BYTES, 'Display file too large')
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as file:
        file.write(data)


# Passive drawing subset: no document directives, stylesheets, event handlers,
# foreign content, media, animation, base URLs or external paint servers.
_SVG = '{http://www.w3.org/2000/svg}'
_TAGS = {_SVG + tag for tag in (
    'svg', 'title', 'desc', 'defs', 'g', 'linearGradient', 'radialGradient', 'stop', 'pattern',
    'clipPath', 'filter', 'feDropShadow', 'path', 'rect', 'line', 'polyline', 'polygon',
    'circle', 'ellipse', 'text', 'use',
)}
_ATTRIBUTES = {
    'id', 'class', 'role', 'aria-hidden', 'aria-label', 'viewBox', 'width', 'height',
    'x', 'x1', 'x2', 'y', 'y1', 'y2', 'cx', 'cy', 'r', 'rx', 'ry', 'dx', 'dy',
    'transform', 'd', 'points', 'opacity', 'display', 'offset', 'patternUnits', 'gradientUnits',
    'gradientTransform', 'stdDeviation', 'stop-opacity', 'flood-opacity', 'stroke-opacity',
    'stroke-width', 'stroke-linecap', 'stroke-linejoin', 'stroke-dasharray', 'fill-opacity',
    'fill-rule', 'text-anchor', 'font-size', 'font-family', 'font-weight', 'preserveAspectRatio',
}
_PAINT = re.compile(r'#[0-9a-fA-F]{3,8}|[a-zA-Z]+|url\(#[\w-]+\)|var\(--[a-z-]+\)')
_COLORS = re.compile(r'\s*--[a-z-]+\s*:\s*#[a-fA-F0-9]{3,8}\s*')


def _validate_plan(data: bytes):
    _require(0 < len(data) <= MAX_BYTES and b'\0' not in data and b'<!' not in data and b'<?' not in data,
             'Unsafe SVG')
    try:
        root = ET.fromstring(data.decode('utf-8'))
        box = [float(x) for x in root.get('viewBox', '').replace(',', ' ').split()]
    except (ValueError, ET.ParseError):
        raise ValueError('Invalid SVG') from None
    _require(root.tag == _SVG + 'svg' and len(box) == 4 and all(map(math.isfinite, box))
             and box[2] > 0 and box[3] > 0, 'Invalid SVG viewBox')
    for node in root.iter():
        _require(node.tag in _TAGS, 'Unsupported SVG element')
        for key, value in node.attrib.items():
            if key == 'href':
                valid = node.tag == _SVG + 'use' and re.fullmatch(r'#[\w-]+', value)
            elif key == 'style':
                valid = all(_COLORS.fullmatch(item) for item in value.rstrip(' ;').split(';'))
            elif key in ('fill', 'stroke', 'filter', 'clip-path', 'color', 'stop-color', 'flood-color'):
                valid = _PAINT.fullmatch(value)
            else:
                valid = key in _ATTRIBUTES or re.fullmatch('data-[a-z0-9-]+', key)
            _require(valid, 'Unsupported SVG attribute')


def _key(value):
    _require(isinstance(value, str) and re.fullmatch('[a-zA-Z0-9_-]{1,64}', value), 'Invalid identifier')
    return value


def _name(value):
    _require(isinstance(value, str) and value.strip() and len(value) <= 256 and value.isprintable(),
             'Invalid label')


def _index(items):
    _require(isinstance(items, list))
    result = {}
    for item in items:
        _require(isinstance(item, dict))
        key = _key(item.get('id'))
        _require(key not in result, 'Ambiguous identifier')
        result[key] = item
    return result


ROOM_ICONS = {'bed', 'dining', 'sofa', 'desk', 'diya', 'room'}
LIGHT_ICONS = {'floorLamp', 'bedside', 'ceiling', 'wall', 'panelLight', 'bulb'}


def _icon(item, *, room):
    if 'icon' not in item:
        return ()
    choices = ROOM_ICONS if room else {'speaker'} if item.get('audio') else LIGHT_ICONS
    _require(isinstance(item['icon'], str) and item['icon'] in choices, 'Invalid display icon')
    return ('icon',)


def _roster(data, mode):
    _require(type(data['version']) is int and data['version'] == 1 and mode in ('live', 'preview'))
    rooms, devices = _index(data['rooms']), _index(data['devices'])
    _require(rooms and devices, 'Empty roster')
    for room in rooms.values():
        _fields(room, 'id', 'name', *_icon(room, room=True))
        _name(room['name'])
    for key, device in devices.items():
        _fields(device, 'id', 'room', 'name', 'audio', *_icon(device, room=False))
        _name(device['name'])
        _require(_key(device['room']) in rooms and type(device['audio']) is bool)
        _require(bool(HA_KEY.fullmatch(key)) == (mode == 'live'), 'Incorrect device identity type')
    return rooms, devices


def _ordered(items, preferences):
    order = _index(preferences)
    for item in order.values():
        _require(item.keys() <= {'id', 'name', 'icon'})
        if 'name' in item:
            _name(item['name'])
    # A retired id never transfers its alias or position to the replacement.
    result = [items[key] | item for key, item in order.items() if key in items]
    for entry in result:
        _icon(entry, room='audio' not in entry)
    result.extend(item for key, item in items.items() if key not in order)
    return result


def _position(pin):
    return all(type(pin.get(axis)) in (int, float) and 0 <= pin[axis] <= 1 for axis in ('x', 'y'))


def _placements(devices, marks, overrides):
    _require(isinstance(marks, list))
    lights = {key for key, item in devices.items() if not item['audio']}
    pins, ambiguous = {}, set()
    for pin in marks:
        _require(isinstance(pin, dict) and pin.keys() <= {'id', 'x', 'y'})
        key = _key(pin.get('id'))
        _require(key in lights, 'Placement without a matching light')
        if not _position(pin) or key in pins:
            ambiguous.add(key)
        pins[key] = pin
    for key, pin in _index(overrides).items():
        _require(len(pin) == 1 or (pin.keys() == {'id', 'x', 'y'} and _position(pin)), 'Invalid pin edit')
        if key not in lights:
            continue
        pins.pop(key, None)
        ambiguous.discard(key)
        if len(pin) > 1:
            pins[key] = pin
    for key in ambiguous:
        del pins[key]
    positions = Counter((p['x'], p['y']) for p in pins.values())
    ambiguous.update(k for k, p in pins.items() if positions[p['x'], p['y']] > 1)
    valid = [pins[k] for k in devices if k in pins and k not in ambiguous]
    return valid, sorted(ambiguous), sorted(lights - pins.keys() - ambiguous)


def _bindings(devices, entries, mode):
    if mode == 'preview':
        _require(entries == [], 'Preview cannot have HA bindings')
        return []
    by_id = _index(entries)
    _require(devices.keys() == by_id.keys(), 'Incomplete or unexpected bindings')
    result = []
    for key, device in devices.items():
        binding = by_id[key]
        _fields(binding, 'id', 'registry_id', 'verified')
        identity = binding['registry_id']
        _require(isinstance(identity, str) and re.fullmatch('[a-zA-Z0-9_-]{1,128}', identity)
                 and binding['verified'] is True, 'Unverified registry identity')
        digest = _digest(identity.encode())
        _require(key == 'd' + digest[:12], 'Registry identity mismatch')
        result.append({'id': key, 'audio': device['audio'], 'registry_sha256': digest, 'verified': True})
    return result


def _simulation(devices):
    records = []
    for key, device in devices.items():
        seed = sha256(key.encode()).digest()
        if device['audio']:
            state = {'playback': 'idle', 'muted': False, 'volume': 25}
        else:
            state = {'on': seed[0] % 3 != 0, 'brightness': 30 + seed[1] % 71, 'kelvin': 3000}
        records.append({'id': key, 'availability': 'available', **state})
    return records


def default_preferences(source: dict) -> dict:
    return {'version': 1, 'mode': source['mode'], 'plan_sha256': source['plan_sha256'],
            'rooms': [], 'devices': [], 'pins': []}


def _layers(data, rooms):
    if 'layers' not in data:
        return {}
    layers = data['layers']
    _fields(layers, 'regions', 'spill')
    for areas in layers.values():
        _require(isinstance(areas, dict) and areas.keys() <= rooms.keys())
        for parts in areas.values():
            _require(isinstance(parts, list) and 0 < len(parts) <= 32)
            for polygon in parts:
                _require(isinstance(polygon, list) and 3 <= len(polygon) <= 256)
                for point in polygon:
                    _require(isinstance(point, list) and len(point) == 2 and all(
                        type(axis) in (int, float) and 0 <= axis <= 1 for axis in point
                    ), 'Invalid drawing coordinates')
    _require(layers['spill'].keys() <= layers['regions'].keys())
    return {'layers': layers}


def _source(source):
    _require(isinstance(source, dict))
    optional = ('layers',) if 'layers' in source else ()
    _fields(source, 'version', 'mode', 'plan_sha256', 'rooms', 'devices', 'pins', 'bindings', *optional)
    _require(isinstance(source['plan_sha256'], str) and DIGEST.fullmatch(source['plan_sha256']))
    rooms, devices = _roster(source, source['mode'])
    return rooms, devices, _layers(source, rooms)


def _project(source, plan, preferences):
    rooms, devices, layers = _source(source)
    mode = source['mode']
    _require(source['plan_sha256'] == _digest(plan), 'Unapproved artwork revision')
    _validate_plan(plan)
    _fields(preferences, *default_preferences(source))
    _require(type(preferences['version']) is int and all(preferences[k] == source[k]
             for k in ('version', 'mode', 'plan_sha256')), 'Mismatched preferences')
    bindings = _bindings(devices, source['bindings'], mode)
    roster = {'version': 1, 'rooms': _ordered(rooms, preferences['rooms']),
              'devices': _ordered(devices, preferences['devices'])}
    ordered = _index(roster['devices'])
    pins, ambiguous, missing = _placements(ordered, source['pins'], preferences['pins'])
    roster['plan'] = {'pins': pins, **layers}
    report = {'ambiguous': ambiguous, 'unplaced': missing,
              'unverified': sorted(devices) if mode == 'preview' else []}
    return roster, report, bindings, ordered


def build_package(source: dict, plan: bytes, preferences: dict, directory: Path) -> dict:
    """Publish one fresh sibling atomically. Never write back to release inputs."""
    _private(directory.parent)
    if directory.exists() or directory.is_symlink():
        raise FileExistsError('Choose a new package directory')
    roster, report, bindings, ordered = _project(source, plan, preferences)
    mode = source['mode']
    files = {'roster.json': _encode(roster), 'plan.svg': plan, 'report.json': _encode(report)}
    if mode == 'live':
        files['bindings.json'] = _encode(bindings)
    else:
        files['readings.json'] = _encode(_simulation(ordered))
    manifest = {'version': 1, 'mode': mode, 'source_sha256': _digest(_encode(source)),
                'preferences_sha256': _digest(_encode(preferences)),
                'files': {name: _digest(data) for name, data in files.items()}}
    manifest['revision'] = _digest(_encode(manifest))
    with tempfile.TemporaryDirectory(dir=directory.parent) as staging:
        stage = Path(staging)
        for name, content in files.items():
            _create(stage / name, content)
        _create(stage / 'manifest.json', _encode(manifest))
        stage.rename(directory)
    return _summary(manifest, report, roster)


def _summary(manifest, report, roster):
    return {'mode': manifest['mode'], 'revision': manifest['revision'],
            'devices': len(roster['devices']), 'pins': len(roster['plan']['pins']),
            **{key: len(report[key]) for key in ('ambiguous', 'unplaced', 'unverified')}}


def _load(directory: Path, expected=None):
    _private(directory)
    manifest = _decode(_read(directory / 'manifest.json'))
    _fields(manifest, 'version', 'mode', 'revision', 'source_sha256', 'preferences_sha256', 'files')
    mode = manifest['mode']
    _require(mode in ('preview', 'live') and expected in (None, mode), 'Wrong display package mode')
    revision = manifest.pop('revision')
    _require(type(manifest['version']) is int and manifest['version'] == 1
             and revision == _digest(_encode(manifest))
             and all(isinstance(manifest[k], str) and DIGEST.fullmatch(manifest[k])
                     for k in ('source_sha256', 'preferences_sha256')), 'Invalid package revision')
    manifest['revision'] = revision
    names = {'roster.json', 'plan.svg', 'report.json', 'bindings.json' if mode == 'live' else 'readings.json'}
    _fields(manifest['files'], *names)
    _require(set(os.listdir(directory)) == names | {'manifest.json'}, 'Unexpected package contents')
    files = {}
    for name in names:
        data = _read(directory / name)
        _require(manifest['files'][name] == _digest(data), 'Package checksum mismatch')
        files[name] = data
    _validate_plan(files['plan.svg'])
    roster = _decode(files['roster.json'])
    _fields(roster, 'version', 'rooms', 'devices', 'plan')
    rooms, devices = _roster(roster, mode)
    _require(isinstance(roster['plan'], dict))
    _fields(roster['plan'], 'pins', *_layers(roster['plan'], rooms))
    pins, ambiguous, absent = _placements(devices, roster['plan']['pins'], [])
    _require(not ambiguous and pins == roster['plan']['pins'], 'Invalid packaged placements')
    report = _decode(files['report.json'])
    _fields(report, 'ambiguous', 'unplaced', 'unverified')
    _require(all(isinstance(group, list) and all(isinstance(k, str) for k in group) for group in report.values())
             and sorted(report['ambiguous'] + report['unplaced']) == absent
             and report['unverified'] == (sorted(devices) if mode == 'preview' else []))
    readings = None
    if mode == 'preview':
        readings = _simulation(devices)
        _require(_encode(readings) == files['readings.json'], 'Invalid simulation')
    else:
        bindings = _index(_decode(files['bindings.json']))
        _require(bindings.keys() == devices.keys(), 'Missing binding')
        for key, item in bindings.items():
            _fields(item, 'id', 'audio', 'registry_sha256', 'verified')
            digest = item['registry_sha256']
            _require(item['verified'] is True and item['audio'] is devices[key]['audio']
                     and isinstance(digest, str) and DIGEST.fullmatch(digest) and key == 'd' + digest[:12],
                     'Unverified device')
    return roster, files['plan.svg'], readings, _summary(manifest, report, roster)


def load_package(directory: Path) -> tuple[dict, bytes]:
    """Return only browser assets from either validated package type."""
    roster, plan, _, _ = _load(directory)
    return roster, plan


def load_live_package(directory: Path, *, revision: str | None = None) -> tuple[dict, bytes]:
    roster, plan, _, summary = _load(directory, 'live')
    _require(revision is None or revision == summary['revision'], 'Wrong private package revision')
    return roster, plan


def load_preview_package(directory: Path) -> tuple[dict, bytes, list]:
    roster, plan, readings, _ = _load(directory, 'preview')
    assert readings is not None
    return roster, plan, readings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for command, paths in [('init', 'source preferences'), ('build', 'source plan preferences directory'),
                           ('status', 'directory')]:
        sub = commands.add_parser(command)
        for field in paths.split():
            sub.add_argument(field, type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'status':
            result = _load(args.directory)[3]
        else:
            _private(args.source.parent)
            _private(args.preferences.parent)
            source = _decode(_read(args.source))
            if args.command == 'init':
                _source(source)
                _create(args.preferences, _encode(default_preferences(source)))
                return
            _private(args.plan.parent)
            result = build_package(source, _read(args.plan), _decode(_read(args.preferences)), args.directory)
        print(json.dumps(result, sort_keys=True))
    except (OSError, ValueError):
        parser.error('Cannot process private package; check inputs, permissions, revisions and destination')


if __name__ == '__main__':
    main()
