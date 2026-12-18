"""Run from the repository root with the Ansible Python and a verified wheel path."""

import json
import os
import secrets
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from edge import issue

HERE = Path(__file__).resolve().parent
APP = HERE.parents[2] / 'apps/apartment-dashboard'
HOST = 'display.lan.example.test'

# Construct an invented package using the app's regular release builder. Only
# the allowlisted code is in the image, and no private files enter the context.
BUILD = '''
import json, sys
from pathlib import Path
from scripts.display_image import BASE, build_release
from tests.gateway_lab import package_for
package = package_for(Path(sys.argv[1]), 'lamp')
release = build_release(sys.argv[2], BASE, Path(sys.argv[3]))
print(json.dumps({'image': release['image'], 'files': {p.name: p.read_text() for p in package.iterdir()}}))
'''

# Populate Linux volumes with real owner/mode checks even on Docker Desktop.
INIT = '''
import json, os, sys
from pathlib import Path
Path('/clock/synchronized').touch()
os.umask(0o077)
for name, data in {'token': 'fictional', **json.load(sys.stdin)}.items():
    p = Path('/token' if name == 'token' else '/package') / name
    p.write_text(data)
    p.chmod(0o400)
    os.chown(p, 10001, 10001)
for path in ('/token', '/package', '/state', '/run/lan', '/run/display-ha'):
    os.chmod(path, 0o700)
    os.chown(path, 10001, 10001)
'''


def run(lab, image, files):
    revision = json.loads(files['manifest.json'])['revision']
    edge = yaml.safe_load((HERE / 'edge.yml').read_text())
    viewer = yaml.safe_load((APP / 'gateway/compose.yaml').read_text())['services']['display']
    # Preserve production options, entrypoint, command and healthcheck. Replace
    # every host bind with disposable volumes, never even opening a live path.
    mounts = {'lan': '/run/lan', 'ha': '/run/display-ha', 'clock': '/run/systemd/timesync',
              'token': '/run/private', 'package': '/package', 'state': '/state'}
    viewer['volumes'] = [f'{key}:{target}' + ('' if key in ('lan', 'state') else ':ro')
                         for key, target in mounts.items()]
    viewer['restart'] = 'no'
    viewer['healthcheck']['interval'] = '1s'
    viewer['healthcheck']['retries'] = 8
    proxy = edge['services']['edge']
    proxy['volumes'] = ['lan:/run/lan:ro' if v.startswith('socket:') else v for v in proxy['volumes']]
    del proxy['networks']['back']
    # Run alongside DNS and edge rehearsals without sharing their network.
    edge['networks']['front']['ipam']['config'] = [{'subnet': '172.29.73.0/24'}]
    proxy['networks']['front']['ipv4_address'] = '172.29.73.2'
    guest = {'image': image, 'pull_policy': 'never', 'read_only': True, 'cap_drop': ['ALL'],
             'security_opt': ['no-new-privileges:true'], 'entrypoint': ['python', '-EsB', '-m', 'fixture'],
             'volumes': [f'{HERE}/viewer_guest.py:/opt/display/fixture.py:ro']}
    fixture = guest | {'network_mode': 'none', 'command': ['serve'],
                       'volumes': [*guest['volumes'], 'ha:/run/display-ha']}
    client = guest | {'command': ['probe'], 'networks': {'front': {'ipv4_address': '172.29.73.33'}},
                      'extra_hosts': [f'{HOST}:172.29.73.2'],
                      'volumes': [*guest['volumes'], f'{lab}/ca.crt:/ca.crt:ro']}
    setup = guest | {'user': '0', 'network_mode': 'none', 'cap_add': ['CHOWN'],
                     'entrypoint': ['python', '-IB', '-c', INIT],
                     'volumes': [f'{k}:{v}' for k, v in (mounts | {'clock': '/clock', 'token': '/token'}).items()]}
    compose = {'volumes': {k: {} for k in mounts}, 'networks': {'front': edge['networks']['front']},
               'services': {'edge': proxy, 'display': viewer, 'fixture': fixture, 'client': client, 'setup': setup}}
    config = lab / 'compose.json'
    config.write_text(json.dumps(compose))
    env = {**os.environ, 'LAB': str(lab), 'TIMESYNC_UID': '0', 'DISPLAY_IMAGE_SHA256': image.removeprefix('sha256:'),
           'DISPLAY_ORIGIN': f'https://{HOST}', 'DISPLAY_REVISION': revision}

    def invoke(*args, data=None):
        return subprocess.run(['docker', 'compose', '--env-file', os.devnull, '-p', lab.name, '-f', config, *args],
                              env=env, timeout=20, check=True, text=True, input=data, stdout=subprocess.PIPE).stdout

    def access(operation):
        return invoke('exec', '-T', 'display', 'python', '-EsB', '-c',
                      'from scripts.display_access import Access; from pathlib import Path; '
                      f'a=Access(Path("/state/viewers")); {operation}')

    try:
        invoke('run', '--rm', '-T', 'setup', data=json.dumps(files))
        invoke('up', '--pull', 'never', '--no-build', '--wait', '--wait-timeout', '12', 'fixture', 'display', 'edge')
        grant = access('print(a.issue("lab", 60))')
        session = invoke('run', '--rm', '-T', 'client', data=grant)
        access('a.revoke("lab")')
        invoke('run', '--rm', '-T', 'client', 'revoked', data=session)
    finally:
        invoke('down', '--volumes', '--timeout', '1')


if __name__ == '__main__':
    endpoint = os.getenv('DOCKER_HOST') or subprocess.check_output(
        ['docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'], text=True)
    if not endpoint.startswith('unix://'):
        raise SystemExit('Local Docker required')
    with TemporaryDirectory(prefix='lan-viewer-') as work:
        root = Path(work).resolve()
        os.umask(0o022)
        inventory = root / 'inventory.yml'
        inventory.write_text((HERE / 'inventory.yml').read_text().replace('172.29.71.', '172.29.73.'))
        subprocess.run([sys.executable, HERE.parents[1] / 'roles/services/lan/render.py', inventory,
                        root / 'config'], check=True)
        (root / 'Caddyfile').write_bytes((root / 'config/Caddyfile').read_bytes())
        issue(root)
        package = json.loads(subprocess.check_output([APP / '.venv/bin/python', '-B', '-c', BUILD, root,
                             f'0.{secrets.randbelow(999999)}.1', Path(sys.argv[1]).resolve()], cwd=APP))
        try:
            run(root, **package)
        finally:
            subprocess.run(['docker', 'image', 'rm', package['image']], check=True, stdout=subprocess.DEVNULL)
        print('PASS: private HA source → networkless gateway → Caddy → paired HTTPS/WSS client; revocation enforced')
