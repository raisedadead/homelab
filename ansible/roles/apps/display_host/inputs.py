"""Controller-only: validate a reviewed package and fingerprint protected inputs."""

import json
import os
import re
import stat
import sys
from hashlib import sha256
from importlib import import_module
from pathlib import Path


def select(app, package, token, revision):
    sys.path.insert(0, str(app.resolve(strict=True)))
    load_live_package = import_module('scripts.display_package').load_live_package

    for directory in (package, token.parent):
        info = directory.lstat()
        if (directory.resolve(strict=True) != directory or directory.is_relative_to(app.resolve().parent.parent)
                or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
            raise ValueError('Unsafe input directory')
    files = {'token': token, **{item.name: item for item in package.iterdir()}}
    if files.keys() != {'token', 'manifest.json', 'plan.svg', 'bindings.json', 'roster.json', 'report.json'}:
        raise ValueError('Unexpected package')
    hashes = {}
    for name, path in files.items():
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or not 0 < info.st_size <= 10 * 1024 * 1024):
                raise ValueError('Unsafe input file')
            data = stream.read(info.st_size + 1)
            if len(data) != info.st_size or (name == 'token' and not re.fullmatch(rb'[a-zA-Z0-9_.-]{1,4096}\n?', data)):
                raise ValueError('Invalid input')
            hashes[name] = sha256(data).hexdigest()
    roster, _ = load_live_package(package, revision=revision)
    if not roster['devices'] or any(device['audio'] for device in roster['devices']):
        raise ValueError('Expected lights only')
    return hashes


if __name__ == '__main__':
    request = json.load(sys.stdin)
    print(json.dumps(select(Path(sys.argv[1]), Path(request['package']), Path(request['token']), request['revision'])))
