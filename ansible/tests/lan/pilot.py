"""Exercise the rendered single-client policy twice with fresh service and client state."""

import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography import x509
from cryptography.x509.verification import PolicyBuilder, Store, VerificationError
from edge import issue

TRIAL = 'trial.lan.example.test'


def check_expiry(lab):
    root = x509.load_pem_x509_certificate((lab / 'ca.crt').read_bytes())
    policy = PolicyBuilder().store(Store([root]))
    name = x509.DNSName(TRIAL)
    first = x509.load_pem_x509_certificate((lab / 'certs/first/tls.crt').read_bytes())
    renewed = x509.load_pem_x509_certificate((lab / 'certs/renewed/tls.crt').read_bytes())
    policy.build_server_verifier(name).verify(first, [])

    # Change only the verifier's time, never the clock or Caddy's active pair.
    after = first.not_valid_after_utc + timedelta(seconds=1)
    client = policy.time(after).build_server_verifier(name)
    client.verify(renewed, [])
    try:
        client.verify(first, [])
    except VerificationError:
        return
    raise AssertionError('trusted an expired trial certificate')


def check_listeners(table):
    # Inspect both families in the shared Unbound/Caddy namespace, including
    # UDP (QUIC). Docker's embedded DNS uses ephemeral loopback ports.
    listeners = set()
    for row in table.splitlines():
        if row.startswith(('tcp', 'udp')):
            protocol, _, _, local, *_ = row.split()
            if not local.startswith('127.0.0.11:'):
                listeners.add((protocol, local))
    if listeners != {('tcp', '172.29.74.2:53'), ('udp', '172.29.74.2:53'), ('tcp', '172.29.74.2:443')}:
        raise AssertionError(f'unexpected pilot listeners: {listeners}')


def rehearse(lab):
    docker = ['docker', 'compose', '--env-file', os.devnull, '-p', lab.name,
              '-f', str(Path(__file__).with_suffix('.yml'))]

    def compose(*args, client='172.29.74.33'):
        return subprocess.check_output([*docker, *args], timeout=25, text=True,
                                       env={**os.environ, 'LAB': str(lab), 'CLIENT_IP': client})

    # Recreate the entire shared network namespace, including Unbound's empty
    # cache, rather than restarting just one member of the namespace.
    for phase in ('initial', 'cold restart'):
        try:
            compose('up', '--pull', 'never', '--no-build', '--wait', '--wait-timeout', '10',
                    'resolver', 'edge', 'trial')
            check_listeners(compose('exec', '-T', 'edge', 'netstat', '-lntu'))
            for client in ('172.29.74.33', '172.29.74.32'):
                compose('run', '--rm', '-T', '--no-deps', '--pull', 'never', 'client', client,
                        client=client)
        finally:
            compose('down', '--volumes', '--timeout', '1')
        print(f'PASS ({phase}): one-client DNS to HTTPS, IPv4-only bindings, no QUIC, '
              'IPv6, recursion, sibling and direct-port denials')


if __name__ == '__main__':
    endpoint = os.getenv('DOCKER_HOST')
    if os.getenv('DOCKER_CONTEXT') or not endpoint:
        endpoint = subprocess.check_output(
            ['docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'], text=True)
    if not endpoint.startswith('unix://'):
        raise SystemExit('Local Docker socket required')
    with TemporaryDirectory(prefix='lan-pilot-') as directory:
        lab = Path(directory).resolve()
        os.umask(0o022)  # Non-root guests read individual mounts, not the private parent.
        for name in ('unbound.conf', 'Caddyfile'):
            (lab / name).write_bytes((Path(sys.argv[1]) / name).read_bytes())
        # Bypass Docker's embedded resolver so Unbound sees the actual source.
        (lab / 'resolv.conf').write_text('nameserver 172.29.74.2\n')
        issue(lab, TRIAL)
        check_expiry(lab)
        rehearse(lab)
