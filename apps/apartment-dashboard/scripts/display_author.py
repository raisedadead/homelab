"""Pipe-only adapter for the Mac editor. No browser-supplied paths or bindings."""

import base64
import fcntl
import os
import stat
import sys
import tempfile
from pathlib import Path

from scripts.display_package import (
    LIGHT_ICONS,
    MAX_BYTES,
    ROOM_ICONS,
    _decode,
    _digest,
    _encode,
    _fields,
    _index,
    _placements,
    _private,
    _project,
    _read,
    _require,
)


class Conflict(ValueError):
    """An input changed since the editor opened."""


def _snapshot(directory):
    _private(directory)
    _require(not os.path.lexists(directory / 'manifest.json'))
    files = tuple(_read(directory / name) for name in ('source.json', 'plan.svg', 'preferences.json'))
    revision = _digest(''.join(map(_digest, files)).encode())
    return revision, files


def _layout(source, plan, preferences):
    roster, report, _, ordered = _project(source, plan, preferences)
    _require(source['mode'] == 'live' and not report['ambiguous']
             and not any(item['audio'] for item in roster['devices']))
    _require(not _placements(ordered, source['pins'], [])[1])
    _require(len(_encode(roster)) <= MAX_BYTES)
    return {'rooms': roster['rooms'], 'devices': roster['devices'], 'pins': roster['plan']['pins']}


def open_layout(directory: Path):
    revision, (data, plan, saved) = _snapshot(directory)
    source = _decode(data)
    current = _layout(source, plan, _decode(saved))
    # Only display fields cross the pipe. Source overrides can be cleared individually.
    base = {key: source[key] for key in ('rooms', 'devices', 'pins')}
    return {'revision': revision, 'current': current, 'base': base,
            'icons': {'room': sorted(ROOM_ICONS), 'fixture': sorted(LIGHT_ICONS)},
            'digest': source['plan_sha256'], 'image': 'data:image/svg+xml;base64,' + base64.b64encode(plan).decode()}


def save_layout(directory: Path, revision: str, preferences: dict):
    _private(directory)
    # Lock the directory, not the preferences inode that gets replaced on save.
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        actual, (data, plan, saved) = _snapshot(directory)
        if revision != actual:
            raise Conflict
        source = _decode(data)
        previous = _decode(saved)
        _layout(source, plan, previous)
        _layout(source, plan, preferences)
        merged = preferences.copy()
        for field in ('rooms', 'devices', 'pins'):
            known = _index(source['rooms' if field == 'rooms' else 'devices'])
            _require(_index(preferences[field]).keys() <= known.keys())
            # Preserve unrelated, retired overrides without admitting new identities.
            retired = [item for item in previous[field] if item['id'] not in known]
            if retired:
                merged[field] = preferences[field] + retired
        encoded = _encode(merged)
        _require(len(encoded) <= MAX_BYTES)
        target = directory / 'preferences.json'
        with tempfile.NamedTemporaryFile(dir=directory, delete_on_close=False) as staging:
            staging.write(encoded)
            staging.flush()
            os.fsync(staging.fileno())
            staging.close()
            if _snapshot(directory)[0] != revision:
                raise Conflict
            os.replace(staging.name, target)
            os.fsync(fd)
            _require(_read(target) == encoded)
    finally:
        os.close(fd)


def main():
    try:
        mode = os.fstat(sys.stdout.fileno()).st_mode
        _require(stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode))
        directory = Path(sys.argv[1])
        request = sys.stdin.buffer.read(MAX_BYTES + 1)
        _require(len(request) <= MAX_BYTES)
        if not request:
            sys.stdout.buffer.write(_encode(open_layout(directory)))
        else:
            change = _decode(request)
            _fields(change, 'revision', 'preferences')
            save_layout(directory, **change)
    except Conflict:
        sys.exit(2)
    except (ValueError, OSError):
        sys.exit(1)


if __name__ == '__main__':
    main()
