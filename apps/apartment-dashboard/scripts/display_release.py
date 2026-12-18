"""Build a code-only display release or switch it locally on an approved host.

Use a separately verified copy of this tool, not the mutable current link.
Deploy and rollback are plans unless --approve matches the full plan digest.
The service account owns ROOT (0700, outside the checkout), target.json (0600:
hostname, origin, parent or null, bind, upstream), and private/ (0700: package/,
cert.pem, key.pem, token and the persistent viewers database). Provision the
home-display.service user unit separately: ConditionPathExists=ROOT/current,
Type=exec, WorkingDirectory=ROOT/current and
ExecStart=/absolute/venv/bin/python -EsB -m scripts.display_release serve.
"""

import argparse
import asyncio
import fcntl
import http.client
import json
import os
import re
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import time
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlsplit

from scripts.display_assets import FILES, ROOT
from scripts.display_gateway import (
    ACCESS_ERRORS,
    authority,
    private_address,
    run,
    synchronized,
    tls_context,
)
from scripts.display_package import load_live_package
from scripts.display_source import validate_source
from scripts.ha_feed import Roster

WEB = sorted({*FILES.values(), 'display/pair.html', 'display/pair.js'})
GATEWAY = [f'scripts/{name}.py' for name in (
    'display_access', 'display_assets', 'display_gateway', 'display_package',
    'display_release', 'display_source', 'ha_feed',
)]
RUNTIME = {'python': '3.13', 'websockets': '15.0.1'}
DIGEST = re.compile('[a-f0-9]{64}')
UNIT = 'home-display.service'
NONE = 'none'


class ReleaseError(Exception):
    """Operator-safe failure, without any private paths or values."""


def require(valid, message='Invalid release or target'):
    if not valid:
        raise ReleaseError(message)


def encode(value):
    return (json.dumps(value, separators=(',', ':'), sort_keys=True) + '\n').encode()


def digest(data):
    return sha256(data).hexdigest()


def directory(path: Path):
    info = path.lstat()
    require(path == path.resolve(strict=True) and stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700,
            'Use an absolute, owner-only 0700 directory without symlinks')


def read(path: Path, *, source=False):
    info = path.lstat()
    require(path == path.resolve(strict=True) and stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1 and 0 < info.st_size <= 2 << 20
            and (source or (info.st_uid == os.getuid() and not info.st_mode & 0o077)),
            'Unsafe or missing file')
    return path.read_bytes()


def manifest(version, files):
    require(isinstance(version, str) and re.fullmatch(r'[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}', version),
            'Use a numeric major.minor.patch version')
    return {'format': 1, 'version': version, 'runtime': RUNTIME,
            'web': {k: v for k, v in files.items() if not k.startswith('scripts/')},
            'gateway': {k: files[k] for k in GATEWAY}}


def verify(path: Path, expected=None):
    directory(path)
    raw = read(path / 'release.json')
    revision = digest(raw)
    require(expected is None or revision == expected, 'Release digest mismatch')
    data = json.loads(raw)
    require(isinstance(data, dict) and isinstance(data.get('web'), dict))
    # Past builds can have different static routes. Never import a candidate to inspect it.
    web = data['web'].keys()
    require({'display/index.html', 'display/pair.html', 'display/pair.js'} <= web and
            all(re.fullmatch(r'(display|shared)/[a-z0-9-]+\.(html|css|js)', name) for name in web))
    require(set(os.listdir(path)) == {'scripts', 'shared', 'display', 'release.json'})
    names = set(GATEWAY) | web
    for folder in ('scripts', 'shared', 'display'):
        directory(path / folder)
        require({f'{folder}/{name}' for name in os.listdir(path / folder)} ==
                {name for name in names if name.startswith(folder + '/')}, 'Unexpected release files')
    files = {name: digest(read(path / name)) for name in names}
    require(encode(manifest(data.get('version'), files)) == raw, 'Damaged release')
    return {'release': revision, 'version': data['version'],
            **{group: digest(encode(data[group])) for group in ('web', 'gateway')}}


def write_new(path, content):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
        stream.write(content)


