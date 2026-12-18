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
    def test_archive_identifies_exact_config_bytes_not_manifest_or_reencoded_json(self):
        config = {'os': 'linux', 'architecture': 'arm64', 'config': {
            'User': '10001:10001', 'Entrypoint': ['python', '-EsB', '-m', 'scripts.display_gateway']}}
        raw = json.dumps(config, indent=2).encode() + b'\n'
        digest = sha256(raw).hexdigest()
        blob = 'blobs/sha256/' + digest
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
                    self.assertEqual(config_digest(path), 'sha256:' + digest)
                else:
                    with self.assertRaises(ValueError):
                        config_digest(path)
