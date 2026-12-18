"""Rehearse fictional live-shaped edits with two viewers and one networkless Rust gateway."""

import argparse
import io
import json
import os
import secrets
import subprocess
import tarfile
import tempfile
from contextlib import contextmanager
from functools import partial
from hashlib import sha256
from pathlib import Path

from scripts.display_author import open_layout, save_layout
from scripts.display_image import build_release, local_docker
from scripts.display_package import (
    CHECKOUT,
    build_package,
    default_preferences,
    load_live_package,
)
from tests.gateway_container import (
    ISOLATION,
    ORIGIN,
    gateway_volume,
    mount,
    running_gateway,
)
from tests.gateway_lab import FIXTURE_BASE

# The guest sees only the viewer socket. Pairing codes and independent session
# cookies travel over the attached pipes, never in Docker arguments or logs.
CLIENT = '''
import http.client, json, socket, sys
for line in sys.stdin:
    host, path, headers = json.loads(line)
    client = http.client.HTTPConnection(host)
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(3)
        peer.connect('/run/lan/display.sock')
        client.sock = peer
        client.request('GET', path, headers=headers)
        with client.getresponse() as response:
            cookie = response.getheader('Set-Cookie', '').split(';', 1)[0]
            print(json.dumps([response.status, cookie, response.read().decode()]), flush=True)
'''


@contextmanager
def viewer_socket(docker, volume):
    command = [*docker, 'run', '--rm', '-i', *ISOLATION, '--user=10001:10001', '--log-driver=none',
               mount(volume, 'lan', '/run/lan'), FIXTURE_BASE, 'python', '-IBc', CLIENT]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as guest:
        writer, reader = guest.stdin, guest.stdout
        assert writer and reader

        def request(path, headers):
            print(json.dumps([ORIGIN.removeprefix('https://'), path, headers]), file=writer, flush=True)
            return json.loads(reader.readline())

        yield request
        writer.close()
        assert guest.wait(timeout=5) == 0, 'Viewer stopped unexpectedly'


def pair(request, operator, viewer):
    code = operator('issue', viewer, '300')
    status, cookie, _ = request('/pair', {'Authorization': 'Pair ' + code, 'Sec-Fetch-Site': 'same-origin'})
    assert status == 200 and cookie.startswith('__Host-display='), 'Pairing failed'
    return cookie


def check(request, cookies, expected=None):
    for cookie in cookies:
        status, _, body = request('/roster.json', {'Cookie': cookie})
        if expected is None:
            assert status == 401, 'Obsolete viewer session still valid'
        else:
            assert status == 200 and json.loads(body) == expected, 'Viewer received the wrong layout or identities'


def restore(inputs: Path, destination: Path):
    # Only the editable inputs belong in this archive, never a package or viewer database.
    key = subprocess.check_output(['age-keygen'], stderr=subprocess.DEVNULL)
    recipient = subprocess.check_output(['age-keygen', '-y'], input=key).strip()
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode='w:gz') as tar:
        for name in ('source.json', 'plan.svg', 'preferences.json'):
            tar.add(inputs / name, arcname=name)
    encrypted = inputs.parent / 'inputs.tar.gz.age'
    subprocess.run(['age', '-r', recipient, '-o', encrypted], input=archive.getvalue(), check=True)
    decrypted = subprocess.check_output(['age', '-d', '-i', '-', encrypted], input=key)
    destination.mkdir(mode=0o700)
    with tarfile.open(fileobj=io.BytesIO(decrypted), mode='r:gz') as tar:
        tar.extractall(destination, filter='data')


def publish(inputs, output):
    source = json.loads((inputs / 'source.json').read_bytes())
    plan = (inputs / 'plan.svg').read_bytes()
    edits = json.loads((inputs / 'preferences.json').read_bytes())
    revision = build_package(source, plan, edits, output)['revision']
    roster, art = load_live_package(output, revision=revision)
    assert art == plan
    # The builder can drop retired preferences. Don't count that as an applied edit.
    for field in ('rooms', 'devices'):
        for requested, item in zip(edits[field], roster[field], strict=True):
            assert requested.items() <= item.items(), 'Edit did not follow the requested identity'
    assert roster['plan']['pins'] == edits['pins'], 'Pin edit did not survive packaging'
    return revision


