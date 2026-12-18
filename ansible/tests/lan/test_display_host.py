"""Exercise the host transaction in a private tree, never invoking a service manager."""

import json
import os
import socket
import stat
import sys
import unittest
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from roles.apps.display_host import inputs
from roles.apps.display_host.files import host

APP = Path(__file__).resolve().parents[3] / 'apps/apartment-dashboard'


class Clock(unittest.TestCase):
    def test_require_early_directory_and_real_pinned_marker(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        unit = {'ActiveState': 'active', 'UnitFileState': 'enabled', 'Before': 'sysinit.target',
                'RuntimeDirectory': 'systemd/timesync'}
        self.enterContext(patch.multiple(host, ROOT=base / 'display', RUN=base, UNITS=base,
                                         TMPFILES=base / 'display.conf'))
        self.enterContext(patch.object(host, 'properties', return_value=unit))
        self.enterContext(patch.object(host.pwd, 'getpwnam', return_value=SimpleNamespace(pw_uid=988)))
        self.enterContext(patch.object(os, 'access', return_value=True))
        marker = base / 'systemd/timesync/synchronized'
        marker.parent.mkdir(parents=True)
        marker.parent.chmod(0o755)
        group = 988
        original = Path.lstat

        def local_info(path):
            info = original(path)
            return SimpleNamespace(st_uid=988 if path in (marker, marker.parent) else 0,
                                   st_gid=group, st_mode=info.st_mode)

        with patch.object(Path, 'lstat', local_info):
            with self.assertRaises(FileNotFoundError):
                host.prerequisites(988)
            marker.touch(mode=0o600)
            host.prerequisites(988)
            marker.parent.chmod(0o700)
            with self.assertRaises(ValueError):
                host.prerequisites(988)
            group = host.USER
            marker.parent.chmod(0o701)
            with self.assertRaises(ValueError):
                host.prerequisites(988)
            marker.parent.chmod(0o710)
            host.prerequisites(988)
            with self.assertRaises(ValueError):
                host.prerequisites(987)
            marker.chmod(0o666)
            with self.assertRaises(ValueError):
                host.prerequisites(988)
            marker.chmod(0o600)
            unit['Before'] = 'time-set.target'
            with self.assertRaises(ValueError):
                host.prerequisites(988)


class Provision(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory(dir='/tmp'))).resolve()
        self.enterContext(patch.object(sys, 'path', [str(APP), *sys.path]))
        self.package = self.base / 'reviewed'
        self.token = self.base / 'credential'
        self.token.write_bytes(b'fictional.read-only\n')
        self.token.chmod(0o600)
        builder = import_module('scripts.display_package')
        plan = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="1" height="1"/></svg>'
        identity = 'fictional-stable-entry'
        key = 'd' + host.digest(identity.encode())[:12]
        source = {'version': 1, 'mode': 'live', 'plan_sha256': host.digest(plan), 'pins': [],
                  'rooms': [{'id': 'a', 'name': 'Atrium'}],
                  'devices': [{'id': key, 'name': 'Lamp', 'room': 'a', 'audio': False}],
                  'bindings': [{'id': key, 'registry_id': identity, 'verified': True}]}
        revision = builder.build_package(source, plan, builder.default_preferences(source), self.package)['revision']
        self.spec = {'uid': 988, 'revision': revision, 'operation': 'provision',
                     'hashes': inputs.select(APP, self.package, self.token, revision),
                     'socket': (APP / 'gateway/display-ha.socket').read_text(),
                     'service': (APP / 'gateway/display-ha.service').read_text()}
        self.stage = self.base / 'stage'
        self.stage.mkdir(mode=0o700)
        for name in self.spec['hashes']:
            path = self.token if name == 'token' else self.package / name
            (self.stage / name).write_bytes(path.read_bytes())
            (self.stage / name).chmod(0o600)
        self.enterContext(patch.multiple(host, ROOT=self.base / 'display', RUN=self.base / 'run',
                                         UNITS=self.base / 'units', TMPFILES=self.base / 'display-lan.conf'))
        host.RUN.mkdir()
        host.UNITS.mkdir()
        self.calls = []
        self.enterContext(patch.object(host, 'systemctl', self.manager))
        self.enterContext(patch.object(host, 'prerequisites'))
        self.enterContext(patch.object(os, 'geteuid', return_value=0))
        self.enterContext(patch.object(os, 'chown'))
        self.enterContext(patch.object(os, 'fchown'))
        # Translate only file ownership. Exercise the actual mode, type, link and hash checks.
        check = host.check

        def local_check(path, kind, uid, mode):
            info = path.lstat()
            local = SimpleNamespace(st_uid=uid, st_gid=uid, st_mode=info.st_mode,
                                    st_nlink=info.st_nlink, st_size=info.st_size)
            with patch.object(Path, 'lstat', return_value=local):
                return check(path, kind, uid, mode)

        self.enterContext(patch.object(host, 'check', local_check))

    def manager(self, *args):
        if args[0] == 'show':
            path = host.UNITS / args[-1]
            if not path.exists():
                return 'LoadState=not-found\nActiveState=inactive'
            active = args[-1] == host.SOCKET and ('start', host.SOCKET) in self.calls
            return (f'LoadState=loaded\nFragmentPath={path}\nNeedDaemonReload=no\n'
                    f'ActiveState={"active" if active else "inactive"}\nUnitFileState=enabled')
        self.calls.append(args)
        if args == ('start', host.SOCKET):
            parent = host.RUN / 'display-ha'
            parent.mkdir()
            parent.chmod(0o755)
            listener = self.enterContext(socket.socket(socket.AF_UNIX))
            listener.bind(str(parent / 'ha.sock'))
            (parent / 'ha.sock').chmod(0o600)

    def apply(self):
        review = host.run(self.spec.copy())
        return host.run(dict(self.spec, stage=self.stage, approve=review['approval']))

    def test_provision_preserves_state_and_never_touches_docker(self):
        self.assertTrue(self.apply()['changed'])
        self.assertEqual(self.calls, [('daemon-reload',), ('enable', host.SOCKET), ('start', host.SOCKET)])
        state = host.ROOT / 'state/viewers'
        state.write_bytes(b'revocations')
        self.assertFalse(self.apply()['changed'])
        self.assertEqual(state.read_bytes(), b'revocations')
        self.assertEqual(stat.S_IMODE((host.ROOT / 'token').stat().st_mode), 0o400)
        (host.RUN / 'lan').rmdir()
        self.assertTrue(self.apply()['changed'])
        self.assertEqual(stat.S_IMODE((host.RUN / 'lan').stat().st_mode), 0o700)
        self.assertEqual(len(self.calls), 3)

    def test_stale_plan_and_tampered_transfer_leave_no_runtime(self):
        review = host.run(self.spec.copy())
        with self.assertRaises(ValueError):
            host.run(dict(self.spec, target='changed', stage=self.stage, approve=review['approval']))
        (self.stage / 'plan.svg').write_bytes(b'unreviewed')
        with self.assertRaises(ValueError):
            self.apply()
        self.assertFalse(host.ROOT.exists())
        self.assertFalse(self.calls)

    def test_no_conflict_adoption(self):
        (host.RUN / 'lan').symlink_to(self.base)
        with self.assertRaises(ValueError):
            self.apply()
        (host.RUN / 'lan').unlink()
        other = host.UNITS / host.SERVICE
        other.write_text('unrelated')
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(other.read_text(), 'unrelated')
        self.assertFalse(self.calls)

    def test_rotation_requires_separate_approval_and_no_pending_switch(self):
        self.apply()
        installed = host.ROOT / 'token'
        inode = installed.stat().st_ino
        new = b'another.fictional'
        (self.stage / 'token').write_bytes(new)
        self.spec['hashes']['token'] = host.digest(new)
        with self.assertRaises(ValueError):
            self.apply()
        self.spec['operation'] = 'rotate'
        releases = host.ROOT / 'releases'
        releases.mkdir(mode=0o700)
        pointer = releases / 'state.json'
        pointer.write_text(json.dumps({'pending': {}}))
        pointer.chmod(0o400)
        with self.assertRaises(ValueError):
            self.apply()
        pointer.unlink()
        self.assertEqual(installed.stat().st_ino, inode)
        self.assertTrue(self.apply()['changed'])
        self.assertNotEqual(installed.stat().st_ino, inode)
        self.assertEqual(installed.read_bytes(), new)
        self.assertEqual(len(self.calls), 3)

    def test_rejects_unsafe_credentials_and_wrong_revision(self):
        for invalid in (b'a/b', b'one\ntwo', b'x' * 4097):
            self.token.write_bytes(invalid)
            with self.assertRaises(ValueError):
                inputs.select(APP, self.package, self.token, self.spec['revision'])
        self.token.write_bytes(b'fictional')
        with self.assertRaises(ValueError):
            inputs.select(APP, self.package, self.token, '0' * 64)
        self.token.chmod(0o644)
        with self.assertRaises(ValueError):
            inputs.select(APP, self.package, self.token, self.spec['revision'])