def publish(source: Path, destination: Path, *, version=None, expected=None):
    """Only copy approved code. Never walk a checkout, copy a symlink or replace a release."""
    directory(destination.parent)
    if os.path.lexists(destination):
        require(expected is not None, 'Choose a new build directory')
        return verify(destination, expected)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp)
        for folder in ('scripts', 'display', 'shared'):
            (stage / folder).mkdir(mode=0o700)
        building = version is not None
        web = WEB if building else json.loads(read(source / 'release.json'))['web']
        files = {}
        for name in [*GATEWAY, *web]:
            require(re.fullmatch(r'(scripts|display|shared)/[a-z0-9_-]+\.[a-z]+', name))
            content = read(source / name, source=building)
            if building:
                files[name] = digest(content)
            write_new(stage / name, content)
        raw = encode(manifest(version, files)) if building else read(source / 'release.json')
        write_new(stage / 'release.json', raw)
        result = verify(stage, expected)
        stage.rename(destination)
        return result


def target(root: Path):
    directory(root)
    checkout = ROOT.parent.parent if ROOT.parent.name == 'apps' else ROOT
    require(os.getuid() == os.geteuid() != 0 and not root.is_relative_to(checkout),
            'Use an unprivileged service account outside the checkout')
    config = json.loads(read(root / 'target.json'))
    require(isinstance(config, dict) and config.keys() == {'hostname', 'origin', 'bind', 'parent', 'upstream'}
            and config['hostname'] == socket.gethostname(), 'Wrong target')
    require(all(isinstance(config[k], str) for k in ('origin', 'bind', 'upstream')))
    parent = config['parent']
    authority(config['origin'])
    if parent is not None:
        require(isinstance(parent, str) and authority(parent) and
                urlsplit(parent).hostname != urlsplit(config['origin']).hostname)
    private_address(config['bind'])
    require(sys.version_info[:2] == (3, 13) and version('websockets') == RUNTIME['websockets'],
            'Check the pinned gateway runtime')
    private = root / 'private'
    directory(private)
    return argparse.Namespace(**config, package=private / 'package', database=private / 'viewers',
                              cert=private / 'cert.pem', key=private / 'key.pem', token_file=private / 'token')


def preflight(args):
    # Gateway() binds the viewer database, so do not instantiate it for a plan.
    roster, _ = load_live_package(args.package)
    validate_source(args.upstream, args.token_file, Roster({}, roster['devices']))
    certificate = digest(read(args.cert, source=True))
    tls_context(args.cert, args.key)
    if os.path.lexists(args.database):
        info = args.database.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o600, 'Unsafe viewer database')
    return digest(encode([args.hostname, args.origin, args.bind, args.parent, args.upstream,
                          digest(read(args.package / 'manifest.json')), certificate]))


def active(root):
    link = root / 'current'
    if not os.path.lexists(link):
        return NONE
    require(link.is_symlink(), 'Refusing to replace unmanaged files')
    value = os.readlink(link)
    require(re.fullmatch('releases/[a-f0-9]{64}', value), 'Unsafe current link')
    revision = value.split('/')[1]
    verify(root / value, revision)
    return revision


def select(root, revision):
    if revision == NONE:
        (root / 'current').unlink()
    else:
        with tempfile.TemporaryDirectory(dir=root) as temp:
            link = Path(temp) / 'current'
            link.symlink_to(f'releases/{revision}')
            link.replace(root / 'current')


class UserService:
    """Only control the dedicated, separately provisioned systemd user unit."""

    @staticmethod
    def command(*args):
        return subprocess.check_output(['systemctl', '--user', *args, UNIT], timeout=15,
                                       stderr=subprocess.DEVNULL).decode().strip()

    def check(self, root, *, starting):
        require(sys.platform == 'linux', 'Expected the Linux service host')
        require(self.command('show', '--value', '-p', 'WorkingDirectory') == str(root / 'current'),
                'Wrong service working directory')
        if starting:
            require(synchronized(), 'Check Pi clock synchronization')

    def restart(self):
        self.command('restart')

    def stop(self):
        self.command('stop')
        require(self.command('show', '--value', '-p', 'MainPID') == '0', 'Service still running')

    def running(self, release):
        pid = int(self.command('show', '--value', '-p', 'MainPID'))
        return pid > 0 and Path(f'/proc/{pid}/cwd').resolve() == release


