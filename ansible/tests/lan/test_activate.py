"""Exercise the host transaction and real Docker argument/inspection logic without a daemon."""

import fcntl
import json
import os
import subprocess
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from roles.apps.display_gateway.files import activate


class LocalEngine(activate.Docker):
    def __init__(self):
        super().__init__([], 'gateway-test', {})
        self.images = {}
        self.packages = set()
        self.item: dict | None = None
        self.failure: str | None = None
        self.starts = []
        self.calls = []

    @property
    def existing_item(self):
        if self.item is None:
            raise AssertionError('Expected a gateway container')
        return self.item

    def check_paths(self, release):
        if release['revision'] not in self.packages:
            raise FileNotFoundError('Missing lab package')

    def run(self, *args, extra=None):
        self.calls.append(args)
        if args[:2] == ('image', 'inspect'):
            if args[2] not in self.images:
                raise subprocess.CalledProcessError(1, args)
            return json.dumps([self.images[args[2]]]).encode()
        if args[:2] == ('container', 'ls'):
            return self.item['Id'].encode() if self.item else b''
        if args[:2] == ('container', 'inspect'):
            return json.dumps([self.item]).encode()
        if args[:3] == ('container', 'rm', '--force') and args[3] == self.existing_item['Id']:
            self.item = None
            return b''
        if args[0] == 'exec':
            if self.failure == 'disconnected':
                self.failure = None
                raise subprocess.CalledProcessError(1, args)
            return b''
        if args[0] != 'compose' or extra is None:
            raise AssertionError('Expected Compose with a pinned release environment')
        path = args[args.index('-f') + 1]
        image = 'sha256:' + extra['DISPLAY_IMAGE_SHA256']
        if 'config' in args:
            service = {'image': image, 'network_mode': 'none', 'pull_policy': 'never'}
            return json.dumps({'name': self.project, 'services': {'display': service}}).encode()
        if ('up' not in args or '--no-build' not in args or args[args.index('--pull') + 1] != 'never'
                or '--wait' not in args or args[-1] != 'display'):
            raise AssertionError('Expected an offline health-gated switch')
        self.starts.append((Path(path).read_bytes(), extra))
        failure = self.failure
        if failure != 'disconnected':
            self.failure = None
        self.item = {
            'Id': 'c' * 64, 'Name': f'/{self.project}-display-1',
            'Config': {'Labels': {'com.docker.compose.project': self.project, 'com.docker.compose.service': 'display',
                                  'com.docker.compose.project.config_files': path}},
            'HostConfig': {'NetworkMode': 'none'}, 'Image': 'sha256:' + 'f' * 64 if failure == 'wrong' else image,
            'State': {'Running': True, 'Paused': False,
                      'Health': {'Status': 'unhealthy' if failure == 'health' else 'healthy'}},
        }
        if failure == 'timeout':
            raise subprocess.TimeoutExpired(args, 180)
        return b''


