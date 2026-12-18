"""Private child of rust_browser.mjs: synthetic HA, packaged viewer and raw TLS relay."""

import base64
import ipaddress
import json
import os
import re
import secrets
import selectors
import signal
import socket
import stat
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from edge import issue
from viewer import APP, HERE, HOST, OWNERS, READY, WRITE, build, local_fixture, package

ORIGIN = f'https://{HOST}'
PARENT = 'ha.lan.example.test'
SIBLING = 'other.lan.example.test'
SUBNET = ipaddress.ip_network('172.29.75.0/24')
CADDY = str(SUBNET[2])
HA = ('homeassistant/home-assistant:2026.12.2@sha256:'
      '03c0f60f78b6957be16883a996aca11ba3b8bb9cdde4110e6f926a85cdcb2c6d')


def preflight(docker, proxy):
    def query(*args):
        try:
            return subprocess.check_output([*docker, *args], stderr=subprocess.DEVNULL, text=True, timeout=10).split()
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            raise SystemExit('Local Docker preflight failed; check cached lab images and networks') from None

    ids = query('network', 'ls', '-q')
    if ids:
        fmt = '{{range .IPAM.Config}}{{if .Subnet}}{{println .Subnet}}{{end}}{{end}}'
        for value in query('network', 'inspect', '--format', fmt, *ids):
            try:
                network = ipaddress.ip_network(value, strict=False)
            except ValueError:
                raise SystemExit('Invalid Docker subnet') from None
            if network.version == 4 and network.overlaps(SUBNET):
                raise SystemExit('Browser lab subnet overlaps an existing Docker network')
    query('image', 'inspect', '--format', '{{.Id}}', HA, proxy['image'])
    return set(query('image', 'ls', '-aq', '--no-trunc'))


def certificate(directory, host):
    issue(directory, host)
    leaf = x509.load_pem_x509_certificate((directory / 'certs/tls.crt').read_bytes())
    der = leaf.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    return base64.b64encode(sha256(der).digest()).decode()


def prepare(lab):
    inventory = lab / 'inventory.yml'
    inventory.write_text((HERE / 'inventory.yml').read_text().replace('172.29.71.', '172.29.75.'))
    subprocess.run([sys.executable, HERE.parents[1] / 'roles/services/lan/render.py', inventory,
                    lab / 'config'], check=True, timeout=10)
    config = (lab / 'config/Caddyfile').read_text()
    pins = [certificate(lab, HOST)]
    # Synthetic Webpage parents only. Keep the rendered gateway route unchanged.
    for host in (PARENT, SIBLING):
        directory = lab / 'certs' / host
        directory.mkdir()
        pins.append(certificate(directory, host))
        config += f'''
https://{host} {{
    bind {CADDY}
    tls /certs/{host}/certs/tls.crt /certs/{host}/certs/tls.key
    header Content-Type text/html
    respond `<!doctype html><link rel="icon" href="data:,"><body style="margin:0">
<iframe style="border:0;width:100vw;height:100vh" sandbox="allow-scripts allow-same-origin allow-forms allow-popups"
src="{ORIGIN}/"></iframe>` 200
}}
'''
    (lab / 'Caddyfile').write_text(config)
    return pins


def serve(control, docker, invoke, pins):
    relay = invoke('ps', '-q', 'relay').strip()
    if not re.fullmatch('[a-f0-9]{12,64}', relay):
        raise RuntimeError('Expected one relay container')
    command = [*docker, 'exec', '-i', relay, 'timeout', '100', 'nc', CADDY, '443']
    phases = iter(('change', 'drop', 'restore', 'revoke'))
    children = set()
    with socket.socket() as listener, selectors.DefaultSelector() as events:
        listener.bind(('127.0.0.1', 0))
        listener.listen(16)
        listener.setblocking(False)
        events.register(listener, selectors.EVENT_READ)
        events.register(sys.stdin, selectors.EVENT_READ)
        grant = invoke('exec', '-T', 'display', '/gateway', 'issue', 'lab', '60').strip()
        if not re.fullmatch('[A-Za-z0-9_-]{22}', grant):
            raise RuntimeError('Invalid pairing response')
        print(json.dumps({'origin': ORIGIN, 'port': listener.getsockname()[1], 'pins': pins, 'code': grant}),
              file=control, flush=True)
        deadline = time.monotonic() + 90
        pending = b''
        try:
            while time.monotonic() < deadline:
                children = {child for child in children if child.poll() is None}
                for event, _ in events.select(0.25):
                    if event.fileobj is listener:
                        try:
                            connection, _ = listener.accept()
                        except BlockingIOError:
                            continue
                        with connection:
                            if len(children) < 32:
                                # Give the CLI both halves of the socket directly. Its exit closes
                                # the last host descriptor; stdin EOF half-closes the exec stream.
                                connection.setblocking(True)
                                children.add(subprocess.Popen(command, stdin=connection.fileno(),
                                                              stdout=connection.fileno(),
                                                              stderr=subprocess.DEVNULL))
                        continue
                    chunk = os.read(0, 32)
                    if not chunk:
                        return
                    pending += chunk
                    if b'\n' not in pending and len(pending) < 16:
                        continue
                    phase = next(phases, None)
                    if not phase or pending != f'{phase}\n'.encode():
                        raise RuntimeError('Unexpected browser lab command')
                    pending = b''
                    if phase == 'revoke':
                        invoke('exec', '-T', 'display', '/gateway', 'revoke', 'lab')
                        invoke('exec', '-T', 'fixture', 'test', '-s', '/run/private/token')
                    else:
                        invoke('exec', '-T', 'fixture', 'touch', f'/config/{phase}')
                    print('ok', file=control, flush=True)
            raise TimeoutError('Browser lab expired')
        finally:
            for child in children:
                child.kill()
            for child in children:
                child.wait(timeout=3)


