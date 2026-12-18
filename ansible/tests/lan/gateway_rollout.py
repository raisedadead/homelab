"""Networkless deployment rehearsal. No GHCR, site inventory, systemd or household state."""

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
from viewer import APP, BUILD, HERE, INIT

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
            if args[0] == 'exec' and 'ready.py' in args:
                os.kill(os.getpid(), signal.SIGKILL)
            return super().run(*args, extra=extra)

    parts, project, images, volumes, request, work = json.load(sys.stdin)
    engine = Interrupted(parts, project, images)
    engine.volumes = volumes
    activate.transact(request, Path(work) / 'compose.yaml', root=Path(work), docker=engine)


def main(wheel):
    # Resolve and validate the same local Unix socket as the release builder.
    python = APP / '.venv/bin/python'
    parts = subprocess.check_output([python, '-B', '-c',
                                     'from scripts.display_image import local_docker; print(*local_docker(), sep="\\n")'],
                                    cwd=APP, text=True).splitlines()
    project = 'gateway-lab-' + secrets.token_hex(5)
    docker = LocalImages(parts, project, {})
    with TemporaryDirectory(prefix=project) as temp, ExitStack() as cleanup:
        root = Path(temp).resolve()
        nonce = secrets.randbelow(999999)
        for number in (1, 2):
            fixture = root / str(number)
            fixture.mkdir(mode=0o700)
            package = json.loads(subprocess.check_output([python, '-B', '-c', BUILD, fixture,
                                                         f'0.{nonce}.{number}', wheel], cwd=APP))
            image = package['image']
            cleanup.callback(docker.run, 'image', 'rm', '--no-prune', image)
            docker.images['ghcr.io/fixture/apartment-gateway@' + image] = image
        first, second = docker.images
        assert first != second
        files = package['files']
        revision = json.loads(files['manifest.json'])['revision']
        mounts = {'lan': '/run/lan', 'ha': '/run/display-ha', 'clock': '/run/systemd/timesync',
                  'token': '/run/private', 'package': '/package', 'state': '/state'}
        volumes = {}
        init = [*parts, 'run', '--rm', '--network=none', '--read-only', '--pull=never', '--user=0',
                '--cap-drop=ALL', '--cap-add=CHOWN', '--entrypoint=python', '-i']
        for key, path in (mounts | {'clock': '/clock', 'token': '/token'}).items():
            name = docker.run('volume', 'create').decode().strip()
            cleanup.callback(docker.run, 'volume', 'rm', name)
            volumes[key] = {'external': True, 'name': name}
            init.extend(['-v', f'{name}:{path}'])
        docker.volumes = [item['name'] for item in volumes.values()]
        subprocess.run([*init, image, '-IB', '-c', INIT], input=json.dumps(files), text=True, check=True)
        peer = docker.run('run', '--detach', '--network=none', '--read-only', '--cap-drop=ALL',
                          '--pull=never', '--security-opt=no-new-privileges',
                          '-v', f'{HERE}/viewer_guest.py:/opt/display/fixture.py:ro',
                          '-v', f'{volumes["ha"]["name"]}:/run/display-ha',
                          '--entrypoint=python', image, '-EsB', '-m', 'fixture', 'serve').decode().strip()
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
        b = base | {'image': second}

        def change(action, selected, current):
            request = selected | {'action': action, 'expected_current': current}
            return activate.transact(request, None if action == 'rollback' else path, root=root, docker=docker)

        def running(state, expected):
            retained = root / 'releases' / state['current'] / 'compose.yaml'
            item = docker.container({str(retained)})
            assert item and item.image == docker.images[expected] and item.healthy
            assert restart_policy(item.cid) == 'unless-stopped'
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
        docker.run('run', '--rm', '--pull=never', '--network=none', '--cap-drop=ALL',
                   '--read-only', '-v', f'{volumes["ha"]["name"]}:/run/display-ha',
                   '--entrypoint=python', image, '-IB', '-c',
                   "from pathlib import Path; Path('/run/display-ha/ha.sock').unlink(missing_ok=True)")
        docker.run('container', 'start', peer)
        assert not change('plan', b, initial['current']).get('pending')
        upgraded = change('deploy', b, initial['current'])
        running(upgraded, second)
        docker.run('container', 'stop', '--timeout', '1', peer)
        restored = change('rollback', a, upgraded['current'])
        assert restored['current'] == initial['current'] and restored['previous'] == upgraded['current']
        docker.run('container', 'stop', '--timeout', '2', running(restored, first))
        assert change('deploy', a, restored['current'])['changed']
        running(restored, first)
    print('PASS: Compose promotion, failed health, SIGKILL, offline first-upgrade recovery, rollback and stopped service')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(strict=True))
