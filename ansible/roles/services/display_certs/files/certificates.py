"""Install two exact-name full chains as one generation; never log issuer output."""

import fcntl
import json
import os
import re
import shutil
import ssl
import stat
import subprocess
import sys
from hashlib import file_digest
from pathlib import Path
from tempfile import mkdtemp

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm

CERTS = Path('/var/lib/display/certs')
ISSUER = Path('/var/lib/display-issuer')
CONFIG = Path('/etc/display-issuer/settings.json')
LEGO = Path('/usr/local/bin/lego')
GROUP = 10001
LABELS = ('display', 'ha')
ENV = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': '/var/lib/display-issuer'}


def require(condition):
    if not condition:
        raise ValueError('Certificate policy failed')


def names(zone):
    require(len(zone) <= 189 and re.fullmatch(r'lan(?:\.[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?){2,}', zone))
    return {label: f'{label}.{zone}' for label in LABELS}


def run(*argv, env=ENV, timeout=30):
    return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          env=env, timeout=timeout, check=True).stdout


def renew(hosts, email, lego_sha256):
    # Use an already registered account, not a new registration or a zone-wide API token.
    require(re.fullmatch(r'[a-z0-9._+-]+@[a-z0-9.-]+', email))
    account = ISSUER / 'accounts/acme-v02.api.letsencrypt.org' / email / 'account.json'
    require(json.loads(account.read_bytes())['registration']['uri'])
    with LEGO.open('rb') as binary:
        require(file_digest(binary, 'sha256').hexdigest() == lego_sha256)
    token = CONFIG.parent / 'desec-token'
    private(token, stat.S_ISREG)
    succeeded = True
    for host in hosts.values():
        action = 'renew' if (ISSUER / f'certificates/{host}.crt').exists() else 'run'
        try:
            run(str(LEGO), '--path', str(ISSUER), '--email', email, '--dns', 'desec', '--domains', host,
                '--server', 'https://acme-v02.api.letsencrypt.org/directory', action,
                env={**ENV, 'DESEC_TOKEN_FILE': str(token)}, timeout=600)
        except subprocess.SubprocessError:
            # A provider failure for one name need not strand the other renewal.
            succeeded = False
    return succeeded


def private(path, kind):
    info = path.lstat()
    require(kind(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077)


def validate(directory, host, ca=None):
    chain, key = directory / 'tls.crt', directory / 'tls.key'
    leaf = x509.load_pem_x509_certificate(chain.read_bytes())
    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    require(list(san) == [x509.DNSName(host)])
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(chain, key, password=b'')
    trust = ['-CAfile', str(ca)] if ca else []
    run('openssl', 'verify', *trust, '-purpose', 'sslserver', '-untrusted', str(chain), str(chain))


def sync(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def switch(root, target):
    link = root / 'next'
    link.unlink(missing_ok=True)
    link.symlink_to(target)
    link.replace(root / 'current')
    sync(root)


def reload_edge():
    # Before the edge playbook runs, only publish the files. Never start a stopped proxy.
    if run('docker', 'container', 'ls', '--filter', 'name=^/display-edge$', '--quiet').strip():
        run('docker', 'exec', 'display-edge', 'caddy', 'reload', '--force', '--config',
            '/etc/caddy/Caddyfile', '--address', 'unix//tmp/caddy-admin.sock')


def stage(generation, hosts, ca):
    for label, host in hosts.items():
        directory = generation / label
        directory.mkdir()
        for suffix in ('crt', 'key'):
            source = ISSUER / f'certificates/{host}.{suffix}'
            require(stat.S_ISREG(source.lstat().st_mode) and 0 < source.stat().st_size <= 1048576)
            with source.open('rb') as src, (directory / f'tls.{suffix}').open('xb') as dst:
                shutil.copyfileobj(src, dst)
                dst.flush()
                os.fchown(dst.fileno(), -1, GROUP)
                os.fchmod(dst.fileno(), 0o640)
                os.fsync(dst.fileno())
        validate(directory, host, ca)
        run('openssl', 'x509', '-in', str(directory / 'tls.crt'), '-checkend', '604800', '-noout')
        os.chown(directory, -1, GROUP)
        directory.chmod(0o750)
        sync(directory)
    os.chown(generation, -1, GROUP)
    generation.chmod(0o750)
    sync(generation)


def deploy(hosts, ca=None):
    current = CERTS / 'current'
    pending = CERTS / 'pending'
    # An interrupted reload may have left Caddy serving either generation.
    if pending.is_symlink():
        previous = pending.readlink()
        if previous != Path('none'):
            switch(CERTS, previous)
            reload_edge()
        else:
            current.unlink(missing_ok=True)
        pending.unlink()
        sync(CERTS)
    previous = current.readlink() if current.is_symlink() else Path('none')
    for label in hosts:
        alias = CERTS / label
        if not alias.is_symlink():
            alias.symlink_to(f'current/{label}')
        require(alias.readlink() == Path('current') / label)
    generation = Path(mkdtemp(prefix='pair-', dir=CERTS))
    try:
        stage(generation, hosts, ca)
        if previous != Path('none') and all(
                (generation / label / name).read_bytes() == (current / label / name).read_bytes()
                for label in hosts for name in ('tls.crt', 'tls.key')):
            return
        pending.symlink_to(previous)
        sync(CERTS)
        switch(CERTS, generation.name)
        try:
            reload_edge()
        except (OSError, subprocess.SubprocessError):
            if previous != Path('none'):
                switch(CERTS, previous)
                reload_edge()
            else:
                current.unlink()
            pending.unlink()
            sync(CERTS)
            raise
        pending.unlink()
        sync(CERTS)
        for old in CERTS.glob('pair-*'):
            if old != generation and old.name != str(previous):
                shutil.rmtree(old)
    finally:
        if not current.is_symlink() or current.readlink() != Path(generation.name):
            shutil.rmtree(generation)


def main():
    os.umask(0o077)
    with (CERTS / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if sys.argv[1:] == ['verify']:
            require(not (CERTS / 'pending').is_symlink())
            for label, host in names(sys.stdin.read().strip()).items():
                validate(CERTS / label, host)
            return
        require(sys.argv[1:] == ['renew'])
        private(ISSUER, stat.S_ISDIR)
        private(CONFIG.parent, stat.S_ISDIR)
        settings = json.loads(CONFIG.read_bytes())
        hosts = names(settings['zone'])
        succeeded = 'lego' not in settings or renew(hosts, **settings['lego'])
        deploy(hosts)
        require(succeeded)


def unexpected_failure(*_):
    # Never send unexpected exception details (including private paths or argv) to journald.
    print('Unexpected display certificate failure; inspect privately.', file=sys.stderr)


if __name__ == '__main__':
    sys.excepthook = unexpected_failure
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, UnsupportedAlgorithm,
            x509.ExtensionNotFound, x509.DuplicateExtension, x509.UnsupportedGeneralNameType):
        sys.exit('Display certificate lifecycle failed or expiry within seven days; inspect privately.')
