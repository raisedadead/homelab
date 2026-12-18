import hashlib
import io
import json
import subprocess
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from roles.apps.display_gateway import verify

SHA = 'a' * 40
PUBLISHER = 'test-owner/private-mirror'
DIGEST = hashlib.sha256(b'manifest').hexdigest()
IMAGE = 'ghcr.io/test-owner/apartment-gateway@sha256:' + DIGEST
BUILD = {'source': SHA, 'image': IMAGE, 'publisher': PUBLISHER, 'run': 123, 'signed': False}
SBOM = b'{"spdxVersion":"SPDX-2.3","packages":[{"name":"python"}]}'


class Evidence(unittest.TestCase):
    def setUp(self):
        self.branch = {'protected': True, 'commit': {'sha': SHA}}
        repo = {'full_name': PUBLISHER, 'private': True}
        self.workflow = {
            'id': 123,
            'run_attempt': 1,
            'event': 'workflow_dispatch',
            'path': verify.WORKFLOW,
            'head_branch': 'main',
            'head_sha': SHA,
            'status': 'completed',
            'conclusion': 'success',
            'repository': repo,
            'head_repository': repo,
        }
        self.artifact = {
            'id': 456,
            'name': 'gateway-evidence',
            'expired': False,
            'workflow_run': {'id': 123, 'head_sha': SHA},
        }
        self.bundle()

    def bundle(self, sbom=SBOM, **updates):
        data = {'source': SHA, 'image': IMAGE, 'version': '1.2.3', 'sbom_sha256': hashlib.sha256(SBOM).hexdigest()}
        self.release = json.dumps(data | updates).encode()
        stream = io.BytesIO()
        with ZipFile(stream, 'w') as z:
            z.writestr('release.json', self.release)
            z.writestr('sbom.spdx.json', sbom)
        self.archive = stream.getvalue()
        self.artifact.update(
            digest='sha256:' + hashlib.sha256(self.archive).hexdigest(), size_in_bytes=len(self.archive)
        )

    def api(self, path, download=False):
        if download:
            self.assertEqual(path, 'actions/artifacts/456/zip')
            return self.archive
        return json.dumps(
            {
                'branches/main': self.branch,
                'actions/runs/123': self.workflow,
                'actions/runs/123/artifacts?name=gateway-evidence': {'total_count': 1, 'artifacts': [self.artifact]},
            }[path]
        ).encode()

    def test_only_successful_pinned_private_build(self):
        self.assertEqual(verify.provenance(BUILD, self.api), self.release)
        for change in [
            {'repository': {'full_name': PUBLISHER, 'private': False}},
            {'head_repository': {'full_name': 'other/fork', 'private': True}},
            {'event': 'pull_request'},
            {'path': 'another.yml'},
            {'head_branch': 'topic'},
            {'run_attempt': 2},
            {'head_sha': 'b' * 40},
            {'conclusion': 'failure'},
        ]:
            with self.subTest(change=change), patch.dict(self.workflow, change), self.assertRaises(ValueError):
                verify.provenance(BUILD, self.api)
        for change in [{'protected': False}, {'commit': {'sha': 'b' * 40}}]:
            with patch.dict(self.branch, change), self.assertRaises(ValueError):
                verify.provenance(BUILD, self.api)

    def test_hashed_zip_is_not_enough(self):
        for change in [
            {'digest': 'sha256:' + '0' * 64},
            {'expired': True},
            {'workflow_run': {'id': 789, 'head_sha': SHA}},
        ]:
            with patch.dict(self.artifact, change), self.assertRaises(ValueError):
                verify.provenance(BUILD, self.api)
        for change in [{'image': IMAGE + '1'}, {'source': 'b' * 40}, {'sbom': SBOM + b' '}, {'version': 'latest'}]:
            self.bundle(**change)
            with self.assertRaises(ValueError):
                verify.provenance(BUILD, self.api)

    def test_no_credential_reads_for_untrusted_names(self):
        with patch.object(verify, 'secret', side_effect=AssertionError):
            for update in [
                {'publisher': '../other'},
                {'publisher': 'someone/other'},
                {'run': True},
                {'image': IMAGE.replace('ghcr.io', 'ghcr-io')},
                {'signed': 'false'},
            ]:
                with self.assertRaises(ValueError):
                    verify.verify(BUILD | update)

    def test_required_signature_cannot_downgrade_to_unsigned(self):
        with (
            patch.object(verify, 'secret', return_value='fictional'),
            patch.object(verify, 'provenance', return_value=self.release),
            patch.object(subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'gh')),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            verify.verify(BUILD | {'signed': True})

    def test_only_pull_bearer_and_verified_digest_reach_the_host(self):
        def registry(host, path, auth):
            self.assertEqual(host, 'ghcr.io')
            if path.startswith('/token?'):
                self.assertEqual(
                    parse_qs(urlsplit(path).query)['scope'], ['repository:test-owner/apartment-gateway:pull']
                )
                return b'{"token":"scoped"}'
            self.assertEqual(auth, 'Bearer scoped')
            return b'manifest'

        with patch.object(verify, 'secret', return_value='fictional'), patch.object(verify, 'get', registry):
            self.assertEqual(verify.pull_token(IMAGE), 'scoped')
            with self.assertRaises(ValueError):
                verify.pull_token(IMAGE.replace(DIGEST, '0' * 64))

    def test_artifact_redirect_strips_authorization_and_blocks_foreign_hosts(self):
        with patch.object(verify, 'HTTPSConnection') as connection:
            first = connection.return_value.getresponse.return_value
            first.status = 302
            first.getheader.return_value = 'https://attacker.test/archive'
            with self.assertRaises(ValueError):
                verify.get('api.github.com', '/download', 'Bearer fictional', download=True)
            first.getheader.return_value = 'https://example.blob.core.windows.net/archive?sig=one-use'
            with self.assertRaises(ValueError):  # a second redirect must fail
                verify.get('api.github.com', '/download', 'Bearer fictional', download=True)
            self.assertNotIn('Authorization', connection.return_value.request.call_args.kwargs['headers'])
