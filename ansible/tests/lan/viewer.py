"""Rehearse the packaged viewer offline with a fictional socket or isolated Home Assistant."""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from edge import issue

HERE = Path(__file__).resolve().parent
APP = HERE.parents[2] / 'apps/apartment-dashboard'
HOST = 'display.lan.example.test'

# Run in the app's venv. Only the compiled binary enters the gateway image.
TOOLS = '''
import json, sys
from pathlib import Path
from scripts.display_image import build_release, local_docker
from tests.gateway_lab import FIXTURE_BASE, package_for
'''

# Set up Linux ownership before any guest starts. Never mount the credential
# directory in the package writer once HA owns it.
OWNERS = '''
import os
from pathlib import Path
os.umask(0o022)
Path('/clock/synchronized').touch(mode=0o644)
for path in ('/token', '/package', '/state', '/run/lan', '/run/display-ha'):
    os.chmod(path, 0o700)
    os.chown(path, 10001, 10001)
'''

WRITE = '''
import json, os, sys
from pathlib import Path
os.umask(0o077)
files = json.load(sys.stdin)
if Path('/token').is_dir():
    files['token'] = 'fictional'
for name, data in files.items():
    p = Path('/token' if name == 'token' else '/package') / name
    p.write_text(data)
    p.chmod(0o400)
    if os.getuid() == 0:
        os.chown(p, 10001, 10001)
'''
INIT = WRITE + OWNERS

READY = '''
import time
from pathlib import Path
ready = Path('/config/registry-id')
deadline = time.monotonic() + 30
while not ready.exists():
    if time.monotonic() >= deadline:
        raise SystemExit('Home Assistant relay not ready')
    time.sleep(0.1)
print(ready.read_text(), end='')
'''


def app(script, *args, data=None):
    return json.loads(subprocess.check_output([APP / '.venv/bin/python', '-B', '-c', TOOLS + script, *args],
                                              cwd=APP, text=True, input=data))


def local_fixture():
    docker, base = app('print(json.dumps([local_docker(), FIXTURE_BASE]))')
    image, = json.loads(subprocess.check_output([*docker, 'image', 'inspect', base]))
    if (image['Os'], image['Architecture']) != ('linux', 'arm64'):
        raise ValueError('Expected the cached Linux ARM64 Python fixture')
    return docker, base


def guest_mounts():
    # Match the pure Python wheel in the dashboard's uv.lock, without pip or network access.
    wheel = HERE.parents[2] / '.scratchpad/lan-cache/websockets-15.0.1-py3-none-any.whl'
    digest = 'f7a866fbc1e97b5c617ee4116daaa09b722101d4a3c170c787450ba409f9736f'
    with wheel.open('rb') as source:
        if file_digest(source, 'sha256').hexdigest() != digest:
            raise ValueError('Expected the locked websockets 15.0.1 pure Python wheel')
    return [f'{HERE}/viewer_guest.py:/fixture.py:ro', f'{wheel}:/websockets.whl:ro']


def build(version, binary):
    return app('print(json.dumps(build_release(sys.argv[1], Path(sys.argv[2]))["image"]))', version, binary)


def package(work, identity):
    return app('''
directory = package_for(Path(sys.argv[1]), sys.stdin.read())
print(json.dumps({p.name: p.read_text() for p in directory.iterdir()}))
''', work, data=identity)


def _pilot_services(lab, client):
    # Like the LAN host, Unbound and Caddy listen on one address, on different ports.
    resolver = yaml.safe_load((HERE / 'dns_docker.yml').read_text())['services']['resolver']
    del resolver['networks']
    resolver['network_mode'] = 'service:edge'
    (lab / 'unbound.conf').write_bytes((lab / 'config/unbound.conf').read_bytes())
    # Bypass Docker's embedded DNS so Unbound sees the actual /32 source.
    (lab / 'resolv.conf').write_text('nameserver 172.29.73.2\n')
    client['volumes'].append(f'{lab}/resolv.conf:/etc/resolv.conf:ro')
    denied = client | {'networks': {'front': {'ipv4_address': '172.29.73.34'}}}
    return {'resolver': resolver, 'denied': denied}