def revisions(root):
    plan = (Path(__file__).with_name('fixtures') / 'display.svg').read_bytes()
    identities = ('fictional-arc', 'fictional-panel')
    first, second = keys = ['d' + sha256(value.encode()).hexdigest()[:12] for value in identities]
    rooms = [{'id': 'west', 'name': 'Gallery'}, {'id': 'east', 'name': 'Studio'}]
    lights = [{'id': first, 'room': 'west', 'name': 'Arc', 'audio': False},
              {'id': second, 'room': 'east', 'name': 'Panel', 'audio': False}]
    pins = [{'id': first, 'x': 0.24, 'y': 0.31}, {'id': second, 'x': 0.7, 'y': 0.2}]
    source = {'version': 1, 'mode': 'live', 'plan_sha256': sha256(plan).hexdigest(),
              'rooms': rooms, 'devices': lights, 'pins': pins,
              'bindings': [{'id': key, 'registry_id': value, 'verified': True}
                           for key, value in zip(keys, identities, strict=True)]}
    before = {'version': 1, 'rooms': rooms, 'devices': lights, 'plan': {'pins': pins}}
    initial = default_preferences(source)
    old = build_package(source, plan, initial, root / 'original')['revision']
    edits = initial | {'rooms': [{'id': 'east', 'name': 'Workshop'}, {'id': 'west'}],
                       'devices': [{'id': second, 'name': 'Drawing light'}, {'id': first}],
                       'pins': [{'id': second, 'x': 0.81, 'y': 0.36}, pins[0]]}
    after = {'version': 1, 'rooms': [{'id': 'east', 'name': 'Workshop'}, rooms[0]],
             'devices': [lights[1] | {'name': 'Drawing light'}, lights[0]], 'plan': {'pins': edits['pins']}}

    # A changed plan, preview export or unbound replacement must never seed a live revision.
    for candidate, preferences in (
        (source, edits | {'plan_sha256': '0' * 64}),
        (source, edits | {'mode': 'preview'}),
        (source | {'devices': [lights[0], lights[1] | {'id': 'preview-panel'}]}, edits),
        (source | {'devices': [lights[0], lights[1] | {'id': 'd000000000000'}]}, edits),
    ):
        try:
            build_package(candidate, plan, preferences, root / 'rejected')
        except ValueError:
            assert not (root / 'rejected').exists()
        else:
            raise AssertionError('Accepted stale or unrecognized input')

    inputs = root / 'inputs'
    inputs.mkdir(mode=0o700)
    for name, content in [('plan.svg', plan), ('source.json', json.dumps(source).encode()),
                          ('preferences.json', json.dumps(initial).encode())]:
        (inputs / name).write_bytes(content)
        (inputs / name).chmod(0o600)
    save_layout(inputs, open_layout(inputs)['revision'], edits)
    new = publish(inputs, root / 'edited')
    assert old != new
    restore(inputs, root / 'restored')
    assert publish(root / 'restored', root / 'rebuilt') == new, 'Recovered revision changed'
    bindings = (root / 'original/bindings.json').read_bytes()
    assert (root / 'edited/bindings.json').read_bytes() == bindings == (root / 'rebuilt/bindings.json').read_bytes()
    return old, before, new, after


def exercise(docker, image, root):
    old, before, new, after = revisions(root)
    (root / 'lan').mkdir(mode=0o700)
    directories = [root / name for name in ('lan', 'original', 'edited', 'rebuilt')]
    with gateway_volume(docker, image, root, directories) as volume, viewer_socket(docker, volume) as request:
        serve = partial(running_gateway, docker, volume, image, socket_mount=mount(volume, 'lan', '/run/lan', False))
        viewers = ('wall', 'desk')
        with serve(root / 'original', old) as operator:
            previous = [pair(request, operator, viewer) for viewer in viewers]
            check(request, previous, before)
        with serve(root / 'edited', new) as operator:
            check(request, previous)
            current = [pair(request, operator, viewer) for viewer in viewers]
            check(request, current, after)
        # A hard restart with the independently rebuilt revision retains both grants.
        with serve(root / 'rebuilt', new) as operator:
            check(request, current, after)
            operator('revoke', 'desk')
            check(request, [current[1]])
            check(request, [current[0]], after)
            retired = operator('status', 'desk')
            assert 'active=0 revocations=1 ' in retired
        with serve(root / 'original', old) as operator:
            check(request, previous + current)
            assert operator('status', 'desk') == retired, 'Rollback lost the revocation'
            check(request, [pair(request, operator, 'wall')], before)
    assert publish(root / 'inputs', root / 'retained') == new, 'Rollback lost the newer inputs'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error('Assertions required')
    os.umask(0o077)
    docker = local_docker()
    with tempfile.TemporaryDirectory() as work:
        root = Path(work).resolve()
        assert not root.is_relative_to(CHECKOUT)
        existing = set(subprocess.check_output([*docker, 'image', 'ls', '-aq', '--no-trunc'], text=True).splitlines())
        image = build_release(f'0.{secrets.randbelow(999999)}.1', args.binary)['image']
        try:
            exercise(docker, image, root)
        finally:
            if image not in existing:
                subprocess.run([*docker, 'image', 'rm', '--no-prune', image], check=True, stdout=subprocess.DEVNULL)
    print('PASS: two viewers, live-shaped edits, fresh pairing, encrypted rebuild, restart and rollback with revocation')


if __name__ == '__main__':
    main()
