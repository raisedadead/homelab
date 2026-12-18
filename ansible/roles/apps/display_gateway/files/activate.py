"""Root-only, registry-free gateway switch. The controller supplies an approved tuple on stdin."""

import fcntl
import json
import os
import re
import stat
import subprocess
import sys
from contextlib import contextmanager, nullcontext
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
from urllib.parse import urlsplit

ROOT = Path('/var/lib/display')
NONE = 'none'
HEX = r'[0-9a-f]{64}'
OWNER = r'[a-z0-9](?:[a-z0-9]|-(?=[a-z0-9])){0,38}'
LABEL = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
FIELDS = {'image', 'origin', 'revision', 'timesync_uid', 'compose_sha256'}
PLAN_ACTIONS = ('plan', 'plan-recover')


class ActivationError(Exception):
    """Only fixed, operator-safe messages may cross the CLI boundary."""


FAILURES = (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, RecursionError, KeyboardInterrupt)


def require(ok, message='Invalid gateway release'):
    if not ok:
        raise ActivationError(message)


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), 'Duplicate JSON key')
    return result


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value)


def fingerprint(release):
    require(isinstance(release, dict) and release.keys() == FIELDS)
    require(matches(rf'ghcr\.io/{OWNER}/apartment-gateway@sha256:{HEX}', release['image']))
    require(matches(HEX, release['revision']) and matches(HEX, release['compose_sha256']))
    uid = release['timesync_uid']
    require(type(uid) is int and 0 <= uid < 2**32 - 1 and uid != 10001)
    origin = release['origin']
    require(matches(rf'https://{LABEL}(?:\.{LABEL})*(?::[1-9][0-9]{{0,4}})?', origin))
    parsed = urlsplit(origin)
    require(len(parsed.hostname) <= 253 and parsed.port != 443)
    return sha256(encode(release)).hexdigest()


def directory(path, *, owners, mode=None):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid in owners and not info.st_mode & 0o022
            and (mode is None or stat.S_IMODE(info.st_mode) == mode), 'Unsafe gateway directory')
    return info


@contextmanager
def locked(root, plan):
    # Lock the already provisioned directory, not an inode replaced by a commit.
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise ActivationError('Provision /var/lib/display before planning or activating the gateway') from None
    try:
        require(root.resolve(strict=True) == root, 'Symlink in gateway path')
        directory(root, owners={os.geteuid()})
        fcntl.flock(fd, (fcntl.LOCK_SH if plan else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def read(path, *, staged=False):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= 1024 * 1024
                and (staged or (info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o400)),
                'Unsafe gateway release file')
        return stream.read(info.st_size)


def write(path, content):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400), 'wb') as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def retained(store, key):
    path = store / key
    directory(path, owners={os.geteuid()}, mode=0o700)
    require(set(os.listdir(path)) == {'release.json', 'compose.yaml'}, 'Unexpected release contents')
    release = json.loads(read(path / 'release.json'), object_pairs_hook=unique)
    require(fingerprint(release) == key and sha256(read(path / 'compose.yaml')).hexdigest() == release['compose_sha256'],
            'Retained release does not match its fingerprint')
    return release


def load(store):
    if os.path.lexists(store):
        directory(store, owners={os.geteuid()}, mode=0o700)
    state = store / 'state.json'
    if not os.path.lexists(state):
        return {'current': NONE, 'previous': NONE}, None, None
    data = json.loads(read(state), object_pairs_hook=unique)
    invalid = 'Invalid gateway activation state'
    require(isinstance(data, dict), invalid)
    pending = None
    if 'pending' in data:
        pending = data.pop('pending')
        require(isinstance(pending, dict) and pending.keys() == {'candidate', 'image_id'}
                and matches(HEX, pending['candidate']) and matches(f'sha256:{HEX}', pending['image_id']), invalid)
    require(data.keys() == {'current', 'previous'}, invalid)
    current, previous = data['current'], data['previous']
    if current == NONE:
        require(pending and previous == NONE, invalid)
    else:
        require(matches(HEX, current) and (previous == NONE or matches(HEX, previous)) and current != previous, invalid)
    if pending and pending['candidate'] not in (current, previous):
        retained(store, pending['candidate'])
    if previous != NONE:
        retained(store, previous)
    return data, retained(store, current) if current != NONE else None, pending


