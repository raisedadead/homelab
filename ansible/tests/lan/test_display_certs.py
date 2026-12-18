"""Exercise durable publication against disposable keys and a private test CA, without Docker or DNS."""

import os
import ssl
import subprocess
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from roles.services.display_certs.files import certificates as tls


class Certificates(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        self.certs = root / 'certs'
        self.certs.mkdir()
        self.source = root / 'certificates'
        self.source.mkdir()
        self.hosts = tls.names('lan.example.test')
        self.enterContext(patch.multiple(tls, CERTS=self.certs, ISSUER=root, GROUP=os.getgid()))
        self.reload = self.enterContext(patch.object(tls, 'reload_edge'))
        self.ca = root / 'root.pem'
        self.signer = ec.generate_private_key(ec.SECP256R1())
        self.issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Disposable test CA')])
        now = datetime.now(UTC)
        self.base = (x509.CertificateBuilder().issuer_name(self.issuer)
                     .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=30)))
        anchor = (self.base.subject_name(self.issuer).serial_number(1).public_key(self.signer.public_key())
                  .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                  .sign(self.signer, hashes.SHA256()))
        self.ca.write_bytes(anchor.public_bytes(serialization.Encoding.PEM))
        self.issue('display', 2)
        self.issue('ha', 3)
        tls.deploy(self.hosts, self.ca)
        self.reload.reset_mock()

    def issue(self, label, serial, extra=None):
        host = self.hosts[label]
        key = ec.generate_private_key(ec.SECP256R1())
        names = [x509.DNSName(host)]
        if extra:
            names.append(x509.DNSName(extra))
        leaf = (self.base.subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)]))
                .serial_number(serial).public_key(key.public_key())
                .add_extension(x509.SubjectAlternativeName(names), critical=False)
                .sign(self.signer, hashes.SHA256()))
        (self.source / f'{host}.crt').write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
        (self.source / f'{host}.key').write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))

    def active(self):
        serials = []
        for label, host in self.hosts.items():
            directory = self.certs / label
            tls.validate(directory, host, self.ca)
            serials.append(x509.load_pem_x509_certificate((directory / 'tls.crt').read_bytes()).serial_number)
            self.assertEqual((directory / 'tls.key').stat().st_mode & 0o777, 0o640)
        return serials

    def test_rotation_and_no_reload_on_unchanged_input(self):
        self.assertEqual(self.active(), [2, 3])
        self.issue('ha', 4)
        tls.deploy(self.hosts, self.ca)
        tls.deploy(self.hosts, self.ca)
        self.assertEqual(self.active(), [2, 4])
        self.reload.assert_called_once()

    def test_extra_san_and_mismatched_key_never_publish_either_candidate(self):
        self.issue('display', 4)
        self.issue('ha', 5, '*.lan.example.test')
        with self.assertRaises(ValueError):
            tls.deploy(self.hosts, self.ca)
        self.issue('ha', 6)
        (self.source / 'ha.lan.example.test.key').write_bytes((self.certs / 'ha/tls.key').read_bytes())
        with self.assertRaises(ssl.SSLError):
            tls.deploy(self.hosts, self.ca)
        self.reload.assert_not_called()
        self.assertEqual(self.active(), [2, 3])

    def test_untrusted_and_near_expiry_replacements_keep_healthy_pair(self):
        now = datetime.now(UTC)
        self.base = (x509.CertificateBuilder().issuer_name(self.issuer)
                     .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=3)))
        self.issue('display', 4)
        with self.assertRaises(subprocess.CalledProcessError):
            tls.deploy(self.hosts, self.ca)
        self.assertEqual(self.active(), [2, 3])
        self.signer = ec.generate_private_key(ec.SECP256R1())
        self.base = (x509.CertificateBuilder().issuer_name(self.issuer)
                     .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=30)))
        self.issue('display', 4)
        with self.assertRaises(subprocess.CalledProcessError):
            tls.deploy(self.hosts, self.ca)
        self.assertEqual(self.active(), [2, 3])
        self.reload.assert_not_called()

    def test_reload_timeout_restores_previous_files_and_retries_on_next_timer(self):
        self.issue('display', 4)
        self.reload.side_effect = [subprocess.TimeoutExpired('reload', 30), None]
        with self.assertRaises(subprocess.TimeoutExpired):
            tls.deploy(self.hosts, self.ca)
        self.assertEqual(self.active(), [2, 3])
        self.reload.side_effect = None
        tls.deploy(self.hosts, self.ca)
        self.assertEqual(self.active(), [4, 3])

    def test_interrupted_promotion_recovers_before_reading_bad_replacement(self):
        self.issue('ha', 4)
        self.reload.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            tls.deploy(self.hosts, self.ca)
        self.reload.side_effect = None
        self.issue('ha', 5, 'unrelated.example.test')
        with self.assertRaises(ValueError):
            tls.deploy(self.hosts, self.ca)
        self.assertEqual(self.active(), [2, 3])
