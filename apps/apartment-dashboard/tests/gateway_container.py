"""Rehearse the pinned gateway image offline, without HA or published ports."""

import argparse
import json
import secrets
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path

from scripts.display_image import BASE, build_release, local_docker
from tests.gateway_lab import package_for

# The guest process owns only the test inputs and the viewer database. Run the
# real CLI independently; after a forced stop the next image inherits the DB.
GUEST = '''
import json, os, socket, subprocess, sys, time
from pathlib import Path
from scripts.display_access import Access

version, files, previous = json.load(sys.stdin)
assert json.loads(Path('release.json').read_bytes())['version'] == version
assert os.getuid() == 10001 and not os.access('.', os.W_OK)
os.umask(0o077)
package = Path('/private/package')
package.mkdir()
for name, content in files.items():
    (package / name).write_text(content)
revision = json.loads(files['manifest.json'])['revision']
Path('/private/token').write_text('fictional')
cli = [sys.executable, '-EsB', '-m', 'scripts.display_gateway',
       '--origin', 'https://display.example.test', '--socket', '/run/lan/display.sock',
       '--database', '/state/viewers', '--package', str(package), '--revision', revision,
       '--upstream', 'unix:///run/display-ha/ha.sock', '--token-file', '/private/token']
worker = subprocess.Popen(cli)
try:
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(3)
        deadline = time.monotonic() + 5
        while True:
            try:
                s.connect('/run/lan/display.sock')
                break
            except (ConnectionRefusedError, FileNotFoundError):
                if worker.poll() is not None or time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        s.sendall(b'GET /roster.json HTTP/1.1\\r\\nHost: display.example.test\\r\\nConnection: close\\r\\n\\r\\n')
        assert s.makefile('rb').readline().startswith(b'HTTP/1.1 401 ')
    operator = Access(Path('/state/viewers'))
    if previous:
        assert 'revocations=1 ' in operator.status('retired')
        assert operator.redeem(previous) is None
    else:
        operator.issue('retired', 60)
        operator.revoke('retired')
    print(operator.issue('wall', 60))
finally:
    worker.terminate()
    worker.wait(timeout=5)
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wheel', type=Path)
    args = parser.parse_args()
    docker = local_docker()
    with tempfile.TemporaryDirectory() as temp, ExitStack() as cleanup:
        root = Path(temp).resolve()
        run = [*docker, 'run', '--rm', '--pull=never', '--network=none', '--read-only', '--cap-drop=ALL',
               '--security-opt=no-new-privileges', '--entrypoint=python']

        def volume():
            name = subprocess.check_output([*docker, 'volume', 'create'], text=True).strip()
            cleanup.callback(subprocess.run, [*docker, 'volume', 'rm', name], check=True, stdout=subprocess.DEVNULL)
            return name

        run.extend(['-v', f'{volume()}:/state'])
        # A macOS bind mount can map files to the container user. Use a separate
        # volume with a fictional non-root timesyncd owner, read-only to the gateway.
        clock = f'{volume()}:/run/systemd/timesync'
        run.extend(['-e', 'TIMESYNC_UID=4242'])
        subprocess.run([*run, '-v', clock, '--cap-add=CHOWN', BASE, '-c',
                        ('import os, pathlib; marker = pathlib.Path("/run/systemd/timesync/synchronized"); '
                         'marker.touch(mode=0o644); os.chown(marker, int(os.environ["TIMESYNC_UID"]), -1); '
                         'os.chmod("/state", 0o700); os.chown("/state", 10001, 10001)')], check=True)
        run.extend(['-v', f'{clock}:ro', '-i'])
        for directory in ('/run/lan', '/private'):
            run.extend(['--tmpfs', f'{directory}:rw,nosuid,nodev,noexec,uid=10001,gid=10001,mode=0700'])
        releases = []
        nonce = secrets.randbelow(999999)
        for i in (1, 2):
            version = f'0.{nonce}.{i}'
            image = build_release(version, BASE, args.wheel)['image']
            cleanup.callback(subprocess.run, [*docker, 'image', 'rm', image], check=True, stdout=subprocess.DEVNULL)
            fixture = root / f'fixture{i}'
            fixture.mkdir(mode=0o700)
            package = package_for(fixture, f'fictional{i}')
            releases.append((image, version, {p.name: p.read_text() for p in package.iterdir()}))
        pending = None
        for image, version, files in [*releases, releases[0]]:
            pending = subprocess.check_output([*run, image, '-EsB', '-c', GUEST], text=True,
                                              input=json.dumps([version, files, pending]), timeout=15).strip()
        print('Gateway image update and rollback passed')


if __name__ == '__main__':
    main()