def _publish(store, pointer):
    state = store / 'state.json'
    if pointer is None:
        state.unlink()
    else:
        pointer.replace(state)
    sync_directory(store)


def save(store, key, release, compose):
    if not os.path.lexists(store):
        store.mkdir(mode=0o700)
        sync_directory(store.parent)
    if os.path.lexists(store / key):
        retained(store, key)
        return
    with TemporaryDirectory(dir=store) as stage:
        path = Path(stage)
        write(path / 'release.json', encode(release))
        write(path / 'compose.yaml', compose)
        sync_directory(path)
        path.rename(store / key)
    sync_directory(store)


class Container(NamedTuple):
    cid: str
    config: str
    image: str
    healthy: bool


class Docker:
    def __init__(self, command, project, env):
        self.command = command
        self.project = project
        self.env = env

    def run(self, *args, extra=None):
        return subprocess.run([*self.command, *args], env=self.env | (extra or {}), cwd='/', check=True,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=180).stdout

    def image_id(self, image):
        # The daemon may identify the image by config or manifest; authenticate
        # repository membership separately from the local ID used by Compose.
        data, = json.loads(self.run('image', 'inspect', image))
        require(data['Os'] == 'linux' and data['Architecture'] == 'arm64'
                and isinstance(data['RepoDigests'], list) and image in data['RepoDigests']
                and matches(f'sha256:{HEX}', data['Id']), 'Expected the exact cached Linux ARM64 release')
        return data['Id']

    def check_paths(self, release):
        # The gateway checks package contents and the clock at startup. Never
        # create bind sources, read credentials or copy the viewer database.
        directory(ROOT / 'packages', owners={0})
        for path in (ROOT / 'packages' / release['revision'], ROOT / 'state', Path('/run/lan')):
            directory(path, owners={10001}, mode=0o700)
        token = (ROOT / 'token').lstat()
        require(stat.S_ISREG(token.st_mode) and token.st_nlink == 1 and token.st_uid == 10001
                and stat.S_IMODE(token.st_mode) == 0o400, 'Unsafe gateway token mount')
        # Only root may replace the relay. The viewer needs search permission
        # in its applicable class; group membership overrides the other bits.
        relay = Path('/run/display-ha')
        parent = directory(relay, owners={0})
        search = stat.S_IXGRP if parent.st_gid == 10001 else stat.S_IXOTH
        require(parent.st_mode & search and not parent.st_mode & 0o7000, 'Unsafe HA relay directory')
        sock = (relay / 'ha.sock').lstat()
        require(stat.S_ISSOCK(sock.st_mode) and sock.st_nlink == 1 and sock.st_uid == sock.st_gid == 10001
                and stat.S_IMODE(sock.st_mode) == 0o600, 'Unsafe HA relay socket')
        directory(Path('/run/systemd'), owners={0})
        clock = Path('/run/systemd/timesync')
        directory(clock, owners={0, release['timesync_uid']})
        marker = (clock / 'synchronized').lstat()
        require(stat.S_ISREG(marker.st_mode) and marker.st_uid == release['timesync_uid']
                and not marker.st_mode & 0o022, 'Unexpected time authority')

    def compose(self, path, release, image_id, *args):
        env = {'DISPLAY_IMAGE_SHA256': image_id.removeprefix('sha256:'), 'DISPLAY_ORIGIN': release['origin'],
               'DISPLAY_REVISION': release['revision'], 'TIMESYNC_UID': str(release['timesync_uid'])}
        return self.run('compose', '--env-file', os.devnull, '-p', self.project, '-f', str(path), *args, extra=env)

    def prepare(self, path, release):
        self.check_paths(release)
        image_id = self.image_id(release['image'])
        config = json.loads(self.compose(path, release, image_id, 'config', '--format', 'json'))
        require(config['name'] == self.project and config['services'].keys() == {'display'}, 'Unexpected project')
        service = config['services']['display']
        require(service['image'] == image_id and service['network_mode'] == 'none' and service['pull_policy'] == 'never'
                and service.get('restart', 'no') == 'no' and 'restart_policy' not in service.get('deploy', {})
                and not any(key in service for key in ('build', 'container_name', 'ports')),
                'Expected the isolated gateway service')
        return image_id

    def container(self, allowed):
        # Include stopped containers, one-offs and name collisions outside the
        # project. Never run `down`, remove orphans or prune volumes/images.
        label = 'com.docker.compose.project'
        name = f'/{self.project}-display-1'
        ids = set()
        for query in (f'label={label}={self.project}', f'name=^{name}$'):
            ids.update(self.run('container', 'ls', '-aq', '--no-trunc', '--filter', query).decode().split())
        if not ids:
            return None
        require(len(ids) == 1 and matches(HEX, next(iter(ids))), 'Unexpected gateway project resources')
        cid = ids.pop()
        item, = json.loads(self.run('container', 'inspect', cid))
        labels = item['Config']['Labels'] or {}
        path = labels.get(label + '.config_files')
        if not (isinstance(path, str) and path in allowed and item['Id'] == cid and item['Name'] == name
                and labels.get(label) == self.project and labels.get('com.docker.compose.service') == 'display'
                and item['HostConfig']['NetworkMode'] == 'none'):
            raise ActivationError('Unrelated container in gateway project')
        state = item['State']
        healthy = state['Running'] and not state['Paused'] and state.get('Health', {}).get('Status') == 'healthy'
        return Container(cid, path, item['Image'], healthy)

    def _enable_restart(self, cid):
        self.run('container', 'update', '--restart=unless-stopped', cid)

    def start(self, path, release, image_id, *, verify_feed=False):
        self.compose(path, release, image_id, 'up', '--pull', 'never', '--no-build', '--no-deps',
                     '--force-recreate', '--wait', '--wait-timeout', '120', 'display')
        item = self.container({str(path)})
        if not item or item.image != image_id or not item.healthy:
            raise ActivationError('Gateway failed image or health verification')
        if verify_feed:
            # Health's 401 proves isolation, not functional HA access. Only a
            # new promotion needs the live feed; restoration must work offline.
            self.run('exec', item.cid, 'python', '-EsB', 'ready.py', release['origin'])
            require(self.container({str(path)}) == item, 'Gateway changed during readiness verification')
        self._enable_restart(item.cid)

    def restore(self, path, image_id, prior, current, old_id):
        allowed = {str(path)}
        if current:
            allowed.add(str(prior))
        item = self.container(allowed)
        if item and item.config == str(path):
            require(item.image == image_id, 'Unexpected gateway image')
            if path != prior:
                # Stop the exact trial even if the old package is unavailable.
                self.run('container', 'rm', '--force', item.cid)
                require(not self.container(allowed), 'Failed to stop unverified gateway')
                item = None
        if current:
            if old_id is None:
                old_id = self.prepare(prior, current)
            if item:
                require(item.image == old_id, 'Unexpected gateway image')
            if item and item.healthy:
                self._enable_restart(item.cid)
            else:
                self.start(prior, current, old_id)
        return old_id


