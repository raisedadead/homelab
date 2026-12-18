"""Check archive identity without a local Docker daemon."""

import json
import tarfile
import tempfile
import unittest
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from gateway.ci.build import config_digest


class CandidateArchive(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'gateway.tar'
        self.runtime = {
            'User': '10001:10001', 'Entrypoint': ['/gateway'],
            'Labels': {'org.opencontainers.image.version': '0.1.0',
                       'org.opencontainers.image.source': 'https://github.com/raisedadead/homelab'},
        }

    def archive(self, *, count=1, arch='arm64', layers=1, runtime: dict | None = None):
        config = {'os': 'linux', 'architecture': arch, 'config': self.runtime if runtime is None else runtime}
        raw = json.dumps(config, indent=2).encode() + b'\n'
        digest = sha256(raw).hexdigest()
        blob = 'blobs/sha256/' + digest
        manifest = json.dumps([{'Config': blob, 'Layers': ['layer.tar'] * layers}] * count).encode()
        with tarfile.open(self.path, 'w') as archive:
            for name, data in (('manifest.json', manifest), (blob, raw)):
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, BytesIO(data))
        return 'sha256:' + digest

    def test_archive_identifies_exact_config_bytes_not_manifest_or_reencoded_json(self):
        digest = self.archive()
        self.assertEqual(config_digest(self.path, '0.1.0'), digest)

    def test_rejects_wrong_platform_extra_layers_or_multiple_images(self):
        for arch, layers, count in (('amd64', 1, 1), ('arm64', 2, 1), ('arm64', 1, 2)):
            self.archive(arch=arch, layers=layers, count=count)
            with self.subTest(arch=arch, layers=layers, count=count), self.assertRaises(ValueError):
                config_digest(self.path, '0.1.0')

    def test_rejects_changed_command_or_root_runtime(self):
        for key, value in (('Entrypoint', ['/bin/sh']), ('Cmd', ['serve']), ('User', '0:0')):
            self.archive(runtime={**self.runtime, key: value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                config_digest(self.path, '0.1.0')

    def test_local_build_cannot_stand_in_for_reviewed_commit(self):
        self.archive()
        with self.assertRaises(ValueError):
            config_digest(self.path, '0.1.0', source='a' * 40)
        self.runtime['Labels']['org.opencontainers.image.revision'] = 'a' * 40
        digest = self.archive()
        self.assertEqual(config_digest(self.path, '0.1.0', source='a' * 40), digest)
        for version, source in (('0.2.0', 'a' * 40), ('0.1.0', 'b' * 40), ('0.1.0', None)):
            with self.subTest(version=version, source=source), self.assertRaises(ValueError):
                config_digest(self.path, version, source=source)