def probe(args, release):
    """Verify local TLS, the exact pairing page, and denial of unpaired roster requests."""
    origin = urlsplit(args.origin)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_verify_locations(cafile=args.cert)
    tls.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    for path, status in [('/', 200), ('/roster.json', 401)]:
        with (
            socket.create_connection((args.bind, origin.port or 443), timeout=1) as conn,
            tls.wrap_socket(conn, server_hostname=origin.hostname) as sock,
        ):
            sock.sendall(f'GET {path} HTTP/1.1\r\nHost: {origin.netloc}\r\nConnection: close\r\n\r\n'.encode())
            with http.client.HTTPResponse(sock) as response:
                response.begin()
                require(response.status == status and response.getheader('Cache-Control') == 'no-store',
                        'Gateway access check failed')
                if path == '/':
                    expected = (release / 'display/pair.html').read_text().encode()
                    require(response.read(len(expected) + 1) == expected, 'Unexpected pairing page')


def start(service, args, release):
    service.restart()
    deadline = time.monotonic() + 10
    while service.running(release):
        try:
            probe(args, release)
        except ConnectionRefusedError:
            if time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        else:
            require(service.running(release), 'Gateway exited during startup')
            return
    raise ReleaseError('Gateway did not start')


FAILURES = (ReleaseError, *ACCESS_ERRORS, subprocess.SubprocessError, http.client.HTTPException)


def change(root: Path, service, *, deploy=None, rollback=None, approve=None):
    args = target(root)
    with (root / 'target.json').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for store in (root / 'releases', root / 'backups'):
            if os.path.lexists(store):
                directory(store)
        old = active(root)
        if deploy is not None:
            source = deploy
            candidate = verify(source)
            require(set(json.loads(read(source / 'release.json'))['web']) == set(WEB),
                    'Use the reviewed controller for this web release')
        else:
            if not isinstance(rollback, str) or (rollback != NONE and not DIGEST.fullmatch(rollback)):
                raise ReleaseError('Use a reviewed backup digest or none')
            source = root / 'backups' / rollback
            candidate = verify(source, rollback) if rollback != NONE else {'release': NONE}
        new = candidate['release']
        require(old != new, 'Release is already selected')
        service.check(root, starting=new != NONE)
        config = preflight(args) if new != NONE else None
        plan = {'action': 'deploy' if deploy is not None else 'rollback', 'from': old, **candidate}
        approval = digest(encode([str(root), args.hostname, config, plan]))
        if approve is None:
            return {**plan, 'dry_run': True, 'approve': approval}
        require(approve == approval, 'Plan changed; review a fresh dry run')
        if old != NONE:
            (root / 'backups').mkdir(mode=0o700, exist_ok=True)
            publish(root / 'releases' / old, root / 'backups' / old, expected=old)
        if new != NONE:
            (root / 'releases').mkdir(mode=0o700, exist_ok=True)
            publish(source, root / 'releases' / new, expected=new)
        select(root, new)
        try:
            if new == NONE:
                service.stop()
            else:
                start(service, args, root / 'releases' / new)
        except (*FAILURES, KeyboardInterrupt):
            try:
                select(root, old)
                if old == NONE:
                    service.stop()
                else:
                    start(service, args, root / 'releases' / old)
            except FAILURES:
                raise ReleaseError('Recovery failed; check service and verified code backup') from None
            raise ReleaseError('Change failed; previous service state restored') from None
        return {**plan, 'dry_run': False, 'service': 'stopped' if new == NONE else 'healthy'}


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    build = commands.add_parser('build')
    build.add_argument('version')
    build.add_argument('destination', type=Path)
    for command in ('deploy', 'rollback'):
        action = commands.add_parser(command)
        action.add_argument('root', type=Path)
        action.add_argument(command, type=Path if command == 'deploy' else str,
                            help='Reviewed build directory' if command == 'deploy' else 'Backup digest or none')
        action.add_argument('--approve', help='Apply only this reviewed plan digest')
    commands.add_parser('serve', help='For the pre-provisioned user service only')
    args = parser.parse_args()
    try:
        if args.command == 'build':
            result = publish(ROOT, args.destination, version=args.version)
        elif args.command == 'serve':
            root = ROOT.parent.parent
            config = target(root)
            require(ROOT.parent.name == 'releases' and ROOT.name == active(root), 'Wrong service release')
            asyncio.run(run(config))
            return
        else:
            result = change(args.root, UserService(), **{args.command: getattr(args, args.command)},
                            approve=args.approve)
        print(json.dumps(result, sort_keys=True))
    except ReleaseError as error:
        parser.exit(1, f'{error}\n')
    except (*FAILURES, RuntimeError):
        parser.exit(1, 'Release operation failed; check local files, gateway configuration and service.\n')


if __name__ == '__main__':
    main()
