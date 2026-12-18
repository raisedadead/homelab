"""Disposable local release rehearsal. No systemd, HA, Docker, home or network outside loopback."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.display_access import Access
from scripts.display_assets import ROOT
from scripts.display_release import (
    GATEWAY,
    WEB,
    ReleaseError,
    active,
    change,
    probe,
    target,
    verify,
)
from tests.gateway_lab import HOST, LOOPBACK, certificates, package_for

# Run the installed gateway and its actual TLS and access policy. No HA worker
# or Pi time service in the lab; there is deliberately no production lab flag.
LAB = '''
import asyncio
from pathlib import Path
from scripts.display_release import ROOT, active, target
from scripts.display_gateway import Gateway, tls_context
from urllib.parse import urlsplit

async def serve():
    root = ROOT.parent.parent
    assert ROOT == Path.cwd() and ROOT.name == active(root)
    args = target(root)
    assert args.bind == '127.0.0.1'
    gateway = Gateway(args.origin, args.parent, args.package, args.database)
    async with gateway.server(args.bind, urlsplit(args.origin).port, tls_context(args.cert, args.key)):
        await asyncio.Future()

asyncio.run(serve())
'''


class LoopbackService:
    def __init__(self, root):
        self.root = root
        self.child = None

    def check(self, root, *, starting):
        if root != self.root or (starting and target(root).bind != LOOPBACK):
            raise ReleaseError('Wrong lab target')

    def restart(self):
        self.stop()
        self.release = (self.root / 'current').resolve(strict=True)
        self.child = subprocess.Popen([sys.executable, '-EsB', '-c', LAB], cwd=self.release,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL)

    def running(self, release):
        return self.child is not None and self.child.poll() is None and self.release == release

    def stop(self):
        if self.child is not None:
            self.child.terminate()
            self.child.wait(timeout=5)
            self.child = None


def save(path, data):
    path.write_bytes(data)
    path.chmod(0o600)


def build(cwd, version, destination):
    return json.loads(subprocess.check_output(
        [sys.executable, '-EsB', '-m', 'scripts.display_release', 'build', version, destination], cwd=cwd))


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.work / 'target'
        self.root.mkdir(mode=0o700)
        self.service = LoopbackService(self.root)
        self.addCleanup(self.service.stop)
        self.private = self.root / 'private'
        self.private.mkdir(mode=0o700)
        certificates(self.private)
        (self.private / 'key').rename(self.private / 'key.pem')
        (self.private / 'cert').rename(self.private / 'cert.pem')
        package_for(self.private, 'fictional').rename(self.private / 'package')
        save(self.private / 'token', b'fictional')
        with socket.socket() as reservation:
            reservation.bind((LOOPBACK, 0))
            port = reservation.getsockname()[1]
        self.config = {'hostname': socket.gethostname(), 'origin': f'https://{HOST}:{port}',
                       'parent': None, 'bind': LOOPBACK, 'upstream': 'ws://127.0.0.1:1/api/websocket'}
        self.configure()
        self.first = self.work / 'first'
        self.info = build(ROOT, '1.0.0', self.first)

    def configure(self, **changes):
        save(self.root / 'target.json', json.dumps({**self.config, **changes}).encode())

    def apply(self, **action):
        plan = change(self.root, self.service, **action)
        self.assertTrue(plan['dry_run'])
        return change(self.root, self.service, approve=plan['approve'], **action)

    def test_clean_rebuild_and_release_boundary(self):
        clean = self.work / 'clean'
        for name in [*WEB, *GATEWAY]:
            (clean / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, clean / name)
        self.assertEqual(build(clean, '1.0.0', self.work / 'rebuilt'), self.info)
        for name in ['display/offline.js', 'display/review.js', 'display/light-controls.js',
                     'display/light-controls.css', 'display/simulation.js', 'scripts/display_preview.py',
                     'display/roster.json', 'scripts/token', 'shared/private.svg']:
            self.assertFalse((self.first / name).exists())
            save(clean / name, b'not releasable')
        self.assertEqual(build(clean, '1.0.0', self.work / 'with-extras'), self.info)
        save(self.first / 'display/unknown.js', b'unreviewed')
        with self.assertRaises(ReleaseError):
            change(self.root, self.service, deploy=self.first)
        (self.first / 'display/unknown.js').unlink()
        save(self.first / 'display/client.js', b'changed')
        with self.assertRaises(ReleaseError):
            change(self.root, self.service, deploy=self.first)

    def test_wrong_target_unsafe_link_and_stale_plan_do_not_activate(self):
        self.configure(hostname='wrong-' + socket.gethostname())
        with self.assertRaises(ReleaseError):
            change(self.root, self.service, deploy=self.first)
        self.configure()
        alias = self.work / 'alias'
        alias.symlink_to(self.root)
        with self.assertRaises(ReleaseError):
            change(alias, self.service, deploy=self.first)
        current = self.root / 'current'
        current.symlink_to(self.private)
        with self.assertRaises(ReleaseError):
            change(self.root, self.service, deploy=self.first)
        self.assertEqual(current.resolve(), self.private)
        current.unlink()
        plan = change(self.root, self.service, deploy=self.first)
        self.configure(parent='https://parent.example.test')
        with self.assertRaises(ReleaseError):
            change(self.root, self.service, deploy=self.first, approve=plan['approve'])
        self.assertEqual(set(os.listdir(self.root)), {'target.json', 'private'})
        self.assertFalse((self.private / 'viewers').exists())
        self.assertIsNone(self.service.child)

    def test_update_failure_recovery_backup_and_rollback_preserve_edits(self):
        # A built but unreadable pairing page fails in the actual gateway at startup.
        source = self.work / 'source'
        shutil.copytree(self.first, source)
        save(source / 'display/pair.html', b'\xff')
        broken = self.work / 'broken'
        build(source, '1.1.0', broken)
        with self.assertRaisesRegex(ReleaseError, 'previous service state restored'):
            self.apply(deploy=broken)
        self.assertFalse(os.path.lexists(self.root / 'current'))
        self.assertIsNone(self.service.child)

        initial = self.apply(deploy=self.first)
        self.assertEqual(initial['service'], 'healthy')
        old = initial['release']
        operator = Access(self.private / 'viewers')
        operator.issue('lab', 600)
        with self.assertRaisesRegex(ReleaseError, 'previous service state restored'):
            self.apply(deploy=broken)
        self.assertEqual(active(self.root), old)
        probe(target(self.root), self.root / 'current')
        self.assertIn('pending=1', operator.status())
        self.assertEqual(verify(self.root / 'backups' / old, old), self.info)

        save(source / 'display/pair.html', (ROOT / 'display/pair.html').read_bytes() + b'<!-- lab -->')
        second = self.work / 'second'
        build(source, '1.1.1', second)
        with self.assertRaisesRegex(ReleaseError, 'Unexpected pairing page'):
            probe(target(self.root), second)
        update = self.apply(deploy=second)
        self.assertNotEqual(update['web'], initial['web'])
        self.assertEqual(active(self.root), update['release'])
        self.assertIn('pending=1', operator.status())
        operator.revoke('lab')
        save(self.private / 'preferences.json', b'{"order":[2,1]}')
        save(self.work / 'native-home.json', b'{"edited":true}')
        saved = {p: p.read_bytes() for p in self.work.rglob('*') if p.is_file()
                 and (self.private in p.parents and p.name != 'viewers' or p.name == 'native-home.json')}
        # Lose both the original build and old installed code. The independent code backup must suffice.
        shutil.rmtree(self.first)
        shutil.rmtree(self.root / 'releases' / old)
        self.assertEqual(self.apply(rollback=old)['service'], 'healthy')
        self.assertEqual(active(self.root), old)
        self.assertEqual(verify(self.root / 'releases' / old), self.info)
        self.assertEqual(self.apply(rollback='none')['service'], 'stopped')
        self.assertIsNone(self.service.child)
        self.assertFalse(os.path.lexists(self.root / 'current'))
        self.assertIn('revocations=1', operator.status())
        for path, data in saved.items():
            self.assertEqual(path.read_bytes(), data)
