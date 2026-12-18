"""Exercise the controller with disposable signing keys and an offline registry."""

import base64
import hashlib
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from roles.apps.display_gateway import verify

SHA = 'a' * 40
MANIFEST = b'{"schemaVersion":2,"mediaType":"application/vnd.oci.image.manifest.v1+json"}'
DIGEST = 'sha256:' + hashlib.sha256(MANIFEST).hexdigest()
IMAGE = 'ghcr.io/test-owner/apartment-gateway@' + DIGEST
SBOM = b'{"spdxVersion":"SPDX-2.3","packages":[{"name":"websockets","versionInfo":"15.0.1"}]}'
DENIAL = (403, b'{"errors":[{"code":"DENIED"}]}')


class Evidence(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {'HOME': str(home), 'PATH': os.environ['PATH']}, clear=True))
        config = home / '.config'
        config.mkdir(mode=0o700)
        (config / 'homelab').mkdir(mode=0o700)
        self.trust = config / 'homelab/gateway-signing.pub'
        key = home / 'signer'
        self._generate(key)
        key.with_suffix('.pub').rename(self.trust)
        self.directory = home / 'evidence'
        self.directory.mkdir(mode=0o700)
        self.release = self.directory / 'release.json'
        self.sbom = self.directory / 'sbom.spdx.json'
        self.sbom.write_bytes(SBOM)
        raw = json.dumps({'source': SHA, 'image': IMAGE, 'version': '1.2.3',
                          'sbom_sha256': hashlib.sha256(SBOM).hexdigest()}, sort_keys=True).encode()
        self.release.write_bytes(raw)
        subprocess.run(['ssh-keygen', '-Y', 'sign', '-n', 'homelab-gateway', '-f', key, self.release],
                       check=True, stdin=subprocess.DEVNULL, capture_output=True)
        self.build = {'source': SHA, 'image': IMAGE, 'release_sha256': hashlib.sha256(raw).hexdigest()}
        self.request = {'build': self.build, 'evidence_dir': str(self.directory)}

        credentials = {'username': 'reader', 'credential': 'fictional'}
        self.secret = self.enterContext(patch.object(verify, 'secret', side_effect=credentials.__getitem__))
        self.get = self.enterContext(patch.object(verify.publish, 'get', side_effect=self._registry))
        self.owner = {'login': 'test-owner', 'type': 'User', 'id': 1}
        self.package = {'owner': self.owner, 'id': 2, 'name': 'apartment-gateway', 'package_type': 'container',
                        'visibility': 'private', 'repository': None}
        self.manifest = MANIFEST
        self.anonymous = DENIAL

    @staticmethod
    def _generate(key):
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'offline', '-f', key],
                       check=True, stdin=subprocess.DEVNULL, capture_output=True)

    def _registry(self, host, path, authorization=None, accept='application/json'):
        if host == 'api.github.com':
            self.assertEqual(authorization, 'Bearer fictional')
            if path == '/users/test-owner':
                return 200, json.dumps(self.owner).encode()
            self.assertEqual(path, '/users/test-owner/packages/container/apartment-gateway')
            return 200, json.dumps(self.package).encode()
        self.assertEqual(host, 'ghcr.io')
        if path.startswith('/token?'):
            self.assertEqual(parse_qs(urlsplit(path).query), {
                'service': ['ghcr.io'], 'scope': ['repository:test-owner/apartment-gateway:pull']})
            if not authorization:
                return 200, b'{"token":"anonymous"}'
            self.assertEqual(authorization, 'Basic ' + base64.b64encode(b'reader:fictional').decode())
            return 200, b'{"token":"scoped"}'
        self.assertEqual(path, '/v2/test-owner/apartment-gateway/manifests/' + DIGEST)
        if authorization == 'Bearer anonymous':
            return self.anonymous
        self.assertEqual(authorization, 'Bearer scoped')
        return 200, self.manifest

    def _reject(self, payload=None, *, before_access=True):
        out, err = StringIO(), StringIO()
        with (patch.object(sys, 'stdin', StringIO(payload or json.dumps(self.request))),
              redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as failure):
            verify.main()
        self.assertEqual(failure.exception.code, 'Release evidence or registry authorization failed')
        self.assertEqual(out.getvalue(), '')
        self.assertEqual(err.getvalue(), '')
        if before_access:
            self.secret.assert_not_called()
            self.get.assert_not_called()

    def test_only_pull_bearer_and_verified_digest_reach_the_host(self):
        out, err = StringIO(), StringIO()
        with (patch.object(sys, 'stdin', StringIO(json.dumps(self.request))),
              redirect_stdout(out), redirect_stderr(err)):
            verify.main()
        self.assertEqual(json.loads(out.getvalue()), {'image': IMAGE, 'token': 'scoped'})
        self.assertEqual(err.getvalue(), '')

    def test_only_exact_local_request_and_pinned_build(self):
        for update in [
            {'source': 'b' * 40}, {'release_sha256': '0' * 64}, {'signed': False},
            {'image': IMAGE.replace('test-owner', 'other')}, {'image': IMAGE.replace(DIGEST, 'sha256:' + '0' * 64)},
        ]:
            with self.subTest(update=update), patch.dict(self.build, update):
                self._reject()
        for invalid in [self.build, self.request | {'evidence_dir': 'relative'},
                        self.request | {'key': str(self.trust)}, self.request | {'build': {'image': IMAGE}}]:
            self._reject(json.dumps(invalid))
        self._reject('{"build":{},' + json.dumps(self.request)[1:])

    def test_repinning_edited_bytes_cannot_replace_a_signature(self):
        modified = self.release.read_bytes() + b'\n'
        self.release.write_bytes(modified)
        self.build['release_sha256'] = hashlib.sha256(modified).hexdigest()
        self._reject()

    def test_missing_or_untrusted_signature_never_falls_back_to_bundle_key(self):
        self.trust.rename(self.directory / self.trust.name)
        self._reject()
        self._generate(self.trust.with_suffix(''))
        self._reject()
        (self.directory / self.trust.name).replace(self.trust)
        (self.directory / 'release.json.sig').unlink()
        self._reject()

    def test_missing_or_altered_inventory_blocks_credential_access(self):
        self.sbom.write_bytes(SBOM + b' ')
        self._reject()
        self.sbom.unlink()
        self._reject()

    def test_public_linked_or_wrong_owner_package_never_reaches_stage(self):
        for update in [{'visibility': 'public'}, {'repository': {'id': 3, 'private': True}},
                       {'owner': self.owner | {'login': 'other', 'id': 4}}]:
            with self.subTest(update=update), patch.dict(self.package, update):
                self._reject(before_access=False)

    def test_anonymous_denial_and_authenticated_digest_are_both_required(self):
        for response in [(200, MANIFEST), (404, DENIAL[1]), (403, b'{"errors":[{"code":"TOOMANYREQUESTS"}]}')]:
            self.anonymous = response
            self._reject(before_access=False)
        self.anonymous = DENIAL
        self.manifest = MANIFEST + b' '
        self._reject(before_access=False)
