"""Local release policy without Git, Docker, Trivy, signing or registry access."""

import io
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from gateway.ci import release

SOURCE = 'a' * 40
IMAGE = 'sha256:' + 'b' * 64
CONFIG = 'sha256:' + 'c' * 64
REMOTE = 'ghcr.io/example/apartment-gateway@sha256:' + 'd' * 64
DOCKER = ['docker', '--host', 'unix:///example.sock']


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'PATH': '/example', 'SSH_AUTH_SOCK': '/example.sock',
                                                  'GH_TOKEN': 'private', 'OP_SESSION': 'private'}, clear=True))
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.wheel = self.work / 'wheel.whl'
        self.wheel.touch()
        self.output = self.work / 'evidence'
        self.args = ['1.2.3', str(self.wheel), '--source', SOURCE, '--owner', 'example', '--output', str(self.output)]
        self.command = self.enterContext(patch.object(subprocess, 'check_output'))
        self.push = self.enterContext(patch.object(release.publish, 'publish', return_value=REMOTE))
        self.scan = self.enterContext(patch.object(release.scan, 'scan'))
        self.check = self.enterContext(patch.object(release.evidence, 'check_sbom', return_value='e' * 64))
        self.sign = self.enterContext(patch.object(release.evidence, 'sign_release'))
        self.key = self.enterContext(patch.object(release.evidence, 'trusted_key'))

    def reject(self, args):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            release.main(args)
        self.assertEqual(caught.exception.code, 2)
        self.push.assert_not_called()
        self.sign.assert_not_called()

    def test_reject_before_source_access(self):
        link = self.work / 'link'
        link.symlink_to(self.work)
        for index, value in [(0, '1.2.3rc1'), (1, 'wheel.whl'), (3, SOURCE.upper()), (3, SOURCE[:12]),
                             (5, 'some/owner'), (5, '-owner'), (5, 'a--b'), (7, 'relative'),
                             (7, str(link / 'out')), (7, str(release.APP / 'out')), (7, str(self.wheel))]:
            with self.subTest(index=index, value=value):
                args = self.args.copy()
                args[index] = value
                self.reject([*args, '--publish'])
        self.reject([*self.args, '--pub'])
        with patch.dict(os.environ, GITHUB_ACTIONS='true'):
            self.reject(self.args)
        self.command.assert_not_called()
        self.key.assert_not_called()

    def test_unapproved_or_dirty_sources_never_build(self):
        for responses in ([b'0' * 40], [SOURCE.encode(), b'M  gateway/ci/release.py']):
            self.command.side_effect = responses
            self.reject([*self.args, '--publish'])
        self.assertFalse(self.output.exists())
        self.key.assert_not_called()

    def test_refuse_archive_link(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w') as archive:
            link = tarfile.TarInfo('gateway/ci/build.py')
            link.type = tarfile.SYMTYPE
            link.linkname = str(self.wheel)
            archive.addfile(link)
        self.command.side_effect = [SOURCE.encode(), b'', data.getvalue()]
        self.reject(self.args)
        self.assertFalse(self.output.exists())

    def test_scan_exact_build_with_no_publication_or_inherited_credentials(self):
        self.enterContext(patch.object(release, '_checkout'))

        def discover(command, *, cwd, env, **kwargs):
            self.assertFalse({'GH_TOKEN', 'OP_SESSION', 'SSH_AUTH_SOCK'} & env.keys())
            self.assertNotEqual(cwd, release.APP)
            return json.dumps(DOCKER)

        def run(command, *, cwd, env, **kwargs):
            self.assertFalse({'GH_TOKEN', 'OP_SESSION', 'SSH_AUTH_SOCK'} & env.keys())
            self.assertNotEqual(cwd, release.APP)
            self.assertEqual(env['DOCKER_HOST'], DOCKER[-1])
            self.assertTrue(Path(env['DOCKER_CONFIG']).is_relative_to(cwd.parent))
            archive = command[command.index('--archive') + 1]
            archive.write_bytes(b'candidate')
            result = command[command.index('--result') + 1]
            with result.open('x') as stream:
                json.dump({'version': '1.2.3', 'image': IMAGE, 'config': CONFIG}, stream)
            return subprocess.CompletedProcess(command, 0, stdout=b'Docker progress, not JSON')

        def scan(archive, sbom):
            self.assertEqual(archive.read_bytes(), b'candidate')
            self.assertEqual(sbom, self.output / 'sbom.spdx.json')

        self.command.side_effect = discover
        self.enterContext(patch.object(subprocess, 'run', side_effect=run))
        self.scan.side_effect = scan
        with redirect_stdout(io.StringIO()) as out:
            release.main(self.args)
        self.assertEqual(json.loads(out.getvalue()), {'image': IMAGE, 'config': CONFIG, 'sbom_sha256': 'e' * 64})
        self.scan.assert_called_once()
        self.key.assert_not_called()
        self.push.assert_not_called()
        self.sign.assert_not_called()

    def test_failed_policy_blocks_publication(self):
        self.enterContext(patch.object(release, '_checkout'))
        self.enterContext(patch.object(Path, 'is_socket', return_value=True))
        build = self.enterContext(patch.object(release, '_build', return_value=(DOCKER, IMAGE, CONFIG)))
        self.key.side_effect = ValueError('untrusted')
        self.reject([*self.args, '--publish'])
        build.assert_not_called()
        self.key.side_effect = None
        self.check.side_effect = ValueError('bad SPDX')
        self.reject([*self.args, '--publish'])
        self.scan.assert_called_once()

    def test_replaced_inventory_after_push_is_not_signed(self):
        self.enterContext(patch.object(release, '_checkout'))
        self.enterContext(patch.object(Path, 'is_socket', return_value=True))
        self.enterContext(patch.object(release, '_build', return_value=(DOCKER, IMAGE, CONFIG)))
        self.check.side_effect = ['e' * 64, 'f' * 64]
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            release.main([*self.args, '--publish'])
        self.push.assert_called_once()
        self.sign.assert_not_called()

    def test_publish_one_scanned_image_and_sign_remote_digest(self):
        self.enterContext(patch.object(release, '_checkout'))
        self.enterContext(patch.object(Path, 'is_socket', return_value=True))
        build = self.enterContext(patch.object(release, '_build', return_value=(DOCKER, IMAGE, CONFIG)))
        self.sign.return_value = {'image': REMOTE, 'source': SOURCE, 'release_sha256': 'f' * 64}
        with redirect_stdout(io.StringIO()) as out:
            release.main([*self.args, '--publish'])
        build.assert_called_once()
        self.scan.assert_called_once_with(build.call_args.args[-1], self.output / 'sbom.spdx.json')
        self.push.assert_called_once_with('example', SOURCE, IMAGE, CONFIG, DOCKER)
        self.sign.assert_called_once_with(self.output, SOURCE, '1.2.3', REMOTE)
        self.assertEqual(json.loads(out.getvalue()), {'gateway_build': self.sign.return_value,
                                                      'gateway_evidence_dir': str(self.output)})
