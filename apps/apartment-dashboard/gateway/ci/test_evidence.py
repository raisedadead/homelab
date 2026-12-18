"""Exercise OpenSSH signing with a disposable home, key and isolated agent."""

import json
import os
import re
import subprocess
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from gateway.ci.evidence import sign_release, trusted_key, verify_evidence

SOURCE = 'a' * 40
IMAGE = 'ghcr.io/test-owner/apartment-gateway@sha256:' + 'b' * 64
SBOM = b'{"spdxVersion":"SPDX-2.3","packages":[{"name":"websockets","versionInfo":"15.0.1"}]}\n'


def run(*command):
    return subprocess.check_output(command, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True, timeout=15)


class OperatorEvidence(unittest.TestCase):
    def setUp(self):
        # Keep even the socket path short enough for macOS. Never inherit an
        # agent, keychain settings, askpass program or real home directory.
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/tmp')))
        self.enterContext(patch.dict(os.environ, {'HOME': str(self.home), 'PATH': '/usr/bin:/bin',
                                                  'SSH_ASKPASS_REQUIRE': 'never'}, clear=True))
        self.private = self.home / 'throwaway'
        run('ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'fictional', '-f', self.private)
        self.pin = self.home / '.config/homelab/gateway-signing.pub'
        self.pin.parent.mkdir(parents=True, mode=0o700)
        self.pin.parent.parent.chmod(0o755)
        self.private.with_suffix('.pub').rename(self.pin)
        self.pin.chmod(0o644)

    def test_sign_with_agent_then_verify_without_it(self):
        directory = self.home / 'evidence'
        directory.mkdir(mode=0o700)
        (directory / 'sbom.spdx.json').write_bytes(SBOM)
        socket = str(self.home / 'agent.sock')
        output = run('ssh-agent', '-s', '-a', socket)
        match = re.search(rb'^SSH_AGENT_PID=([0-9]+);', output, re.MULTILINE)
        if not match:
            self.fail('Disposable agent did not report a PID')
        with patch.dict(os.environ, SSH_AUTH_SOCK=socket, SSH_AGENT_PID=match[1].decode()):
            try:
                run('ssh-add', self.private)
                self.private.unlink()
                build = sign_release(directory, SOURCE, '1.2.3', IMAGE)
            finally:
                run('ssh-agent', '-k')

        raw = (directory / 'release.json').read_bytes()
        self.assertEqual(json.loads(raw), {'source': SOURCE, 'version': '1.2.3', 'image': IMAGE,
                                          'sbom_sha256': sha256(SBOM).hexdigest()})
        self.assertEqual(build, {'source': SOURCE, 'image': IMAGE, 'release_sha256': sha256(raw).hexdigest()})
        verify_evidence(build, directory)
        # Re-approving a different byte representation cannot reuse this signature.
        (directory / 'release.json').write_bytes(raw + b'\n')
        with self.assertRaises(ValueError):
            verify_evidence(build | {'release_sha256': sha256(raw + b'\n').hexdigest()}, directory)

    def test_operator_pin_must_be_one_public_key_in_a_protected_location(self):
        self.assertEqual(trusted_key(), self.pin)
        for target in (self.pin, self.pin.parent, self.pin.parent.parent):
            mode = target.stat().st_mode & 0o777
            target.chmod(mode | 0o020)
            with self.assertRaises(ValueError):
                trusted_key()
            target.chmod(mode)
        public = self.pin.read_bytes()
        self.pin.write_bytes(public + public)
        with self.assertRaises(ValueError):
            trusted_key()
        self.pin.unlink()
        untrusted = self.home / 'bundled.pub'
        untrusted.write_bytes(public)
        self.pin.symlink_to(untrusted)
        with self.assertRaises(ValueError):
            trusted_key()
