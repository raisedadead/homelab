"""Provision bind sources and socket activation. Docker alone restarts promoted containers."""

import fcntl
import json
import os
import pwd
import re
import stat
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path('/var/lib/display')
RUN = Path('/run')
UNITS = Path('/etc/systemd/system')
TMPFILES = Path('/etc/tmpfiles.d/display-lan.conf')
SOCKET = 'display-ha.socket'
SERVICE = 'display-ha.service'
USER = 10001
FILES = {'bindings.json', 'manifest.json', 'plan.svg', 'report.json', 'roster.json'}


def require(ok):
    if not ok:
        raise ValueError('Unsafe or conflicting display host state')


def present(path):
    return os.path.lexists(path)


def check(path, kind, uid, mode):
    info = path.lstat()
    require(kind(info.st_mode) and info.st_uid == info.st_gid == uid and stat.S_IMODE(info.st_mode) == mode)
    if kind != stat.S_ISDIR:
        require(info.st_nlink == 1)
    return info


def read(path, uid, mode):
    info = check(path, stat.S_ISREG, uid, mode)
    require(0 < info.st_size <= 10 * 1024 * 1024)
    return path.read_bytes()


def digest(data):
    return sha256(data).hexdigest()


def systemctl(*args):
    result = subprocess.run(['/usr/bin/systemctl', *args], check=False, timeout=30, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, env={'PATH': '/usr/sbin:/usr/bin'})
    if not (args[0] == 'show' and result.returncode == 4 and 'LoadState=not-found' in result.stdout.splitlines()):
        result.check_returncode()
    return result.stdout.strip()


def properties(unit):
    fields = 'LoadState,ActiveState,UnitFileState,FragmentPath,DropInPaths,Before,RuntimeDirectory,NeedDaemonReload'
    return dict(line.split('=', 1) for line in systemctl('show', '--property=' + fields, unit).splitlines())


def prerequisites(uid):
    require(type(uid) is int and uid not in (0, USER) and pwd.getpwnam('systemd-timesync').pw_uid == uid)
    clock = properties('systemd-timesyncd.service')
    require(clock['ActiveState'] == 'active' and clock['UnitFileState'] == 'enabled'
            and 'sysinit.target' in clock['Before'].split() and 'systemd/timesync' in clock['RuntimeDirectory'].split())
    marker = RUN / 'systemd/timesync/synchronized'
    require(marker.resolve(strict=True) == marker)
    for path in (ROOT.parent, UNITS, TMPFILES.parent, RUN, RUN / 'systemd', marker.parent):
        info = path.lstat()
        require(path.resolve(strict=True) == path and stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o022
                and (info.st_uid == 0 or (path == marker.parent and info.st_uid == uid)))
        if path == marker.parent:
            search = stat.S_IXGRP if info.st_gid == USER else stat.S_IXOTH
            require(info.st_mode & search)
    info = marker.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == uid and not info.st_mode & 0o022)
    require(os.access('/usr/lib/systemd/systemd-socket-proxyd', os.X_OK))


def relay(actions, configuration):
    socket_unit = properties(SOCKET)
    for name, unit in ((SERVICE, properties(SERVICE)), (SOCKET, socket_unit)):
        path = UNITS / name
        require(not unit.get('DropInPaths'))
        if path in configuration:
            require(unit['LoadState'] == 'not-found' and unit['ActiveState'] == 'inactive')
        else:
            require(unit['LoadState'] == 'loaded' and unit['FragmentPath'] == str(path)
                    and unit['NeedDaemonReload'] == 'no')
        if name == SOCKET and unit.get('UnitFileState') != 'enabled':
            actions.append('enable socket')
    parent = RUN / 'display-ha'
    if present(parent):
        check(parent, stat.S_ISDIR, 0, 0o755)
    if socket_unit['ActiveState'] == 'active':
        check(parent / 'ha.sock', stat.S_ISSOCK, USER, 0o600)
    else:
        require(socket_unit['ActiveState'] == 'inactive' and not present(parent / 'ha.sock'))
        actions.append('start socket')


