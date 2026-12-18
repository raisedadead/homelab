"""Select one reviewed room without changing the live display package."""

import json
import os
import re
import sys
import warnings
from getpass import GetPassWarning, getpass
from pathlib import Path

from scripts.display_package import (
    DIGEST,
    _create,
    _encode,
    _name,
    _private,
    _require,
    load_live_package,
)


def write_scope(package: Path, revision: str, room_name: str, area: str, output: Path,
                speaker_sha256: str | None = None, speaker_name: str | None = None) -> dict[str, int]:
    _require(package.is_absolute() and output.is_absolute() and DIGEST.fullmatch(revision))
    _private(output.parent)
    _require(not os.path.lexists(output.parent / 'manifest.json'), 'Keep policy outside display packages')
    roster, _ = load_live_package(package, revision=revision)
    rooms = [room['id'] for room in roster['rooms'] if room['name'] == room_name]
    _require(len(rooms) == 1 and re.fullmatch('[a-zA-Z0-9_-]{1,128}', area))
    devices = roster['devices']
    lights = sum(device['room'] == rooms[0] for device in devices)
    _require(lights and not any(device['audio'] for device in devices))
    policy: dict = {'room': rooms[0], 'area': area}
    _require((speaker_sha256 is None) == (speaker_name is None))
    if speaker_sha256 is not None:
        _require(DIGEST.fullmatch(speaker_sha256))
        _name(speaker_name)
        # Avoid even a display-key collision with a light outside the selected room.
        speaker_id = 'd' + speaker_sha256[:12]
        _require(all(device['id'] != speaker_id for device in devices))
        policy['speaker'] = {'registry_sha256': speaker_sha256, 'name': speaker_name}
    _create(output, _encode(policy))
    return {'lights': lights, 'speakers': int('speaker' in policy)}


def main():
    usage = ('Usage: python -m scripts.office_scope [--speaker]\n'
             'Enter absolute private paths, reviewed revision, exact room label and HA area ID at prompts.\n'
             'For optional speaker status, supply the lowercase SHA-256 of its verified HA entity registry\n'
             'entry ID (UTF-8, no newline), not an entity name, device ID or display label.')
    if sys.argv[1:] in (['-h'], ['--help']):
        print(usage)
        return
    if sys.argv[1:] not in ([], ['--speaker']):
        raise SystemExit(usage)
    # Never echo a private value or fall back to ordinary stdin without a terminal.
    warnings.simplefilter('error', GetPassWarning)
    try:
        package = Path(getpass('Reviewed package directory: '))
        revision = getpass('Reviewed package revision: ')
        room = getpass('Exact reviewed room label: ')
        area = getpass('Home Assistant area ID: ')
        output = Path(getpass('New private policy file: '))
        digest = name = None
        if sys.argv[1:]:
            digest = getpass('Verified speaker registry ID SHA-256: ')
            name = getpass('Speaker label: ')
        counts = write_scope(package, revision, room, area, output, digest, name)
    except (OSError, ValueError, EOFError, GetPassWarning):
        raise SystemExit('Cannot select room; check private inputs, revision and new destination') from None
    print(json.dumps(counts))


if __name__ == '__main__':
    main()