def run(lab, docker, base, image, ha_image, display_pilot):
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
    guest = {'image': base, 'pull_policy': 'never', 'read_only': True, 'cap_drop': ['ALL'],
             'security_opt': ['no-new-privileges:true'], 'logging': {'driver': 'none'},
             'user': '10001:10001', 'entrypoint': ['python', '-IB', '/fixture.py'],
             'volumes': guest_mounts()}
    isolated = guest | {'network_mode': 'none'}
    if ha_image:
        fixture = isolated | {
            'image': ha_image, 'entrypoint': ['python', '-IB', '/lab.py'], 'environment': {'HOME': '/config'},
            'tmpfs': [f'{path}:rw,nosuid,nodev,uid=10001,gid=10001,mode=0700' for path in ('/config', '/tmp')],
            'volumes': [f'{HERE}/viewer_ha.py:/lab.py:ro', 'ha:/run/display-ha', 'token:/run/private'],
        }
    else:
        fixture = isolated | {'command': ['serve'], 'volumes': [*guest['volumes'], 'ha:/run/display-ha']}
    client = guest | {'networks': {'front': {'ipv4_address': '172.29.73.33'}},
                      'volumes': [*guest['volumes'], f'{lab}/ca.crt:/ca.crt:ro']}
    setup = isolated | {'user': '0', 'cap_add': ['CHOWN'], 'entrypoint': ['python', '-IB', '-c', OWNERS],
                        'volumes': [f'{k}:{v}' for k, v in (mounts | {'clock': '/clock', 'token': '/token'}).items()]}
    stage = isolated | {'entrypoint': ['python', '-IB', '-c', WRITE],
                        'volumes': ['package:/package'] if ha_image else ['package:/package', 'token:/token']}
    services = {'fixture': fixture, 'setup': setup, 'stage': stage}
    compose = {'volumes': {k: {} for k in mounts}, 'networks': {'front': edge['networks']['front']},
               'services': services}
    config = lab / 'compose.json'
    config.write_text(json.dumps(compose))
    env = {**os.environ, 'LAB': str(lab), 'TIMESYNC_UID': '0', 'DISPLAY_IMAGE_SHA256': image.removeprefix('sha256:'),
           'DISPLAY_ORIGIN': f'https://{HOST}', 'DISPLAY_HA_ORIGIN': ''}

    def invoke(*args, data=None, timeout=30):
        return subprocess.run([*docker, 'compose', '--env-file', os.devnull, '-p', lab.name, '-f', config, *args],
                              env=env, timeout=timeout, check=True, text=True, input=data, stdout=subprocess.PIPE).stdout

    def probe(mode, credential):
        output = invoke('run', '--rm', '-T', 'client', mode, data=credential)
        if mode in ('probe', 'ha-pair'):
            if len(output.splitlines()) != 1 or not output.startswith('__Host-display='):
                raise RuntimeError('Expected one private viewer session')
        elif output:
            raise RuntimeError(f'Unexpected output from {mode}')
        return output

    try:
        invoke('run', '--rm', '-T', 'setup')
        invoke('up', '--pull', 'never', '--no-build', '-d', 'fixture')
        identity = 'lamp'
        if ha_image:
            identity = invoke('exec', '-T', 'fixture', 'python', '-IB', '-c', READY, timeout=35)
            if not re.fullmatch('[a-zA-Z0-9_-]{1,64}', identity):
                raise RuntimeError('Invalid HA registry identity')
        files = package(lab, identity)
        invoke('run', '--rm', '-T', 'stage', data=json.dumps(files))
        env['DISPLAY_REVISION'] = json.loads(files['manifest.json'])['revision']
        if ha_image:
            client['environment'] = {'DISPLAY_KEY': json.loads(files['roster.json'])['devices'][0]['id']}
        services.update(edge=proxy, display=viewer, client=client)
        targets = ['display', 'edge']
        if display_pilot:
            services.update(_pilot_services(lab, client))
            targets.append('resolver')
        else:
            client['extra_hosts'] = [f'{HOST}:172.29.73.2']
        config.write_text(json.dumps(compose))
        invoke('up', '--pull', 'never', '--no-build', '--wait', '--wait-timeout', '12', *targets)
        if display_pilot:
            invoke('run', '--rm', '-T', 'client', 'pilot')
            invoke('run', '--rm', '-T', 'denied', 'denied')
        grant = invoke('exec', '-T', 'display', '/gateway', 'issue', 'lab', '60')
        session = probe('ha-pair' if ha_image else 'probe', grant)
        if ha_image:
            for phase in ('change', 'drop', 'restore'):
                invoke('exec', '-T', 'fixture', 'touch', f'/config/{phase}')
                probe(f'ha-{phase}', session)
        invoke('exec', '-T', 'display', '/gateway', 'revoke', 'lab')
        probe('revoked', session)
        if ha_image:
            # A fixture crash must not count as a successful revocation.
            invoke('exec', '-T', 'fixture', 'python', '-IB', '-c',
                   'from pathlib import Path; assert Path("/run/private/token").stat().st_size > 0')
    finally:
        invoke('down', '--volumes', '--timeout', '1')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('--home-assistant', action='store_true', help='use isolated cached Home Assistant 2026.12.2')
    parser.add_argument('--display-pilot', action='store_true', help='use one restricted client and isolated LAN DNS')
    args = parser.parse_args()
    docker, base = local_fixture()
    ha_image = None
    if args.home_assistant:
        ha_image = subprocess.check_output([*docker, 'image', 'inspect', '--format', '{{.Id}}',
                                            'homeassistant/home-assistant:2026.12.2'], text=True).strip()
        if not re.fullmatch('sha256:[a-f0-9]{64}', ha_image):
            raise SystemExit('Expected a cached Home Assistant image ID')
    with TemporaryDirectory(prefix='lan-viewer-') as work:
        root = Path(work).resolve()
        os.umask(0o022)
        inventory = root / 'inventory.yml'
        source = (HERE / 'inventory.yml').read_text().replace('172.29.71.', '172.29.73.')
        if args.display_pilot:
            data = yaml.safe_load(source)
            lan = data['lan']
            lan.update(mode='display-pilot', services=lan['services'][:1], forwarders=[],
                       clients={'restricted': ['172.29.73.33/32'], 'household': [], 'admin': []})
            source = yaml.safe_dump(data)
        inventory.write_text(source)
        subprocess.run([sys.executable, HERE.parents[1] / 'roles/services/lan/render.py', inventory,
                        root / 'config'], check=True)
        (root / 'Caddyfile').write_bytes((root / 'config/Caddyfile').read_bytes())
        if args.display_pilot:
            issue(root, HOST)
        else:
            issue(root)
        image = build(f'0.{secrets.randbelow(999999)}.1', args.binary.resolve(strict=True))
        try:
            run(root, docker, base, image, ha_image, args.display_pilot)
        finally:
            subprocess.run([*docker, 'image', 'rm', '--no-prune', image], check=True, stdout=subprocess.DEVNULL)
        if args.display_pilot:
            print('PASS: display-pilot Unbound resolution, exact TLS leaf, second source denied DNS and HTTPS')
        if ha_image:
            print('PASS: isolated HA → loopback relay → networkless gateway → Caddy → paired HTTPS/WSS client; '
                  'delta, upstream loss, rename, recovery and viewer revocation')
        else:
            print('PASS: private HA source → networkless gateway → Caddy → paired HTTPS/WSS client; revocation enforced')
