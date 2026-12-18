"""Run with -m tests.gateway_container. Cached test interpreter, no HA, IP network or published ports."""

import json
import secrets
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path

from scripts.display_assets import ROOT
from scripts.display_image import build, local_docker
from scripts.display_release import publish
from tests.gateway_lab import package_for

# Test only. The production builder requires Python 3.13 Alpine and a locked wheel.
BASE = 'homeassistant/home-assistant@sha256:03c0f60f78b6957be16883a996aca11ba3b8bb9cdde4110e6f926a85cdcb2c6d'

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
        # root-owned volume to model the host's read-only timesyncd marker.
        clock = f'{volume()}:/run/systemd/timesync'
        releases = []
        try:
            subprocess.run([*run, '-v', clock, '--cap-add=CHOWN', BASE, '-c',
                            ('import os, pathlib; pathlib.Path("/run/systemd/timesync/synchronized").touch(); '
                             'os.chmod("/state", 0o700); os.chown("/state", 10001, 10001)')], check=True)
            run.extend(['-v', f'{clock}:ro', '-i'])
            for directory in ('/run/lan', '/private'):
                run.extend(['--tmpfs', f'{directory}:rw,nosuid,nodev,noexec,uid=10001,gid=10001,mode=0700'])
            nonce = secrets.randbelow(999999)
            for i in (1, 2):
                context = root / f'build{i}'
                context.mkdir(mode=0o700)
                version = f'0.{nonce}.{i}'
                publish(ROOT, context / 'app', version=version)
                image = build(BASE, context)
                fixture = root / f'fixture{i}'
                fixture.mkdir(mode=0o700)
                package = package_for(fixture, f'fictional{i}')
                releases.append((image, version, {p.name: p.read_text() for p in package.iterdir()}))
            pending = None
            for image, version, files in [*releases, releases[0]]:
                pending = subprocess.check_output([*run, image, '-EsB', '-c', GUEST], text=True,
                                                  input=json.dumps([version, files, pending]), timeout=15).strip()
            print('Gateway image update and rollback passed')
        finally:
            for image, _, _ in releases:
                subprocess.run([*docker, 'image', 'rm', image], check=True, stdout=subprocess.DEVNULL)


if __name__ == '__main__':
    main()
