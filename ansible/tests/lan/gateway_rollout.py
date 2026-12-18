"""Networkless deployment rehearsal. No GHCR, site inventory, systemd or household state."""

import argparse
import json
import os
import secrets
import signal
import subprocess
import sys
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from viewer import APP, HERE, INIT, build, guest_mounts, local_fixture, package

sys.path.insert(0, str(HERE.parents[1]))
from roles.apps.display_gateway.files import activate


class LocalImages(activate.Docker):
    """Use only the freshly built, untagged images and disposable volumes."""

    def __init__(self, command, project, images):
        super().__init__(command, project, {'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']})
        self.images = images
        self.volumes: list[str] = []

    def image_id(self, image):
        return self.images[image]

    def check_paths(self, release):
        for volume in self.volumes:
            self.run('volume', 'inspect', volume)


def interrupt_before_readiness():
    """Only kill the disposable activation worker, never the caller or Docker."""
    class Interrupted(LocalImages):
        def run(self, *args, extra=None):
            if args[0] == 'exec' and args[2:4] == ('/gateway', 'ready'):
                os.kill(os.getpid(), signal.SIGKILL)
            return super().run(*args, extra=extra)

    parts, project, images, volumes, request, work = json.load(sys.stdin)
    engine = Interrupted(parts, project, images)
    engine.volumes = volumes
    activate.transact(request, Path(work) / 'compose.yaml', root=Path(work), docker=engine)


