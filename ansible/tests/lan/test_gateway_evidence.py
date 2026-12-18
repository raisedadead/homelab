"""Exercise the controller's attestation policy without network or login access."""

import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from roles.apps.display_gateway import verify

SHA = 'a' * 40
PACKAGE = 'ghcr.io/raisedadead/apartment-gateway'
DIGEST = 'b' * 64
IMAGE = PACKAGE + '@sha256:' + DIGEST
BUILD = {'image': IMAGE, 'source': SHA}


def _result(package=PACKAGE, digest=DIGEST):
    subject = {'name': package, 'digest': {'sha256': digest}}
    return json.dumps([{'verificationResult': {'statement': {'subject': [subject]}}}]).encode()


class Evidence(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            'HOME': home, 'DOCKER_CONFIG': home, 'REGISTRY_AUTH_FILE': home, 'GH_HOST': 'other.example.test',
            'GH_TOKEN': 'fixture', 'GITHUB_TOKEN': 'fixture', 'DOCKER_AUTH_CONFIG': 'fixture',
        }, clear=True))
        self.gh = Mock(return_value='/fixture/gh')
        self.check_output = Mock(return_value=_result())
        self.enterContext(patch.object(verify.shutil, 'which', new=self.gh))
        self.enterContext(patch.object(subprocess, 'check_output', new=self.check_output))

    def _invoke(self, payload, failure=None):
        out, err = StringIO(), StringIO()
        with patch.object(sys, 'stdin', StringIO(payload)), redirect_stdout(out), redirect_stderr(err):
            if failure:
                with self.assertRaises(SystemExit) as rejected:
                    verify.main()
                self.assertIn(failure, str(rejected.exception))
                self.assertNotIn('fixture', str(rejected.exception))
            else:
                verify.main()
        self.assertEqual(out.getvalue(), '')
        self.assertEqual(err.getvalue(), '')

    def test_approved_image_and_commit_require_the_same_hosted_workflow_revision(self):
        def check(command, *, env, cwd, stdin, stderr, timeout):
            self.assertEqual(command, [
                '/fixture/gh', 'attestation', 'verify', 'oci://' + IMAGE, '--hostname', 'github.com',
                '--repo', 'raisedadead/homelab', '--source-digest', SHA, '--source-ref', 'refs/heads/main',
                '--signer-workflow', 'raisedadead/homelab/.github/workflows/gateway-release.yml',
                '--signer-digest', SHA, '--deny-self-hosted-runners', '--format', 'json',
            ])
            self.assertEqual(env['GH_CONFIG_DIR'], str(Path.home() / '.config/gh'))
            self.assertNotEqual(env['HOME'], os.environ['HOME'])
            self.assertEqual(cwd, env['HOME'])
            self.assertEqual(Path(env['DOCKER_CONFIG']), Path(cwd) / '.docker')
            self.assertFalse(any(Path(env['DOCKER_CONFIG']).iterdir()))
            self.assertFalse(set(env) & {'GH_TOKEN', 'GITHUB_TOKEN', 'GH_HOST', 'REGISTRY_AUTH_FILE', 'DOCKER_AUTH_CONFIG'})
            self.assertEqual(env['PATH'], '/usr/bin:/bin')
            self.assertEqual(stdin, subprocess.DEVNULL)
            self.assertEqual(stderr, subprocess.DEVNULL)
            self.assertGreater(timeout, 0)
            return _result()

        self.check_output.side_effect = check
        self._invoke(json.dumps(BUILD))
        self.check_output.assert_called_once()
        self.assertFalse(Path(self.check_output.call_args_list[-1].kwargs['cwd']).exists())

    def test_bad_selection_is_rejected_before_invoking_gh(self):
        for invalid in [None, [], {'image': IMAGE}, BUILD | {'source': None}, BUILD | {'source': SHA.upper()},
                        BUILD | {'source': SHA + '\n'}, BUILD | {'release_sha256': DIGEST},
                        BUILD | {'image': IMAGE.replace('raisedadead', 'other')},
                        BUILD | {'image': IMAGE.replace('gateway', 'gateway-copy')},
                        BUILD | {'image': IMAGE[:-1]}, BUILD | {'image': IMAGE + '\n'},
                        BUILD | {'image': PACKAGE + ':latest'}, BUILD | {'image': IMAGE.replace(DIGEST, DIGEST.upper())}]:
            with self.subTest(invalid=invalid):
                self._invoke(json.dumps(invalid), 'pinned gateway image')
        self._invoke('{"image":"other",' + json.dumps(BUILD)[1:], 'pinned gateway image')
        self.check_output.assert_not_called()

    def test_no_attestation_or_wrong_subject_blocks_staging(self):
        for result in [b'[]', b'not json', b'[{}]', _result(package='ghcr.io/other/apartment-gateway'),
                       _result(digest='0' * 64)]:
            self.check_output.return_value = result
            self._invoke(json.dumps(BUILD), 'attestation verification failed')

    def test_cli_missing_denied_or_timed_out_fails_closed(self):
        self.gh.return_value = None
        self._invoke(json.dumps(BUILD), 'GitHub CLI')
        self.check_output.assert_not_called()
        self.gh.return_value = '/fixture/gh'
        for error in [subprocess.CalledProcessError(1, 'gh', output=_result(), stderr=b'fixture'),
                      subprocess.TimeoutExpired('gh', 120), PermissionError('fixture')]:
            self.check_output.side_effect = error
            self._invoke(json.dumps(BUILD), 'attestation verification failed')
            self.assertFalse(Path(self.check_output.call_args_list[-1].kwargs['cwd']).exists())