def _recover(store, state, current, pending, docker, old_id=None):
    path = store / pending['candidate'] / 'compose.yaml'
    prior = store / state['current'] / 'compose.yaml'
    try:
        old_id = docker.restore(path, pending['image_id'], prior, current, old_id)
        if current:
            with TemporaryDirectory(dir=store) as stage:
                pointer = Path(stage) / 'state.json'
                write(pointer, encode(state))
                _publish(store, pointer)
        else:
            _publish(store, None)
        return old_id
    except (ActivationError, *FAILURES):
        raise ActivationError('Gateway recovery failed; inspect the service before retrying') from None


def transact(request, compose_path=None, *, root, docker):
    require(isinstance(request, dict))
    fields = FIELDS | {'action', 'expected_current'}
    if request.get('action') == 'recover':
        fields.add('expected_pending')
    require(request.keys() == fields)
    action, expected = request['action'], request['expected_current']
    plan = action in PLAN_ACTIONS
    require(plan or action in ('deploy', 'rollback', 'recover'))
    require(expected == NONE or matches(HEX, expected))
    require(action == 'plan' or (action == 'deploy') == (compose_path is not None), 'Unexpected Compose argument')
    release = {key: request[key] for key in FIELDS}
    candidate = fingerprint(release)
    store = root / 'releases'
    with locked(root, plan):
        state, current, pending = load(store)
        if not plan:
            require(expected == state['current'], 'Current release changed; plan again')
        compose = None
        if action in ('plan-recover', 'recover'):
            if not pending:
                raise ActivationError('No pending gateway activation to recover')
            # With no committed release the only authorized target is the trial to stop.
            target = state['current'] if current else pending['candidate']
            require(candidate == target, 'Only the exact gateway recovery target can be selected')
            if action == 'recover':
                require(request['expected_pending'] == pending['candidate'], 'Pending release changed; plan again')
                _recover(store, state, current, pending, docker)
                return dict(state, changed=True)
        elif compose_path is not None:
            compose = read(compose_path, staged=True)
            require(sha256(compose).hexdigest() == release['compose_sha256'], 'Compose digest mismatch')
        else:
            require(candidate == state['previous'], 'Only the exact retained previous release can be restored')
        if plan:
            if pending:
                state['pending'] = pending['candidate']
            return dict(state, changed=False, candidate=candidate)

        same = candidate == state['current']
        old_id = None
        if pending:
            old_id = _recover(store, state, current, pending, docker)
            if same:
                return dict(state, changed=True)
        if compose is not None:
            save(store, candidate, release, compose)
        path = store / candidate / 'compose.yaml'
        prior = store / state['current'] / 'compose.yaml'
        image_id = docker.prepare(path, release)
        if current and old_id is None:
            old_id = image_id if same else docker.prepare(prior, current)
        item = docker.container({str(prior)} if current else set())
        if item:
            require(item.image == old_id, 'Unexpected gateway image')
            if same and item.healthy:
                return dict(state, changed=False)

        # Journal the exact local image alongside the still-trusted pair before
        # Compose can change anything. Promotion clears the journal in one rename.
        pending = {'candidate': candidate, 'image_id': image_id}
        next_state = state if same else {'current': candidate, 'previous': state['current']}
        with TemporaryDirectory(dir=store) as stage:
            marker = Path(stage) / 'pending.json'
            commit = Path(stage) / 'state.json'
            write(marker, encode(dict(state, pending=pending)))
            write(commit, encode(next_state))
            _publish(store, marker)
            try:
                docker.start(path, release, image_id, verify_feed=not same and action == 'deploy')
                _publish(store, commit)
            except (ActivationError, *FAILURES):
                if not commit.exists():  # The rename succeeded; never undo a committed switch.
                    raise
                _recover(store, state, current, pending, docker, old_id)
                raise ActivationError('Activation failed; prior gateway restored or initial gateway stopped') from None
        return dict(next_state, changed=True)


