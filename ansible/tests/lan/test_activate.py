"""Exercise the host transaction and real Docker argument/inspection logic without a daemon."""

import fcntl
import json
import os
import stat
import subprocess
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from roles.apps.display_gateway.files import activate


class PowerCut(BaseException):
    """Bypass in-process recovery, leaving the daemon and disk for the next invocation."""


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
        if args[:2] == ('container', 'update') and args[3:] == (self.existing_item['Id'],):
            if args[2] not in ('--restart=unless-stopped', '--restart=no'):
                raise AssertionError('Unexpected restart policy')
            self.existing_item['HostConfig']['RestartPolicy']['Name'] = args[2].split('=')[1]
            if self.failure == 'cut-after-disarm':
                raise PowerCut
            return b''
        if args[:3] == ('container', 'rm', '--force') and args[3] == self.existing_item['Id']:
            if self.failure == 'remove':
                raise subprocess.CalledProcessError(1, args)
            self.item = None
            if self.failure == 'cut-after-remove':
                raise PowerCut
            return b''
        if args[0] == 'exec' and args[1] == self.existing_item['Id']:
            if self.failure == 'power-cut':
                self.failure = None
                raise PowerCut
            if self.failure == 'disconnected':
                self.failure = None
                raise subprocess.CalledProcessError(1, args)
            return b''
        if args[0] != 'compose' or extra is None:
            raise AssertionError('Expected Compose with a pinned release environment')
        path = args[args.index('-f') + 1]
        image = 'sha256:' + extra['DISPLAY_IMAGE_SHA256']
        config_hash = sha256(Path(path).read_bytes()).hexdigest()
        if args[-2:] == ('config', '--hash=display'):
            return f'display {config_hash}\n'.encode()
        if 'config' in args:
            service = {'image': image, 'network_mode': 'none', 'pull_policy': 'never', 'restart': 'no'}
            if extra['DISPLAY_HA_ORIGIN']:
                service['environment'] = {'DISPLAY_HA_ORIGIN': extra['DISPLAY_HA_ORIGIN']}
            return json.dumps({'name': self.project, 'services': {'display': service}}).encode()
        if ('up' not in args or '--no-build' not in args or '--force-recreate' not in args
                or args[args.index('--pull') + 1] != 'never'
                or '--wait' not in args or args[-1] != 'display'):
            raise AssertionError('Expected an offline health-gated switch')
        self.starts.append((Path(path).read_bytes(), extra))
        failure = self.failure
        if failure not in ('disconnected', 'power-cut'):
            self.failure = None
        self.item = {
            'Id': f'{len(self.starts):064x}', 'Name': f'/{self.project}-display-1',
            'Config': {'Labels': {'com.docker.compose.project': self.project, 'com.docker.compose.service': 'display',
                                  'com.docker.compose.oneoff': 'False', 'com.docker.compose.container-number': '1',
                                  'com.docker.compose.config-hash': config_hash,
                                  'com.docker.compose.project.config_files': path}},
            'HostConfig': {'NetworkMode': 'none', 'RestartPolicy': {'Name': 'no'}},
            'Image': 'sha256:' + 'f' * 64 if failure == 'wrong' else image,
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

    def run_action(self, release, path=None, *, action='deploy', expected='none', expected_pending=None,
                   expected_container=None, expected_mount=None):
        request = dict(release, action=action, expected_current=expected)
        if expected_pending is not None:
            request['expected_pending'] = expected_pending
        if expected_container is not None:
            request['expected_container'] = expected_container
        if expected_mount is not None:
            request['expected_mount'] = expected_mount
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
                                       'DISPLAY_ORIGIN': self.first['origin'], 'TIMESYNC_UID': '4242',
                                       'DISPLAY_HA_ORIGIN': ''})
        viewers.write_bytes(b'revoked')
        (self.root / 'a').unlink()
        result = self.run_action(self.first, action='rollback', expected=second)
        self.assertEqual(result, {'current': first, 'previous': second, 'changed': True})
        self.assertEqual(self.engine.starts[-1], original)
        self.assertEqual(viewers.read_bytes(), b'revoked')
        self.assertEqual(self.engine.existing_item['Image'], self.engine.images[self.first['image']]['Id'])

    def test_only_the_exact_retained_parent_can_be_restored(self):
        embedded = self.first | {'ha_origin': 'https://ha.example.test'}
        parent = self.run_action(embedded, 'a')['current']
        standalone = self.run_action(self.first, 'a', expected=parent)['current']
        self.assertNotEqual(parent, standalone)
        self.assertEqual(self.engine.starts[-1][1]['DISPLAY_HA_ORIGIN'], '')
        for other in (self.first, embedded | {'ha_origin': 'https://other.example.test'}):
            with self.assertRaises(activate.ActivationError):
                self.run_action(other, action='rollback', expected=standalone)
        self.run_action(embedded, action='rollback', expected=standalone)
        self.assertEqual(self.engine.starts[-1][1]['DISPLAY_HA_ORIGIN'], embedded['ha_origin'])

    def test_parent_requires_exact_distinct_https_sibling(self):
        for invalid in (None, '', self.first['origin'], 'https://ha.test', 'http://ha.example.test',
                        'https://ha.example.test:443', 'https://ha.example.test/', 'https://ha.example.test\n',
                        'https://HA.example.test', 'https://*.example.test', 'https://-ha.example.test',
                        'https://ha.other.test', 'https://sub.ha.example.test', 'https://a@ha.example.test'):
            with self.subTest(parent=invalid), self.assertRaises(activate.ActivationError):
                self.run_action(self.first | {'ha_origin': invalid}, 'a', action='plan')
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first | {'origin': 'https://a.test', 'ha_origin': 'https://ha.test'}, 'a', action='plan')
        self.assertFalse(self.engine.calls)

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

    def test_recreation_binds_active_container_and_installed_file_without_rotating_history(self):
        first, second = self.upgrade()
        token = self.root / 'token'
        token.write_bytes(b'fixture')
        plan = self.run_action(self.second, action='plan-recreate')
        approval = {'action': 'recreate', 'expected': second, 'expected_container': plan['container'],
                    'expected_mount': plan['mount']}
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first, **approval)
        replacement = self.root / 'replacement'
        replacement.write_bytes(b'replacement')
        replacement.replace(token)
        with self.assertRaisesRegex(activate.ActivationError, 'mount changed'):
            self.run_action(self.second, **approval)
        self.assertEqual(len(self.engine.starts), 2)
        approval['expected_mount'] = self.run_action(self.second, action='plan-recreate')['mount']
        result = self.run_action(self.second, **approval)
        self.assertEqual(result, {'current': second, 'previous': first, 'changed': True})
        cid = self.engine.existing_item['Id']
        self.assertNotEqual(cid, plan['container'])
        self.assertIn(('exec', cid, '/gateway', 'ready', self.second['origin']), self.engine.calls)
        with self.assertRaisesRegex(activate.ActivationError, 'container changed'):
            self.run_action(self.second, **approval)
        self.assertEqual(len(self.engine.starts), 3)
        approval['expected_container'] = cid
        self.engine.failure = 'disconnected'
        with self.assertRaisesRegex(activate.ActivationError, 'check installed token'):
            self.run_action(self.second, **approval)
        self.assertEqual(token.read_bytes(), b'replacement')
        self.assertEqual(self.run_action(self.first, action='plan')['current'], second)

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

    def withdrawal(self):
        first = self.run_action(self.first, 'a')['current']
        self.engine.calls.clear()
        plan = self.run_action(self.first, action='plan-withdraw')
        self.assertEqual(plan, {'current': first, 'previous': 'none', 'candidate': first,
                                'container': self.engine.existing_item['Id'], 'changed': False})
        self.assertFalse(any(call[1] in ('update', 'rm') for call in self.engine.calls))
        return {'action': 'withdraw', 'expected': first, 'expected_container': plan['container']}

    def test_withdraw_disarms_and_removes_only_the_gateway_without_revoking_viewers(self):
        approval = self.withdrawal()
        cid = approval['expected_container']
        viewers = self.root / 'state'
        viewers.mkdir()
        (viewers / 'grant').write_bytes(b'paired')
        self.engine.existing_item['State']['Health']['Status'] = 'unhealthy'
        (self.root / 'a').unlink()
        with patch.object(self.engine, 'check_paths', side_effect=AssertionError('Runtime inputs offline')):
            result = self.run_action(self.first, **approval)
        self.assertEqual(result, {'current': 'none', 'previous': 'none', 'changed': True})
        self.assertIsNone(self.engine.item)
        self.assertEqual((viewers / 'grant').read_bytes(), b'paired')
        self.assertEqual(activate.retained(self.root / 'releases', approval['expected']), self.first)
        self.assertIn(self.first['image'], self.engine.images)
        self.assertFalse(any(call[0] == 'exec' or 'up' in call for call in self.engine.calls))
        self.assertLess(self.engine.calls.index(('container', 'update', '--restart=no', cid)),
                        self.engine.calls.index(('container', 'rm', '--force', cid)))
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first, **approval)
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first, action='plan-withdraw')

    def test_withdraw_requires_exact_selection_and_no_predecessor_or_pending_trial(self):
        approval = self.withdrawal()
        self.engine.calls.clear()
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first, action='withdraw', expected=approval['expected'])
        for change in ({'expected': 'none'}, {'path': 'a'}):
            with self.subTest(change=change), self.assertRaises(activate.ActivationError):
                self.run_action(self.first, **(approval | change))
        for change in ({'compose_sha256': 'f' * 64}, {'revision': 'f' * 64}, {'origin': self.second['origin']},
                       {'timesync_uid': 0}, {'image': self.second['image']}):
            with self.subTest(change=change), self.assertRaises(activate.ActivationError):
                self.run_action(self.first | change, **approval)
        self.assertFalse(self.engine.calls)
        trial = self.interrupt(self.second, 'b', approval['expected'])
        for request in ({'action': 'plan-withdraw'}, approval):
            with self.assertRaises(activate.ActivationError):
                self.run_action(self.first, **request)
        self.assertIs(self.engine.item, trial)
        second = self.run_action(self.second, 'b', expected=approval['expected'])['current']
        self.engine.calls.clear()
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.second, action='plan-withdraw')
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.second, action='withdraw', expected=second,
                            expected_container=self.engine.existing_item['Id'])
        self.assertFalse(self.engine.calls)

    def test_withdraw_refuses_missing_recreated_foreign_or_drifted_container_before_disarm(self):
        approval = self.withdrawal()
        item = self.engine.existing_item
        labels = item['Config']['Labels']
        with patch.object(self.engine, 'item', None), self.assertRaises(activate.ActivationError):
            self.run_action(self.first, **approval)
        for obj, change in ((item, {'Id': 'e' * 64}), (item, {'Image': 'sha256:' + 'f' * 64}),
                            (labels, {'com.docker.compose.project.config_files': '/other/compose.yaml'}),
                            (labels, {'com.docker.compose.config-hash': 'f' * 64}),
                            (labels, {'com.docker.compose.oneoff': 'True'}),
                            (self.engine.images[self.first['image']], {'RepoDigests': []})):
            with self.subTest(change=change), patch.dict(obj, change), self.assertRaises(activate.ActivationError):
                self.run_action(self.first, **approval)
        self.assertIs(self.engine.item, item)
        self.assertFalse(any(call[1] in ('update', 'rm') for call in self.engine.calls))

    def test_withdraw_interrupted_before_journal_can_be_replanned_with_restart_off(self):
        approval = self.withdrawal()
        self.engine.failure = 'cut-after-disarm'
        with self.assertRaises(PowerCut):
            self.run_action(self.first, **approval)
        self.assertEqual(self.engine.existing_item['HostConfig']['RestartPolicy']['Name'], 'no')
        plan = self.run_action(self.first, action='plan-withdraw')
        self.assertEqual(plan['container'], approval['expected_container'])
        self.engine.failure = None
        self.run_action(self.first, **approval)
        self.assertIsNone(self.engine.item)

    def test_failed_withdrawal_recovery_refuses_a_replacement_and_never_restarts(self):
        approval = self.withdrawal()
        self.engine.failure = 'remove'
        with self.assertRaisesRegex(activate.ActivationError, 'recovery failed'):
            self.run_action(self.first, **approval)
        item = self.engine.existing_item
        self.assertEqual(item['HostConfig']['RestartPolicy']['Name'], 'no')
        self.engine.failure = None
        plan = self.run_action(self.first, action='plan-recover')
        self.assertEqual((plan['current'], plan['pending']), ('none', approval['expected']))
        with patch.dict(item, Id='d' * 64), self.assertRaises(activate.ActivationError):
            self.run_action(self.first, action='recover', expected_pending=plan['pending'])
        self.assertIs(self.engine.item, item)
        self.run_action(self.first, action='recover', expected_pending=plan['pending'])
        self.assertIsNone(self.engine.item)
        self.assertEqual(len(self.engine.starts), 1)

    def test_power_cut_after_withdrawal_removal_recovers_only_the_journal(self):
        approval = self.withdrawal()
        self.engine.failure = 'cut-after-remove'
        with self.assertRaises(PowerCut):
            self.run_action(self.first, **approval)
        self.assertIsNone(self.engine.item)
        self.engine.calls.clear()
        result = self.run_action(self.first, action='recover', expected_pending=approval['expected'])
        self.assertEqual(result, {'current': 'none', 'previous': 'none', 'changed': True})
        self.assertFalse((self.root / 'releases' / 'state.json').exists())
        self.assertTrue(all(call[:2] == ('container', 'ls') for call in self.engine.calls))

    def test_failed_initial_activation_removes_only_its_container(self):
        self.engine.failure = 'disconnected'
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first, 'a')
        self.assertIsNone(self.engine.item)
        self.assertEqual(self.run_action(self.first, 'a', action='plan')['current'], 'none')

    def test_failed_health_wait_or_state_commit_restores_prior_tuple(self):
        first = self.run_action(self.first, 'a')['current']
        for failure in ('health', 'timeout', 'disconnected'):
            self.engine.failure = failure
            with self.subTest(failure=failure), self.assertRaises(activate.ActivationError):
                self.run_action(self.second, 'b', expected=first)
            self.assertEqual(self.engine.starts[-1], self.engine.starts[0])
            self.assertEqual(self.engine.existing_item['State']['Health']['Status'], 'healthy')
            self.assertEqual(self.engine.existing_item['HostConfig']['RestartPolicy']['Name'], 'unless-stopped')

        replace = Path.replace

        def fail_commit(source, target):
            if target.name == 'state.json' and json.loads(source.read_bytes())['current'] != first:
                raise OSError
            return replace(source, target)

        with patch.object(Path, 'replace', fail_commit), self.assertRaises(activate.ActivationError):
            self.run_action(self.second, 'b', expected=first)
        self.assertEqual(self.engine.starts[-1], self.engine.starts[0])
        state = self.run_action(self.second, 'b', action='plan')
        self.assertEqual((state['current'], state['previous']), (first, 'none'))

    def interrupt(self, release, path, expected='none'):
        self.engine.failure = 'power-cut'
        with self.assertRaises(PowerCut):
            self.run_action(release, path, expected=expected)
        item = self.engine.existing_item
        self.assertEqual(item['HostConfig']['RestartPolicy']['Name'], 'no')
        return item

    def test_recover_first_upgrade_restores_only_committed_release_without_readiness(self):
        first = self.run_action(self.first, 'a')['current']
        trial = self.interrupt(self.second, 'b', first)
        self.engine.calls.clear()
        (self.root / 'a').unlink()
        del self.engine.images[self.second['image']]
        plan = self.run_action(self.first, action='plan-recover')
        self.assertEqual(plan, {'current': first, 'previous': 'none', 'changed': False,
                                'candidate': first, 'pending': activate.fingerprint(self.second)})
        self.assertFalse(self.engine.calls)
        result = self.run_action(self.first, action='recover', expected=first, expected_pending=plan['pending'])
        self.assertEqual(result, {'current': first, 'previous': 'none', 'changed': True})
        self.assertIn(('container', 'rm', '--force', trial['Id']), self.engine.calls)
        self.assertEqual(self.engine.starts[2:], [self.engine.starts[0]])
        self.assertFalse(any(call[0] == 'exec' for call in self.engine.calls))
        self.assertEqual(self.engine.existing_item['HostConfig']['RestartPolicy']['Name'], 'unless-stopped')
        self.engine.calls.clear()
        with self.assertRaisesRegex(activate.ActivationError, 'No pending'):
            self.run_action(self.first, action='plan-recover')
        with self.assertRaisesRegex(activate.ActivationError, 'No pending'):
            self.run_action(self.first, action='recover', expected=first, expected_pending=plan['pending'])
        self.assertFalse(self.engine.calls)

    def test_recover_initial_trial_only_removes_the_exact_uncommitted_container(self):
        trial = self.interrupt(self.first, 'a')
        pending = activate.fingerprint(self.first)
        self.engine.calls.clear()
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.second, action='plan-recover')
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.second, action='recover', expected_pending=pending)
        plan = self.run_action(self.first, action='plan-recover')
        self.assertEqual(plan, {'current': 'none', 'previous': 'none', 'changed': False,
                                'candidate': pending, 'pending': pending})
        self.assertFalse(self.engine.calls)
        image = trial['Image']
        trial['Image'] = 'sha256:' + 'f' * 64
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first, action='recover', expected_pending=pending)
        self.assertIs(self.engine.item, trial)
        trial['Image'] = image
        self.engine.images.clear()
        result = self.run_action(self.first, action='recover', expected_pending=pending)
        self.assertEqual(result, {'current': 'none', 'previous': 'none', 'changed': True})
        self.assertIsNone(self.engine.item)
        self.assertIn(('container', 'rm', '--force', trial['Id']), self.engine.calls)
        self.assertFalse(any(call[0] in ('compose', 'exec') for call in self.engine.calls))
        self.assertNotIn('pending', self.run_action(self.first, 'a', action='plan'))

    def test_recovery_binds_both_fingerprints_and_current_tuple_and_keeps_previous(self):
        first, second = self.upgrade()
        third = self.release('c', '3')
        trial = self.interrupt(third, 'c', second)
        pending = activate.fingerprint(third)
        self.engine.calls.clear()
        approval = {'action': 'recover', 'expected': second, 'expected_pending': pending}
        for target in (self.first, third, self.second | {'compose_sha256': 'f' * 64}):
            with self.subTest(target=target), self.assertRaises(activate.ActivationError):
                self.run_action(target, action='plan-recover')
            with self.subTest(target=target), self.assertRaises(activate.ActivationError):
                self.run_action(target, **approval)
        for change in ({'expected': first}, {'expected_pending': first}, {'expected_pending': None},
                       {'path': 'b'}, {'action': 'plan-recover'},
                       {'action': 'plan-recover', 'path': 'b', 'expected_pending': None}):
            with self.subTest(change=change), self.assertRaises(activate.ActivationError):
                self.run_action(self.second, **(approval | change))
        self.assertFalse(self.engine.calls)
        self.assertIs(self.engine.item, trial)
        result = self.run_action(self.second, **approval)
        self.assertEqual(result, {'current': second, 'previous': first, 'changed': True})
        self.assertEqual(self.run_action(self.first, action='plan'),
                         {'current': second, 'previous': first, 'candidate': first, 'changed': False})

    def test_interrupted_initial_trial_is_stopped_and_rechecked_despite_healthy_status(self):
        trial = self.interrupt(self.first, 'a')
        self.engine.calls.clear()
        plan = self.run_action(self.second, 'b', action='plan')
        self.assertEqual(plan, {'current': 'none', 'previous': 'none', 'changed': False,
                                'candidate': activate.fingerprint(self.second), 'pending': activate.fingerprint(self.first)})
        with self.assertRaisesRegex(activate.ActivationError, 'changed'):
            self.run_action(self.first, 'a', expected=plan['pending'])
        self.assertFalse(self.engine.calls)
        self.assertIs(self.engine.item, trial)

        result = self.run_action(self.first, 'a')
        self.assertEqual(result, {'current': plan['pending'], 'previous': 'none', 'changed': True})
        self.assertIn(('container', 'rm', '--force', trial['Id']), self.engine.calls)
        active = self.engine.existing_item
        self.assertNotEqual(active['Id'], trial['Id'])
        self.assertIn(('exec', active['Id'], '/gateway', 'ready', self.first['origin']), self.engine.calls)
        self.assertEqual(active['HostConfig']['RestartPolicy']['Name'], 'unless-stopped')
        self.assertNotIn('pending', self.run_action(self.first, 'a', action='plan'))

    def test_interrupted_upgrade_restores_current_before_authorized_rollback(self):
        first, second = self.upgrade()
        third = self.release('c', '3')
        self.interrupt(third, 'c', second)
        plan = self.run_action(self.first, action='plan')
        self.assertEqual((plan['current'], plan['previous'], plan['pending']), (second, first, activate.fingerprint(third)))
        result = self.run_action(self.first, action='rollback', expected=second)
        self.assertEqual(result, {'current': first, 'previous': second, 'changed': True})
        self.assertEqual(self.engine.starts[3:], [self.engine.starts[1], self.engine.starts[0]])
        self.assertEqual(self.engine.existing_item['HostConfig']['RestartPolicy']['Name'], 'unless-stopped')

    def test_interrupted_trial_does_not_authorize_removing_another_compose_project_file(self):
        trial = self.interrupt(self.first, 'a')
        trial['Config']['Labels']['com.docker.compose.project.config_files'] = '/different/compose.yaml'
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.second, 'b')
        self.assertIs(self.engine.item, trial)
        self.assertEqual(len(self.engine.starts), 1)
        self.assertEqual(self.run_action(self.second, 'b', action='plan')['pending'], activate.fingerprint(self.first))

    def test_wrong_image_is_never_removed_or_replaced_during_failure_or_retry(self):
        first = self.run_action(self.first, 'a')['current']
        self.engine.failure = 'wrong'
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.second, 'b', expected=first)
        trial = self.engine.existing_item
        self.assertEqual(trial['HostConfig']['RestartPolicy']['Name'], 'no')
        with self.assertRaises(activate.ActivationError):
            self.run_action(self.first, 'a', expected=first)
        self.assertIs(self.engine.item, trial)
        self.assertEqual(len(self.engine.starts), 2)
        self.assertNotIn(('container', 'rm', '--force', trial['Id']), self.engine.calls)
        self.assertEqual(self.run_action(self.first, 'a', action='plan')['pending'], activate.fingerprint(self.second))

    def test_power_cut_after_commit_does_not_revert_the_promoted_gateway(self):
        first = self.run_action(self.first, 'a')['current']
        second = activate.fingerprint(self.second)
        replace = Path.replace

        def cut_after_commit(source, target):
            result = replace(source, target)
            if target.name == 'state.json' and json.loads(target.read_bytes())['current'] == second:
                raise PowerCut
            return result

        with patch.object(Path, 'replace', cut_after_commit), self.assertRaises(PowerCut):
            self.run_action(self.second, 'b', expected=first)
        self.assertNotIn('pending', self.run_action(self.second, 'b', action='plan'))
        result = self.run_action(self.second, 'b', expected=second)
        self.assertEqual(result, {'current': second, 'previous': first, 'changed': False})
        self.assertEqual(len(self.engine.starts), 2)
        self.assertEqual(self.engine.existing_item['HostConfig']['RestartPolicy']['Name'], 'unless-stopped')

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

    def test_relay_mount_must_be_root_controlled_and_private_to_the_viewer(self):
        def inode(mode, uid=0, gid=0, links=1, size=10):
            return SimpleNamespace(st_mode=mode, st_uid=uid, st_gid=gid, st_nlink=links, st_size=size)

        packages = activate.ROOT / 'packages'
        clock = Path('/run/systemd/timesync')
        relay = Path('/run/display-ha')
        socket = relay / 'ha.sock'
        viewer_dir = inode(stat.S_IFDIR | 0o700, 10001)
        mounts = {
            packages: inode(stat.S_IFDIR | 0o755), packages / self.first['revision']: viewer_dir,
            activate.ROOT / 'state': viewer_dir, Path('/run/lan'): viewer_dir,
            activate.ROOT / 'token': inode(stat.S_IFREG | 0o400, 10001),
            clock.parent: inode(stat.S_IFDIR | 0o755), clock: inode(stat.S_IFDIR | 0o755),
            clock / 'synchronized': inode(stat.S_IFREG | 0o644, self.first['timesync_uid']),
            relay: inode(stat.S_IFDIR | 0o755), socket: inode(stat.S_IFSOCK | 0o600, 10001, 10001),
        }
        with patch.object(Path, 'lstat', lambda path: mounts[path]), \
                patch.object(LocalEngine, 'check_paths', activate.Docker.check_paths):
            for mode, gid in ((0o755, 0), (0o711, 0), (0o710, 10001)):
                with self.subTest(mode=mode, gid=gid):
                    mounts[relay] = inode(stat.S_IFDIR | mode, gid=gid)
                    self.assertEqual(self.engine.prepare(self.root / 'a', self.first), 'sha256:' + '1' * 64)
            for mode, gid in ((0o711, 0), (0o710, 10001)):
                mounts[clock] = inode(stat.S_IFDIR | mode, self.first['timesync_uid'], gid)
                self.assertEqual(self.engine.prepare(self.root / 'a', self.first), 'sha256:' + '1' * 64)
            self.engine.calls.clear()
            for mode, gid in ((0o700, 0), (0o710, 0), (0o701, 10001)):
                inaccessible = inode(stat.S_IFDIR | mode, self.first['timesync_uid'], gid)
                with patch.dict(mounts, {clock: inaccessible}), self.assertRaisesRegex(activate.ActivationError, 'clock'):
                    self.engine.prepare(self.root / 'a', self.first)
            for size in (0, 4098):
                bad_token = inode(stat.S_IFREG | 0o400, 10001, size=size)
                with patch.dict(mounts, {activate.ROOT / 'token': bad_token}), self.assertRaises(activate.ActivationError):
                    self.engine.prepare(self.root / 'a', self.first)
            for bad in (inode(stat.S_IFDIR | 0o755, 10001), inode(stat.S_IFDIR | 0o775), inode(stat.S_IFDIR | 0o757),
                        inode(stat.S_IFDIR | 0o750), inode(stat.S_IFDIR | 0o701, gid=10001),
                        inode(stat.S_IFDIR | 0o1755), inode(stat.S_IFLNK | 0o755)):
                with self.subTest(parent=bad), self.assertRaises(activate.ActivationError):
                    mounts[relay] = bad
                    self.engine.prepare(self.root / 'a', self.first)
            mounts[relay] = inode(stat.S_IFDIR | 0o755)
            for bad in (inode(stat.S_IFSOCK | 0o600, 0, 10001), inode(stat.S_IFSOCK | 0o600, 10001, 0),
                        inode(stat.S_IFSOCK | 0o600, 10001, 10001, links=2),
                        inode(stat.S_IFSOCK | 0o660, 10001, 10001), inode(stat.S_IFSOCK | 0o400, 10001, 10001),
                        inode(stat.S_IFLNK | 0o600, 10001, 10001), inode(stat.S_IFREG | 0o600, 10001, 10001)):
                with self.subTest(socket=bad), self.assertRaises(activate.ActivationError):
                    mounts[socket] = bad
                    self.engine.prepare(self.root / 'a', self.first)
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
                       {'origin': 'https://display.example.test:8443'}, {'origin': 'https://127.0.0.1'},
                       {'origin': 'https://display'}, {'origin': 'https://display.1test'},
                       {'timesync_uid': True}, {'timesync_uid': 10001}, {'revision': '../state'}, {'other': 'value'}]:
            with self.subTest(change=change), self.assertRaises(activate.ActivationError):
                self.run_action(self.first | change, 'a', action='plan')