def plan(spec):
    revision = spec['revision']
    require(re.fullmatch('[0-9a-f]{64}', revision) and spec['operation'] in ('provision', 'rotate'))
    hashes = spec['hashes']
    require(hashes.keys() == FILES | {'token'})
    rotate = spec['operation'] == 'rotate'
    actions = []
    transfer = []
    directories = {}
    for path, uid in ((ROOT, 0), (ROOT / 'packages', 0), (ROOT / 'state', USER), (RUN / 'lan', USER)):
        if present(path):
            check(path, stat.S_ISDIR, uid, 0o700)
        else:
            directories[path] = uid
            actions.append('create ' + str(path))
    configuration = {}
    for path, data in ((UNITS / SERVICE, spec['service'].encode()), (UNITS / SOCKET, spec['socket'].encode()),
                       (TMPFILES, b'd /run/lan 0700 10001 10001 -\n')):
        if present(path):
            require(read(path, 0, 0o644) == data)
        else:
            configuration[path] = data
            actions.append('install ' + path.name)
    relay(actions, configuration)
    package = ROOT / 'packages' / revision
    if present(package):
        check(package, stat.S_ISDIR, USER, 0o700)
        require(set(os.listdir(package)) == FILES)
        for name in FILES:
            require(digest(read(package / name, USER, 0o400)) == hashes[name])
    else:
        actions.append('install package')
        transfer.extend(sorted(FILES))
    token = ROOT / 'token'
    prior = None
    if present(token):
        prior = digest(read(token, USER, 0o400))
        if rotate:
            require(not actions and hashes['token'] != prior)
            actions.append('rotate token; recreate gateway separately')
            transfer.append('token')
        else:
            require(hashes['token'] == prior)
    else:
        require(not rotate)
        actions.append('install token')
        transfer.append('token')
    state = ROOT / 'releases/state.json'
    if present(state.parent):
        check(state.parent, stat.S_ISDIR, 0, 0o700)
    pointer = json.loads(read(state, 0, 0o400)) if present(state) else None
    if pointer is not None:
        require('pending' not in pointer and ROOT / 'state' not in directories and prior is not None)
        if rotate:
            current = pointer['current']
            require(re.fullmatch('[a-f0-9]{64}', current))
            check(state.parent / current, stat.S_ISDIR, 0, 0o700)
            release = json.loads(read(state.parent / current / 'release.json', 0, 0o400))
            require(release['revision'] == revision and release['timesync_uid'] == spec['uid'])
    fingerprint = digest(json.dumps([spec, actions, prior, pointer], sort_keys=True).encode())
    return {'operation': spec['operation'], 'revision': revision, 'actions': actions, 'transfer': transfer,
            'approval': fingerprint}, directories, configuration


def create(path, content, uid, mode):
    with path.open('xb') as stream:
        stream.write(content)
        stream.flush()
        os.fchown(stream.fileno(), uid, uid)
        os.fchmod(stream.fileno(), mode)
        os.fsync(stream.fileno())


def install(spec, materials, directories, configuration):
    for path, uid in directories.items():
        path.mkdir(mode=0o700)
        os.chown(path, uid, uid)
    if 'manifest.json' in materials:
        packages = ROOT / 'packages'
        with TemporaryDirectory(dir=packages) as work:
            package = Path(work) / 'package'
            package.mkdir(mode=0o700)
            for name in FILES:
                create(package / name, materials[name], USER, 0o400)
            os.chown(package, USER, USER)
            package.rename(packages / spec['revision'])
    if 'token' in materials:
        with TemporaryDirectory(dir=ROOT) as work:
            token = Path(work) / 'token'
            create(token, materials['token'], USER, 0o400)
            if spec['operation'] == 'rotate':
                token.replace(ROOT / 'token')
            else:
                os.link(token, ROOT / 'token')
    for path, data in configuration.items():
        create(path, data, 0, 0o644)
    if configuration:
        systemctl('daemon-reload')


@contextmanager
def locked(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def run(spec):
    require(os.geteuid() == 0)
    prerequisites(spec['uid'])
    approval = spec.pop('approve', None)
    stage = spec.pop('stage', None)
    # Exclusive mkdir wins first setup; thereafter share the activation lock.
    with ExitStack() as locks:
        if present(ROOT):
            check(ROOT, stat.S_ISDIR, 0, 0o700)
            locks.enter_context(locked(ROOT))
        current, directories, configuration = plan(spec)
        if approval is None:
            return current
        require(approval == current['approval'])
        check(Path(stage), stat.S_ISDIR, 0, 0o700)
        materials = {}
        for name in current['transfer']:
            data = read(Path(stage) / name, 0, 0o600)
            require(digest(data) == spec['hashes'][name])
            materials[name] = data
        if ROOT in directories:
            ROOT.mkdir(mode=0o700)
            locks.enter_context(locked(ROOT))
            require(not os.listdir(ROOT))
            del directories[ROOT]
        install(spec, materials, directories, configuration)
        if 'enable socket' in current['actions']:
            systemctl('enable', SOCKET)
        if 'start socket' in current['actions']:
            systemctl('start', SOCKET)
        final = plan(dict(spec, operation='provision'))[0]
        require(not final['actions'])
        return {'changed': bool(current['actions'])}


if __name__ == '__main__':
    os.umask(0o077)
    print(json.dumps(run(json.load(sys.stdin))))