def main():
    os.umask(0o077)
    try:
        require(os.geteuid() == 0 and len(sys.argv) in (1, 2), 'Expected root and at most one Compose path')
        request = json.load(sys.stdin, object_pairs_hook=unique)
        for parent in (Path('/var'), Path('/var/lib'), Path('/run')):
            directory(parent, owners={0})
        # No ambient Docker context, registry credentials, proxies or Compose overrides.
        require(isinstance(request, dict))
        plan = request.get('action') in PLAN_ACTIONS
        with nullcontext() if plan else TemporaryDirectory(dir='/run') as home:
            docker = None
            if home is not None:
                env = {'PATH': '/usr/bin:/bin', 'HOME': home, 'DOCKER_CONFIG': home + '/.docker'}
                docker = Docker(['/usr/bin/docker', '--host', 'unix:///var/run/docker.sock'], 'apartment-gateway', env)
            result = transact(request, Path(sys.argv[1]) if len(sys.argv) == 2 else None, root=ROOT, docker=docker)
    except ActivationError as error:
        result = {'error': str(error)}
    except FAILURES:
        result = {'error': 'Check gateway provisioning, release files, Docker and service health before retrying'}
    print(json.dumps(result))
    return int('error' in result)


if __name__ == '__main__':
    sys.exit(main())
