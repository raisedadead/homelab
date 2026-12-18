"""Rehearse the scratch gateway offline, without HA, host mounts or published ports."""

import argparse
import json
import secrets
import subprocess
import tarfile
import tempfile
import time
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from pathlib import Path

from scripts.display_image import build_release, local_docker
from scripts.display_package import build_package, default_preferences

ORIGIN = 'https://display.example.test'
ISOLATION = ['--pull=never', '--network=none', '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges']


def _package(path: Path, identity: str) -> str:
    plan = (Path(__file__).with_name('fixtures') / 'display.svg').read_bytes()
    key = 'd' + sha256(identity.encode()).hexdigest()[:12]
    source = {
        'version': 1, 'mode': 'live', 'plan_sha256': sha256(plan).hexdigest(),
        'rooms': [{'id': 'one', 'name': 'Gallery'}],
        'devices': [{'id': key, 'room': 'one', 'name': 'Lamp', 'audio': False}],
        'bindings': [{'id': key, 'registry_id': identity, 'verified': True}],
        'pins': [{'id': key, 'x': 0.24, 'y': 0.31}],
    }
    return build_package(source, plan, default_preferences(source), path)['revision']


def _stage(docker: list[str], image: str, volume: str, uid: int, directories: list[Path]):
    # No process runs in the staging container. Match both the archive and
    # Docker's copy user, including directory owners, without host UID mapping.
    def owner(member: tarfile.TarInfo):
        member.uid = member.gid = uid
        member.uname = member.gname = ''
        return member

    with tempfile.TemporaryFile() as stream:
        with tarfile.open(fileobj=stream, mode='w') as archive:
            for directory in directories:
                archive.add(directory, arcname=directory.name, filter=owner)
        stream.seek(0)
        container = subprocess.check_output([
            *docker, 'create', *ISOLATION, '--user', f'{uid}:{uid}', '-v', f'{volume}:/fixture', image,
        ], text=True).strip()
        try:
            subprocess.run([*docker, 'cp', '-a', '-', f'{container}:/fixture'], stdin=stream, check=True)
        finally:
            subprocess.run([*docker, 'rm', container], check=True, stdout=subprocess.DEVNULL)


@contextmanager
def gateway_volume(docker: list[str], image: str, root: Path, directories: list[Path]):
    state, private, clock = root / 'state', root / 'private', root / 'clock'
    state.mkdir(mode=0o700)
    private.mkdir(mode=0o700)
    token = private / 'token'
    token.write_text('fictional')
    token.chmod(0o400)
    clock.mkdir()
    clock.chmod(0o755)
    marker = clock / 'synchronized'
    marker.touch()
    marker.chmod(0o644)

    volume = subprocess.check_output([*docker, 'volume', 'create'], text=True).strip()
    try:
        _stage(docker, image, volume, 10001, [state, private, *directories])
        _stage(docker, image, volume, 4242, [clock])
        yield volume
    finally:
        subprocess.run([*docker, 'volume', 'rm', volume], check=True, stdout=subprocess.DEVNULL)


def mount(volume: str, directory: str, target: str, readonly=True):
    options = f'type=volume,src={volume},volume-subpath={directory},dst={target},volume-nocopy'
    return '--mount=' + options + (',readonly' if readonly else '')


@contextmanager
def running_gateway(docker: list[str], volume: str, image: str, package: Path, revision: str, *,
                    socket_mount='--tmpfs=/run/lan:rw,nosuid,nodev,noexec,uid=10001,gid=10001,mode=0700'):
    container = subprocess.check_output([
        *docker, 'create', *ISOLATION, '-e', 'TIMESYNC_UID=4242', socket_mount,
        mount(volume, 'state', '/state', readonly=False), mount(volume, 'private', '/run/private'),
        mount(volume, package.name, '/package'), mount(volume, 'clock', '/run/systemd/timesync'),
        image, 'serve', ORIGIN, revision,
    ], text=True).strip()
    cli = [*docker, 'exec', container, '/gateway']

    def operator(*args: str):
        return subprocess.run([*cli, *args], capture_output=True, text=True, check=True, timeout=5).stdout.strip()

    try:
        subprocess.run([*docker, 'start', container], check=True, stdout=subprocess.DEVNULL)
        # Health succeeds only for an anonymous HTTP 401 on the protected roster.
        deadline = time.monotonic() + 5
        while subprocess.run([*cli, 'health', ORIGIN], capture_output=True, check=False, timeout=5).returncode:
            if time.monotonic() >= deadline:
                raise ValueError('Gateway failed anonymous denial check')
            time.sleep(0.05)
        yield operator
    finally:
        # Force the next release to reopen the same on-disk state after a hard stop.
        subprocess.run([*docker, 'rm', '-f', container], check=True, stdout=subprocess.DEVNULL)


def _exercise(docker: list[str], releases: list[tuple[str, str]]):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work).resolve()
        packages = {}
        for i, (image, version) in enumerate(dict.fromkeys(releases)):
            config = json.loads(subprocess.check_output([*docker, 'image', 'inspect', image]))[0]['Config']
            if (config['User'] != '10001:10001' or config['Entrypoint'] != ['/gateway']
                    or config['Labels']['org.opencontainers.image.version'] != version):
                raise ValueError('Unexpected gateway image or version')
            path = root / f'package{i}'
            packages[image] = path, _package(path, f'fictional{i}')

        with gateway_volume(docker, releases[0][0], root, [path for path, _ in packages.values()]) as volume:
            retired = None
            for step, (image, _) in enumerate(releases):
                with running_gateway(docker, volume, image, *packages[image]) as operator:
                    retired = _viewers(operator, retired, step + 1 < len(releases))


def _viewers(operator, retired: str | None, switching: bool) -> str:
    def issue(viewer: str):
        # Never print the grant or put it in another process's argument list.
        if not operator('issue', viewer, '60') or ' pending=1 ' not in operator('status', viewer):
            raise ValueError('Gateway failed to issue a pending grant')

    if retired is None:
        issue('retired')
        operator('revoke', 'retired')
    current = operator('status', 'retired')
    if not current.startswith('clock=ok bound=1 pending=0 active=0 revocations=1 '):
        raise ValueError('Gateway failed to retain a revocation')
    # A package change must clear all pending grants, but not the original
    # per-viewer revocation record, including its timestamp, even on rollback.
    if (retired is not None and current != retired) or operator('status') != current:
        raise ValueError('Gateway lost revocations or retained an obsolete grant')
    if switching:
        issue('wall')
    return current


def smoke(docker: list[str], image: str, version: str):
    _exercise(docker, [(image, version)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    args = parser.parse_args()
    docker = local_docker()
    with ExitStack() as cleanup:
        releases = []
        nonce = secrets.randbelow(999999)
        for i in (1, 2):
            version = f'0.{nonce}.{i}'
            image = build_release(version, args.binary)['image']
            cleanup.callback(subprocess.run, [*docker, 'image', 'rm', image], check=True, stdout=subprocess.DEVNULL)
            releases.append((image, version))
        _exercise(docker, [*releases, releases[0]])
    print('Gateway image update and rollback passed')


if __name__ == '__main__':
    main()