def main(binary):
    parts, fixture = local_fixture()
    script, wheel = guest_mounts()
    project = 'gateway-lab-' + secrets.token_hex(5)
    docker = LocalImages(parts, project, {})
    with TemporaryDirectory(prefix=project) as temp, ExitStack() as cleanup:
        root = Path(temp).resolve()
        nonce = secrets.randbelow(999999)
        for number in (1, 2):
            image = build(f'0.{nonce}.{number}', binary)
            cleanup.callback(docker.run, 'image', 'rm', '--no-prune', image)
            docker.images['ghcr.io/fixture/apartment-gateway@' + image] = image
        first, second = docker.images
        assert first != second
        files = package(root, 'lamp')
        revision = json.loads(files['manifest.json'])['revision']
        mounts = {'lan': '/run/lan', 'ha': '/run/display-ha', 'clock': '/run/systemd/timesync',
                  'token': '/run/private', 'package': '/package', 'state': '/state'}
        volumes = {}
        init = [*parts, 'run', '--rm', '--network=none', '--read-only', '--pull=never', '--user=0',
                '--cap-drop=ALL', '--cap-add=CHOWN', '--security-opt=no-new-privileges', '-i']
        for key, path in (mounts | {'clock': '/clock', 'token': '/token'}).items():
            name = docker.run('volume', 'create').decode().strip()
            cleanup.callback(docker.run, 'volume', 'rm', name)
            volumes[key] = {'external': True, 'name': name}
            init.extend(['-v', f'{name}:{path}'])
        docker.volumes = [item['name'] for item in volumes.values()]
        subprocess.run([*init, fixture, 'python', '-IB', '-c', INIT], input=json.dumps(files), text=True, check=True)
        peer_args = ['--network=none', '--read-only', '--cap-drop=ALL', '--pull=never', '--log-driver=none',
                     '--security-opt=no-new-privileges', '--user=10001:10001',
                     '-v', f'{volumes["ha"]["name"]}:/run/display-ha']
        peer = docker.run('run', '--detach', *peer_args, '-v', script, '-v', wheel,
                          fixture, 'python', '-IB', '/fixture.py', 'serve').decode().strip()
        cleanup.callback(docker.run, 'container', 'rm', '--force', peer)
        config = yaml.safe_load((APP / 'gateway/compose.yaml').read_text())
        service = config['services']['display']
        config['volumes'] = volumes
        service['volumes'] = [f'{key}:{target}' + ('' if key in ('lan', 'state') else ':ro')
                              for key, target in mounts.items()]
        service['healthcheck']['interval'] = '1s'
        path = root / 'compose.yaml'
        path.write_text(json.dumps(config))
        cleanup.callback(docker.compose, path, {'origin': 'https://demo.example.test', 'revision': revision,
                                              'timesync_uid': 0}, image, 'down', '--timeout', '2')
        base = {'revision': revision, 'timesync_uid': 0, 'origin': 'https://demo.example.test',
                'compose_sha256': sha256(path.read_bytes()).hexdigest()}
        a = base | {'image': first}
        b = base | {'image': second, 'ha_origin': 'https://ha.example.test'}
        docker.env['DISPLAY_HA_ORIGIN'] = 'https://ambient.example.test'

        def change(action, selected, current):
            request = selected | {'action': action, 'expected_current': current}
            return activate.transact(request, None if action == 'rollback' else path, root=root, docker=docker)

        def running(state, expected):
            retained = root / 'releases' / state['current'] / 'compose.yaml'
            item = docker.container({str(retained)})
            assert item and item.image == docker.images[expected] and item.healthy
            info, = json.loads(docker.run('container', 'inspect', item.cid))
            assert info['HostConfig']['RestartPolicy']['Name'] == 'unless-stopped'
            parent = b['ha_origin'] if expected == second else ''
            assert f'DISPLAY_HA_ORIGIN={parent}' in info['Config']['Env']
            return item.cid

        def restart_policy(cid):
            info, = json.loads(docker.run('container', 'inspect', cid))
            return info['HostConfig']['RestartPolicy']['Name']

        initial = change('deploy', a, 'none')
        before = running(initial, first)
        assert not change('deploy', a, initial['current'])['changed'] and running(initial, first) == before
        # A real bad candidate exits before it can answer the private health probe.
        config['services']['display']['command'] = ['--invalid-configuration']
        path.write_text(json.dumps(config))
        broken = b | {'compose_sha256': sha256(path.read_bytes()).hexdigest()}
        try:
            change('deploy', broken, initial['current'])
        except activate.ActivationError as error:
            assert 'restored' in str(error)
        else:
            raise AssertionError('Unhealthy candidate was promoted')
        running(initial, first)
        # Promote a different build, roll back without registry auth, recover a stopped service.
        path.write_bytes((root / 'releases' / str(initial['current']) / 'compose.yaml').read_bytes())
        request = b | {'action': 'deploy', 'expected_current': initial['current']}
        child = subprocess.run(
            [sys.executable, '-B', '-c', 'import gateway_rollout as lab; lab.interrupt_before_readiness()'],
            input=json.dumps([parts, project, docker.images, docker.volumes, request, str(root)]),
            cwd=HERE, text=True, check=False, timeout=60,
        )
        assert child.returncode == -signal.SIGKILL
        plan = change('plan', b, initial['current'])
        assert plan['current'] == initial['current'] and plan['pending'] == plan['candidate']
        abandoned = docker.container({str(root / 'releases' / plan['pending'] / 'compose.yaml')})
        assert abandoned and abandoned.image == image and restart_policy(abandoned.cid) == 'no'
        # An interrupted first upgrade has no previous release to roll back to.
        recovery = activate.transact(a | {'action': 'plan-recover', 'expected_current': 'none'},
                                     root=root, docker=docker)
        assert recovery['previous'] == 'none' and recovery['pending'] == plan['pending']
        docker.run('container', 'stop', '--timeout', '1', peer)
        recovered = activate.transact(
            a | {'action': 'recover', 'expected_current': recovery['current'], 'expected_pending': recovery['pending']},
            root=root, docker=docker,
        )
        assert recovered == initial
        running(recovered, first)
        # SIGTERM leaves the stopped peer's socket in its disposable volume.
        docker.run('run', '--rm', *peer_args, fixture, 'rm', '-f', '/run/display-ha/ha.sock')
        withdrawal = activate.transact(a | {'action': 'plan-withdraw', 'expected_current': 'none'},
                                       root=root, docker=docker)
        assert withdrawal['container'] == running(recovered, first)
        stopped = activate.transact(
            a | {'action': 'withdraw', 'expected_current': withdrawal['current'],
                 'expected_container': withdrawal['container']}, root=root, docker=docker,
        )
        assert stopped == {'current': 'none', 'previous': 'none', 'changed': True}
        assert docker.container(set()) is None
        assert activate.retained(root / 'releases', initial['current']) == a
        docker.check_paths(a)
        docker.run('image', 'inspect', docker.images[first])
        docker.run('container', 'start', peer)
        initial = change('deploy', a, 'none')
        assert not change('plan', b, initial['current']).get('pending')
        upgraded = change('deploy', b, initial['current'])
        running(upgraded, second)
        docker.run('container', 'stop', '--timeout', '1', peer)
        restored = change('rollback', a, upgraded['current'])
        assert restored['current'] == initial['current'] and restored['previous'] == upgraded['current']
        docker.run('container', 'stop', '--timeout', '2', running(restored, first))
        assert change('deploy', a, restored['current'])['changed']
        running(restored, first)
    print('PASS: Compose promotion, failed health, SIGKILL, offline recovery and withdrawal, redeploy and rollback')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    main(parser.parse_args().binary.resolve(strict=True))
