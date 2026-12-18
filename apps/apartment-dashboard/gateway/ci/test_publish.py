"""Offline registry policy checks; no Docker, network or credentials."""

import json
import tarfile
import tempfile
import unittest
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from gateway.ci.build import config_digest
from gateway.ci.publish import denied, package_id, verify_manifest


def digest(content):
    return 'sha256:' + sha256(content).hexdigest()


class PublicationPolicy(unittest.TestCase):
    def test_archive_identifies_exact_config_bytes_not_manifest_or_reencoded_json(self):
        config = {'os': 'linux', 'architecture': 'arm64', 'config': {
            'User': '10001:10001', 'Entrypoint': ['python', '-EsB', '-m', 'scripts.display_gateway']}}
        raw = json.dumps(config, indent=2).encode() + b'\n'
        blob = 'blobs/sha256/' + sha256(raw).hexdigest()
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'gateway.tar'
            for count in (1, 2):
                manifest = json.dumps([{'Config': blob}] * count).encode()
                with tarfile.open(path, 'w') as archive:
                    for name, data in (('manifest.json', manifest), (blob, raw)):
                        member = tarfile.TarInfo(name)
                        member.size = len(data)
                        archive.addfile(member, BytesIO(data))
                if count == 1:
                    self.assertEqual(config_digest(path), digest(raw))
                else:
                    with self.assertRaises(ValueError):
                        config_digest(path)

    def test_private_requires_correct_owner_and_mirror_link(self):
        repo = {'id': 1, 'owner': {'id': 2}}
        package = {'id': 3, 'name': 'apartment-gateway', 'package_type': 'container',
                   'visibility': 'private', 'owner': repo['owner'], 'repository': {'id': 1, 'private': True}}
        self.assertEqual(package_id(package, repo), 3)
        for change in ({'visibility': 'public'}, {'visibility': 'internal'}, {'repository': None},
                       {'owner': {'id': 5}}, {'repository': {'id': 1, 'private': False}},
                       {'repository': {'id': 4, 'private': True}}, {'name': 'other'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                package_id(package | change, repo)

    def test_anonymous_pull_needs_registry_denial_not_absence_or_rate_limit(self):
        refusal = b'{"errors":[{"code":"DENIED"}]}'
        self.assertTrue(denied(403, refusal))
        self.assertFalse(denied(200, b'{"tags":["bootstrap"]}'))
        self.assertFalse(denied(404, refusal))
        self.assertFalse(denied(429, refusal))
        self.assertFalse(denied(403, b'{"errors":[{"code":"TOOMANYREQUESTS"}]}'))

    def test_manifest_binds_pushed_bytes_and_scanned_image_not_index(self):
        image = digest(b'config')
        manifest = {'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.manifest.v1+json',
                    'config': {'digest': image}, 'layers': [{'digest': digest(b'layer')}]}
        raw = json.dumps(manifest).encode()
        verify_manifest(raw, digest(raw), image)
        with self.assertRaises(ValueError):
            verify_manifest(raw + b' ', digest(raw), image)
        with self.assertRaises(ValueError):
            verify_manifest(raw, digest(raw), digest(b'other config'))
        index = json.dumps({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.index.v1+json',
                            'manifests': [{'digest': digest(raw)}]}).encode()
        with self.assertRaises(ValueError):
            verify_manifest(index, digest(index), image)