def run(control, lab, docker, base, edge, image, pins, sidebar):
    display = yaml.safe_load((APP / 'gateway/compose.yaml').read_text())['services']['display']
    mounts = {'lan': '/run/lan', 'ha': '/run/display-ha', 'clock': '/run/systemd/timesync',
              'token': '/run/private', 'package': '/package', 'state': '/state'}
    display['volumes'] = [f'{k}:{v}' + ('' if k in ('lan', 'state') else ':ro') for k, v in mounts.items()]
    display['healthcheck'].update(interval='1s', retries=8)
    front = edge['networks']['front']
    front['ipam']['config'] = [{'subnet': str(SUBNET)}]
    proxy = edge['services']['edge']
    proxy['networks'] = {'front': {'ipv4_address': CADDY}}
    proxy['volumes'] = ['lan:/run/lan:ro' if v.startswith('socket:') else v for v in proxy['volumes']]
    guest = edge['x-sandbox'] | {'image': base, 'logging': {'driver': 'none'}}
    isolated = guest | {'network_mode': 'none'}
    services = {
        'fixture': isolated | {
            'image': HA, 'entrypoint': ['python', '-IB', '/lab.py'], 'environment': {'HOME': '/config'},
            'tmpfs': [f'{path}:rw,nosuid,nodev,uid=10001,gid=10001,mode=0700' for path in ('/config', '/tmp')],
            'volumes': [f'{HERE}/viewer_ha.py:/lab.py:ro', 'ha:/run/display-ha', 'token:/run/private'],
        },
        'setup': isolated | {
            'user': '0', 'cap_add': ['CHOWN'], 'entrypoint': ['python', '-IB', '-c', OWNERS],
            'volumes': [f'{k}:{v}' for k, v in (mounts | {'clock': '/clock', 'token': '/token'}).items()],
        },
        'stage': isolated | {'entrypoint': ['python', '-IB', '-c', WRITE], 'volumes': ['package:/package']},
        'relay': guest | {'entrypoint': ['sleep', '120'], 'networks': {'front': {'ipv4_address': str(SUBNET[33])}}},
    }
    compose = {'services': services, 'volumes': {k: {} for k in mounts}, 'networks': {'front': front}}
    config = lab / 'compose.json'
    config.write_text(json.dumps(compose))
    env = {**os.environ, 'LAB': str(lab), 'TIMESYNC_UID': '0', 'DISPLAY_IMAGE_SHA256': image.removeprefix('sha256:'),
           'DISPLAY_ORIGIN': ORIGIN, 'DISPLAY_HA_ORIGIN': f'https://{PARENT}' if sidebar else ''}

    def invoke(*args, data='', timeout=30):
        return subprocess.run([*docker, 'compose', '--env-file', os.devnull, '-p', lab.name, '-f', config, *args],
                              env=env, timeout=timeout, check=True, text=True, input=data, stdout=subprocess.PIPE).stdout

    try:
        invoke('run', '--rm', '-T', 'setup')
        invoke('up', '--pull', 'never', '--no-build', '-d', 'fixture')
        identity = invoke('exec', '-T', 'fixture', 'python', '-IB', '-c', READY, timeout=35)
        if not re.fullmatch('[a-zA-Z0-9_-]{1,64}', identity):
            raise RuntimeError('Invalid HA registry identity')
        files = package(lab, identity)
        invoke('run', '--rm', '-T', 'stage', data=json.dumps(files))
        env['DISPLAY_REVISION'] = json.loads(files['manifest.json'])['revision']
        services.update(edge=proxy, display=display)
        config.write_text(json.dumps(compose))
        invoke('up', '--pull', 'never', '--no-build', '--wait', '--wait-timeout', '12', 'display', 'edge', 'relay')
        serve(control, docker, invoke, pins)
    finally:
        invoke('down', '--volumes', '--timeout', '1')


def stop(*_):
    raise SystemExit('Browser lab interrupted')


if __name__ == '__main__':
    if len(sys.argv) < 2 or sys.argv[2:] not in ([], ['--sidebar']) or not Path(sys.argv[1]).is_absolute():
        raise SystemExit('Expected an absolute gateway binary path')
    mode = os.fstat(3).st_mode
    if not (stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)) or os.isatty(0):
        raise SystemExit('Run only through rust_browser.mjs')
    signal.signal(signal.SIGTERM, stop)
    docker, base = local_fixture()
    # challenge.authorize also uses the Docker CLI, without an explicit --host.
    os.environ.pop('DOCKER_CONTEXT', None)
    os.environ['DOCKER_HOST'] = docker[-1]
    edge = yaml.safe_load((HERE / 'edge.yml').read_text())
    existing = preflight(docker, edge['services']['edge'])
    with os.fdopen(3, 'w') as control, TemporaryDirectory(prefix='lan-browser-') as work:
        os.umask(0o022)
        lab = Path(work).resolve()
        pins = prepare(lab)
        image = build(f'0.{secrets.randbelow(1000000)}.{secrets.randbelow(1000000)}', Path(sys.argv[1]))
        try:
            run(control, lab, docker, base, edge, image, pins, bool(sys.argv[2:]))
        finally:
            if image not in existing:
                subprocess.run([*docker, 'image', 'rm', '--no-prune', image], check=True, timeout=15,
                               stdout=subprocess.DEVNULL)
