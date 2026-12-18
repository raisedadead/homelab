"""Build and smoke one local ARM64 candidate; no registry access or publication."""

import argparse
import json
import re
import subprocess
import tarfile
import tempfile
from hashlib import sha256
from pathlib import Path


def config_digest(path: Path) -> str:
    # Docker's image ID can name a manifest rather than its config. Read the
    # exact config bytes from the single platform archive consumed by Trivy.
    with tarfile.open(path, 'r:') as archive:
        def read(name):
            member = archive.getmember(name)
            if not member.isfile():
                raise ValueError('Expected a regular image metadata file')
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError('Missing image metadata')
            return stream.read()

        manifest, = json.loads(read('manifest.json'))
        raw = read(manifest['Config'])
    info = json.loads(raw)
    if (info['os'] != 'linux' or info['architecture'] != 'arm64'
            or info['config']['User'] != '10001:10001'
            or info['config']['Entrypoint'] != ['python', '-EsB', '-m', 'scripts.display_gateway']):
        raise ValueError('Unexpected gateway image or runtime')
    return 'sha256:' + sha256(raw).hexdigest()


RUNTIME_CHECK = '''
import sqlite3, websockets
from importlib.util import find_spec
from pathlib import Path

assert find_spec('pip') is None and find_spec('ensurepip') is None
assert not any(Path('/usr/local/bin').glob('pip*'))
for executable in ('/bin/busybox', '/bin/sh', '/usr/bin/ssl_client'):
    assert not Path(executable).exists() and not Path(executable).is_symlink(), executable
'''


def smoke(docker: list[str], image: str, version: str):
    from scripts.display_image import BASE
    from tests.gateway_container import GUEST
    from tests.gateway_lab import package_for

    run = [*docker, 'run', '--rm', '--pull=never', '--network=none', '--read-only', '--cap-drop=ALL',
           '--security-opt=no-new-privileges', '--entrypoint=python']
    volume = subprocess.check_output([*docker, 'volume', 'create'], text=True).strip()
    try:
        # The clock marker must belong to a different UID, even on Docker Desktop.
        clock = f'{volume}:/run/systemd/timesync'
        subprocess.run([*run, '-v', clock, BASE, '-c',
                        'from pathlib import Path; Path("/run/systemd/timesync/synchronized").touch(mode=0o644)'],
                       check=True)
        for path in ('/run/lan', '/private', '/state'):
            run.extend(['--tmpfs', f'{path}:rw,nosuid,nodev,noexec,uid=10001,gid=10001,mode=0700'])
        with tempfile.TemporaryDirectory() as work:
            package = package_for(Path(work).resolve(), 'fictional')
            files = {p.name: p.read_text() for p in package.iterdir()}
        # Reuse the networkless CLI, 401 and revocation fixture. Discard its one-use grant.
        subprocess.run([*run, '-v', f'{clock}:ro', '-e', 'TIMESYNC_UID=0', '-i', image, '-EsB', '-c',
                        RUNTIME_CHECK + GUEST],
                       input=json.dumps([version, files, None]), text=True, stdout=subprocess.DEVNULL,
                       check=True, timeout=20)
    finally:
        subprocess.run([*docker, 'volume', 'rm', volume], check=True, stdout=subprocess.DEVNULL)


def main():
    from scripts.display_image import BASE, build_release, local_docker

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version')
    parser.add_argument('wheel', type=Path)
    parser.add_argument('--archive', type=Path, help='Keep a new local scan archive')
    parser.add_argument('--result', type=Path, help='Write candidate JSON to a new file instead of stdout')
    args = parser.parse_args()
    docker = local_docker()
    release = build_release(args.version, BASE, args.wheel)
    image = release['image']
    if not re.fullmatch('sha256:[a-f0-9]{64}', image):
        raise ValueError('Expected an immutable build ID')
    with tempfile.TemporaryDirectory() as work:
        path = args.archive or Path(work) / 'gateway.tar'
        with path.open('xb') as stream:
            subprocess.run([*docker, 'image', 'save', '--platform=linux/arm64', image], stdout=stream, check=True)
        release['config'] = config_digest(path)
    smoke(docker, image, args.version)
    if args.result is None:
        print(json.dumps(release))
    else:
        with args.result.open('x') as stream:
            json.dump(release, stream)


if __name__ == '__main__':
    main()