class GatewayActivation(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.engine = LocalEngine()
        self.first = self.release('a', '1')
        self.second = self.release('b', '2')

    def release(self, digest, local):
        image = f'ghcr.io/example/apartment-gateway@sha256:{digest * 64}'
        path = self.root / digest
        path.write_bytes(f'# approved compose {digest}\n'.encode())
        self.engine.images[image] = {'Os': 'linux', 'Architecture': 'arm64', 'RepoDigests': [image],
                                     'Id': 'sha256:' + local * 64}
        revision = sha256(f'package-{digest}'.encode()).hexdigest()
        self.engine.packages.add(revision)
        return {'image': image, 'revision': revision, 'timesync_uid': 4242,
                'origin': f'https://{digest}.example.test', 'compose_sha256': sha256(path.read_bytes()).hexdigest()}

    def run_action(self, release, path=None, *, action='deploy', expected='none'):
        request = dict(release, action=action, expected_current=expected)
        return activate.transact(request, self.root / path if path else None, root=self.root, docker=self.engine)

    def upgrade(self):
        first = self.run_action(self.first, 'a')['current']
        second = self.run_action(self.second, 'b', expected=first)
        self.assertEqual(second['previous'], first)
        return first, second['current']

    def test_plan_reports_actual_even_with_stale_expectation_and_never_mutates(self):
        plan = self.run_action(self.first, 'a', action='plan', expected='d' * 64)
        self.assertEqual(plan['current'], 'none')
        self.assertFalse(plan['changed'])
        self.assertFalse((self.root / 'releases').exists())
        self.assertFalse(self.engine.calls)
        first, second = self.upgrade()
        self.assertEqual(first, plan['candidate'])
        self.engine.calls.clear()
        rollback = self.run_action(self.first, action='plan')
        self.assertEqual(rollback, {'current': second, 'previous': first, 'candidate': first, 'changed': False})
        with self.assertRaisesRegex(activate.ActivationError, 'changed'):
            self.run_action(self.first, action='rollback', expected=first)
        self.assertFalse(self.engine.calls)

    def test_rollback_uses_retained_compose_and_daemon_id_not_manifest_or_database_snapshot(self):
        state = self.root / 'state'
        state.mkdir()
        viewers = state / 'viewers'
        viewers.write_bytes(b'paired')
        first, second = self.upgrade()
        original = self.engine.starts[0]
        self.assertEqual(original[1], {'DISPLAY_IMAGE_SHA256': '1' * 64, 'DISPLAY_REVISION': self.first['revision'],
                                       'DISPLAY_ORIGIN': self.first['origin'], 'TIMESYNC_UID': '4242'})
        viewers.write_bytes(b'revoked')
        (self.root / 'a').unlink()
        result = self.run_action(self.first, action='rollback', expected=second)
        self.assertEqual(result, {'current': first, 'previous': second, 'changed': True})
        self.assertEqual(self.engine.starts[-1], original)
        self.assertEqual(viewers.read_bytes(), b'revoked')
        self.assertEqual(self.engine.existing_item['Image'], self.engine.images[self.first['image']]['Id'])

    def test_missing_rollback_package_and_failed_rollback_leave_current_selected(self):
        first, second = self.upgrade()
        self.engine.packages.remove(self.first['revision'])
        with self.assertRaises(FileNotFoundError):
            self.run_action(self.first, action='rollback', expected=second)
        self.assertEqual(len(self.engine.starts), 2)
        self.engine.packages.add(self.first['revision'])
        self.engine.failure = 'health'
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first, action='rollback', expected=second)
        self.assertEqual(self.engine.starts[-1], self.engine.starts[1])
        plan = self.run_action(self.first, action='plan')
        self.assertEqual((plan['current'], plan['previous']), (second, first))

    def test_rollback_approval_covers_every_field_and_cannot_supply_new_compose(self):
        first, second = self.upgrade()
        self.engine.calls.clear()
        for change in [self.second, {'timesync_uid': 0}, {'compose_sha256': 'f' * 64},
                       {'origin': 'https://other.example.test'}, {'revision': 'f' * 64}, {'image': self.second['image']}]:
            with self.subTest(change=change), self.assertRaises(activate.ActivationError):
                self.run_action(self.first | change, action='rollback', expected=second)
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first, 'a', action='rollback', expected=second)
        self.assertFalse(self.engine.calls)
        self.assertEqual(self.run_action(self.second, 'b', action='plan')['previous'], first)

    def test_healthy_retry_is_noop_but_stopped_container_is_repaired_without_rotating_previous(self):
        first, second = self.upgrade()
        retry = self.run_action(self.second, 'b', expected=second)
        self.assertEqual(retry, {'changed': False, 'current': second, 'previous': first})
        self.assertEqual(len(self.engine.starts), 2)
        self.engine.existing_item['State']['Running'] = False
        repair = self.run_action(self.second, 'b', expected=second)
        self.assertEqual(repair, retry | {'changed': True})
        self.assertTrue(self.engine.existing_item['State']['Running'])

    def test_missing_prior_or_untrusted_candidate_image_never_interrupts_service(self):
        first = self.run_action(self.first, 'a')['current']
        image = self.second['image']
        valid = self.engine.images[image]
        for change in [{'Os': 'windows'}, {'Architecture': 'amd64'}, {'RepoDigests': [self.first['image']]},
                       {'RepoDigests': [image.replace('/example/', '/another/')]}, {'Id': 'sha256:short'}]:
            self.engine.images[image] = valid | change
            with self.subTest(change=change), self.assertRaises(activate.ActivationError):
                self.run_action(self.second, 'b', expected=first)
        self.engine.images[image] = valid
        del self.engine.images[self.first['image']]
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_action(self.second, 'b', expected=first)
        self.assertEqual(len(self.engine.starts), 1)

    def test_failed_initial_activation_removes_only_its_container(self):
        self.engine.failure = 'wrong'
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first, 'a')
        self.assertIsNone(self.engine.item)
        self.assertEqual(self.run_action(self.first, 'a', action='plan')['current'], 'none')

    def test_failed_health_identity_wait_or_state_commit_restores_prior_tuple(self):
        first = self.run_action(self.first, 'a')['current']
        for failure in ('health', 'wrong', 'timeout', 'disconnected'):
            self.engine.failure = failure
            with self.subTest(failure=failure), self.assertRaises(activate.ActivationError):
                self.run_action(self.second, 'b', expected=first)
            self.assertEqual(self.engine.starts[-1], self.engine.starts[0])
            self.assertEqual(self.engine.existing_item['State']['Health']['Status'], 'healthy')
        with patch.object(Path, 'replace', side_effect=OSError), self.assertRaises(activate.ActivationError):
            self.run_action(self.second, 'b', expected=first)
        self.assertEqual(self.engine.starts[-1], self.engine.starts[0])
        state = self.run_action(self.second, 'b', action='plan')
        self.assertEqual((state['current'], state['previous']), (first, 'none'))

    def test_unrelated_project_resource_is_not_recreated_or_removed(self):
        first = self.run_action(self.first, 'a')['current']
        item = self.engine.existing_item
        item['Config']['Labels']['com.docker.compose.project.config_files'] = '/different/compose.yaml'
        with self.assertRaisesRegex(activate.ActivationError, 'Unrelated'):
            self.run_action(self.second, 'b', expected=first)
        self.assertIs(self.engine.item, item)
        self.assertEqual(len(self.engine.starts), 1)

    def test_rejects_tampered_retained_compose_before_rollback(self):
        first, second = self.upgrade()
        path = self.root / 'releases' / first / 'compose.yaml'
        path.chmod(0o600)
        path.write_bytes(b'not the retained compose')
        path.chmod(0o400)
        self.engine.calls.clear()
        with self.assertRaisesRegex(activate.ActivationError, 'fingerprint'):
            self.run_action(self.first, action='rollback', expected=second)
        self.assertFalse(self.engine.calls)

    def test_unsafe_paths_wrong_hash_and_parallel_activation_are_rejected_before_docker(self):
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first, 'b')
        (self.root / 'link').symlink_to(self.root / 'a')
        with self.assertRaises(OSError):
            self.run_action(self.first, 'link')
        fd = os.open(self.root, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                self.run_action(self.first, 'a')
        finally:
            os.close(fd)
        (self.root / 'releases').symlink_to(self.root)
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first, 'a')
        self.assertFalse(self.engine.calls)

    def test_rejects_unpinned_references_invalid_origins_and_untrusted_clock(self):
        for change in [{'image': 'ghcr.io/example/apartment-gateway:latest'}, {'image': self.first['image'] + '\n'},
                       {'origin': 'https://display.example.test/path'}, {'origin': 'https://a:b@example.test'},
                       {'timesync_uid': True}, {'timesync_uid': 10001}, {'revision': '../state'}, {'other': 'value'}]:
            with self.subTest(change=change), self.assertRaises(activate.ActivationError):
                self.run_action(self.first | change, 'a', action='plan')
