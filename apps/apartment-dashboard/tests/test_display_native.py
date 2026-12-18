"""Rehearse the user unit against a temporary release and the loopback TLS fixture, never systemd."""

import os
import runpy
import shlex
import subprocess
import sys
import unittest

from scripts.display_release import ROOT, UNIT, ReleaseError, active, probe, target
from tests import test_display_release as lab

FILES = ROOT.parents[1] / 'ansible/roles/apps/display_native/files'
reconcile = runpy.run_path(str(FILES / 'service.py'))['reconcile']


class LocalManager:
    def __init__(self, service):
        self.running = service.running
        self.lingering = True
        self.loaded = 'absent'
        self.fail_reload = False

    def linger(self):
        return self.lingering

    def inspect(self, unit, state):
        self.unit = unit
        if state != self.loaded:
            raise ReleaseError('Unexpected manager state')

    def reload(self):
        if self.fail_reload:
            self.fail_reload = False
            raise OSError('Manager unavailable')
        link = self.unit.parent / 'default.target.wants' / UNIT
        self.loaded = 'enabled' if link.is_file() else 'disabled' if self.unit.exists() else 'absent'


class NativeTest(unittest.TestCase):
    def setUp(self):
        self.lab = lab.ReleaseTest()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()
        self.home = self.lab.work / 'owner'
        self.home.mkdir(mode=0o700)
        self.root = self.lab.root
        (self.root / 'venv').symlink_to(sys.prefix)
        self.unit = self.home / '.config/systemd/user' / UNIT
        self.link = self.unit.parent / 'default.target.wants' / UNIT
        self.manager = LocalManager(self.lab.service)
        self.spec = {'root': str(self.root), 'unit': (FILES / UNIT).read_text(), 'host': ['fixture'],
                     'helper': 'fixture', 'release': self.lab.info['release']}

    def plan(self, state, approve=''):
        return reconcile(dict(self.spec, state=state, approve=approve), self.home, self.manager)

    def apply(self, state):
        plan = self.plan(state)
        return self.plan(state, plan['approve'])

    def test_boot_link_requires_running_reviewed_release_and_reverses_without_stopping(self):
        preview = self.plan('provision')
        self.assertFalse(self.unit.parent.exists())
        self.spec['host'] = ['another-fixture']
        with self.assertRaises(ReleaseError):
            self.plan('provision', preview['approve'])
        self.apply('provision')
        installed = self.unit.stat().st_ino
        self.assertFalse(self.apply('provision')['changed'])
        self.assertEqual(self.unit.stat().st_ino, installed)
        with self.assertRaises(ReleaseError):
            self.plan('enable')
        self.lab.apply(deploy=self.lab.first)
        self.manager.lingering = False
        with self.assertRaises(ReleaseError):
            self.plan('enable')
        self.manager.lingering = True
        self.spec['release'] = '0' * 64
        with self.assertRaises(ReleaseError):
            self.plan('enable')
        self.spec['release'] = self.lab.info['release']
        plan = self.plan('enable')
        self.assertFalse(os.path.lexists(self.link))
        self.lab.configure(parent='https://other.example.test')
        with self.assertRaises(ReleaseError):
            self.plan('enable', plan['approve'])
        self.lab.configure()
        self.manager.fail_reload = True
        with self.assertRaises(OSError):
            self.apply('enable')
        self.assertFalse(os.path.lexists(self.link))
        self.apply('enable')
        self.assertEqual(self.link.resolve(strict=True), self.unit)
        self.assertFalse(self.apply('enable')['changed'])
        self.apply('disable')
        self.assertFalse(os.path.lexists(self.link))
        self.assertEqual(active(self.root), self.lab.info['release'])
        probe(target(self.root), self.root / 'current')
        self.lab.apply(rollback='none')
        self.assertFalse(os.path.lexists(self.root / 'current'))
        self.assertEqual(self.unit.stat().st_ino, installed)

    def test_boot_verifier_rejects_modified_code_before_import(self):
        self.apply('provision')
        self.lab.apply(deploy=self.lab.first)
        pre = next(line for line in self.unit.read_text().splitlines() if line.startswith('ExecStartPre='))
        command = shlex.split(pre.removeprefix('ExecStartPre='))
        current = self.root / 'current'
        subprocess.run(command, cwd=current, check=True, timeout=5)
        marker = self.lab.work / 'executed'
        lab.save(current / 'scripts/display_release.py', f'open({str(marker)!r}, "w").close()'.encode())
        rejected = subprocess.run(command, cwd=current, capture_output=True, timeout=5, check=False)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertFalse(marker.exists())
        with self.assertRaises(ReleaseError):
            self.plan('enable')

    def test_never_replace_foreign_service_or_drop_ins(self):
        self.unit.parent.mkdir(parents=True, mode=0o700)
        previous = b'[Service]\nRuntimeMaxSec=2h\n'
        lab.save(self.unit, previous)
        with self.assertRaises(ReleaseError):
            self.plan('provision')
        self.assertEqual(self.unit.read_bytes(), previous)
        self.unit.unlink()
        (self.unit.parent / f'{UNIT}.d').mkdir()
        with self.assertRaises(ReleaseError):
            self.plan('provision')
        self.assertFalse(self.unit.exists())
