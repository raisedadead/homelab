"""Run with ansible/.venv/bin/python ansible/tests/lan/edge.py RENDERED_FIXTURE_DIR."""

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from challenge import authorize
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def issue(lab, name='*.lan.example.test'):
    now = datetime.now(UTC)
    ca = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Disposable edge test CA')])
    signer = ec.generate_private_key(ec.SECP256R1())
    base = x509.CertificateBuilder().issuer_name(ca).not_valid_before(now - timedelta(minutes=1))
    root = (base.subject_name(ca).serial_number(1).public_key(signer.public_key())
            .not_valid_after(now + timedelta(hours=3))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(signer.public_key()), critical=False)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False,
                                         key_encipherment=False, data_encipherment=False, key_agreement=False,
                                         key_cert_sign=True, crl_sign=True, encipher_only=False,
                                         decipher_only=False), critical=True)
            .sign(signer, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    (lab / 'ca.crt').write_bytes(root.public_bytes(pem))
    leaf = (base.subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False))
    certs = lab / 'certs'
    certs.mkdir()
    for serial, version, hours in [(2, 'first', 1), (3, 'renewed', 2)]:
        authorize(name)
        key = ec.generate_private_key(ec.SECP256R1())
        cert = (leaf.serial_number(serial).public_key(key.public_key())
                .not_valid_after(now + timedelta(hours=hours)).sign(signer, hashes.SHA256()))
        directory = certs / version
        directory.mkdir()
        (directory / 'tls.crt').write_bytes(cert.public_bytes(pem))
        (directory / 'tls.key').write_bytes(key.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))

    # Only Caddy sees this read-only subtree of the private (0700) host directory.
    (certs / 'broken').mkdir()
    for filename, version in [('tls.crt', 'renewed'), ('tls.key', 'first')]:
        (certs / 'broken' / filename).symlink_to(f'../{version}/{filename}')
        (certs / filename).symlink_to(f'active/{filename}')
    (certs / 'active').symlink_to('first')


def rehearse(lab):
    docker = ['docker', 'compose', '--env-file', os.devnull, '-p', lab.name,
              '-f', str(Path(__file__).with_suffix('.yml'))]

    def compose(*args, client='172.29.71.33', check=True):
        return subprocess.run([*docker, *args], check=check, timeout=25, text=True,
                              stderr=None if check else subprocess.PIPE,
                              env={**os.environ, 'LAB': str(lab), 'CLIENT_IP': client})

    def probe(client, serial):
        compose('run', '--rm', '-T', '--no-deps', '--pull', 'never', 'client', client, str(serial),
                client=client)

    def activate(version):
        certs = lab / 'certs'
        (certs / 'next').symlink_to(version)
        (certs / 'next').replace(certs / 'active')

    def reload_tls():
        result = compose('exec', '-T', 'edge', 'caddy', 'reload', '--force',
                         '--config', '/etc/caddy/Caddyfile', '--address', 'unix//tmp/caddy-admin.sock',
                         check=False)
        if result.returncode:
            raise RuntimeError(result.stderr)

    def rotate(version):
        previous = (lab / 'certs/active').readlink()
        activate(version)
        try:
            reload_tls()
        except (RuntimeError, subprocess.TimeoutExpired):
            activate(previous)
            raise

    try:
        compose('up', '--detach', '--pull', 'never', '--no-build', '--wait', '--wait-timeout', '10',
                'upstream', 'edge')
        for client in ('172.29.71.33', '172.29.71.17', '172.29.71.49', '172.29.71.65'):
            probe(client, 2)
        rotate('renewed')
        probe('172.29.71.33', 3)
        try:
            rotate('broken')
        except RuntimeError as error:
            if 'private key does not match public key' not in str(error):
                raise
        else:
            raise AssertionError('Caddy accepted a mismatched key')
        # Check both the surviving in-memory pair and a fresh load of the restored files.
        probe('172.29.71.49', 3)
        reload_tls()
        probe('172.29.71.33', 3)
    finally:
        compose('down', '--volumes', '--timeout', '1')
    print('PASS: isolated HTTPS/WSS, source policy, forwarding, socket/TCP isolation, TLS rotation and rollback')


if __name__ == '__main__':
    endpoint = os.getenv('DOCKER_HOST') or subprocess.check_output(
        ['docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'], text=True)
    if not endpoint.startswith('unix://'):
        raise SystemExit('Local Docker socket required')
    with TemporaryDirectory(prefix='lan-edge-') as directory:
        lab = Path(directory).resolve()
        # The host parent remains owner-only; allow the container UID to read its mounts.
        os.umask(0o022)
        (lab / 'Caddyfile').write_bytes((Path(sys.argv[1]) / 'Caddyfile').read_bytes())
        issue(lab)
        rehearse(lab)
