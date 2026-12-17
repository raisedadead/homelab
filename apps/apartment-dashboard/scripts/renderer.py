"""Fetch the official card and its matching Three.js bundle, never household data."""

import hashlib
from pathlib import Path
from urllib.request import urlopen

VERSION = 'v2.12.4'
BASE = f'https://github.com/Hollako/Home-Assistant-3D-Floorplan/releases/download/{VERSION}'
ASSETS = {
    'Home-Assistant-3D-Floorplan.js': '4b6188e35ee4a1b304d207d799d0b95e54be9cdd9cde2c92df17160c81547e07',
    'three.bundle.min.js': '704f2e5529d70595e7859d67822dbc204aa2d199e0503bc4e5b0e9e6e13dc2c7',
}


def prepare():
    target = Path('output/preview')
    target.mkdir(parents=True, exist_ok=True)
    for name, digest in ASSETS.items():
        path = target / name
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
            continue
        with urlopen(f'{BASE}/{name}', timeout=30) as response:
            data = response.read(2_000_000)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f'Unexpected release checksum for {name}')
        path.write_bytes(data)


if __name__ == '__main__':
    prepare()
