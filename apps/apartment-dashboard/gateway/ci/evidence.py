"""Sign local gateway releases and verify the controller's exact approved bytes."""

import base64
import json
import os
import re
import stat
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

NAMESPACE = 'homelab-gateway'
IMAGE = (r'ghcr\.io/(?=[a-z0-9-]{1,39}/)[a-z0-9](?:-?[a-z0-9])*'
         r'/apartment-gateway@sha256:[0-9a-f]{64}')


def _directory(path: Path, *, private: bool = False):
    try:
        info = path.lstat()
    except OSError as error:
        raise ValueError('Missing gateway directory') from error
    if (not path.is_absolute() or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & (0o077 if private else 0o022)):
        raise ValueError('Unsafe gateway directory')


def _read(path: Path, limit: int, *, trust: bool = False) -> bytes:
    def opener(name, flags):
        return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)

    try:
        with open(path, 'rb', opener=opener) as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
                raise ValueError('Invalid gateway file or size')
            if trust and (info.st_uid != os.getuid() or info.st_mode & 0o022 or info.st_nlink != 1):
                raise ValueError('Unsafe gateway signing key')
            raw = stream.read(info.st_size + 1)
            if len(raw) != info.st_size:
                raise ValueError('Gateway file changed during read')
            return raw
    except OSError as error:
        raise ValueError('Cannot read gateway file') from error


def _operator_key() -> tuple[Path, bytes]:
    home = Path.home()
    path = home / '.config/homelab/gateway-signing.pub'
    for parent in (home, path.parent.parent, path.parent):
        _directory(parent)
    raw = _read(path, 4096, trust=True)
    match = re.fullmatch(rb'ssh-ed25519[ \t]+([A-Za-z0-9+/]{68})(?:[ \t]+[^\r\n\0]*)?\r?\n?', raw)
    # Ed25519's SSH wire encoding is a type string followed by one 32-byte key.
    if not match or not base64.b64decode(match[1]).startswith(b'\0\0\0\x0bssh-ed25519\0\0\0\x20'):
        raise ValueError('Expected one OpenSSH ssh-ed25519 public key')
    return path, b'ssh-ed25519 ' + match[1]


def trusted_key() -> Path:
    return _operator_key()[0]


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate gateway JSON field')
    return result


def _invalid_number(value):
    raise ValueError('Invalid gateway JSON number')


def _document(raw: bytes) -> dict:
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_object, parse_constant=_invalid_number)
    except RecursionError as error:
        raise ValueError('Gateway JSON is too deeply nested') from error
    if not isinstance(value, dict) or not value:
        raise ValueError('Expected a nonempty gateway JSON object')
    return value


def check_sbom(path: Path) -> str:
    raw = _read(path, 16 * 1024 * 1024)
    document = _document(raw)
    version, packages = document.get('spdxVersion'), document.get('packages')
    if (not isinstance(version, str) or not re.fullmatch(r'SPDX-2\.[0-9]+', version)
            or not isinstance(packages, list) or not all(isinstance(p, dict) for p in packages)
            or not any(p.get('name') == 'websockets' and p.get('versionInfo') == '15.0.1' for p in packages)):
        raise ValueError('Expected an SPDX 2.x inventory with websockets 15.0.1')
    return sha256(raw).hexdigest()


def _release(directory: Path, source: str, version: str, image: str) -> dict:
    if (not isinstance(source, str) or not re.fullmatch('[0-9a-f]{40}', source)
            or not isinstance(version, str) or not re.fullmatch(r'[0-9]{1,6}(\.[0-9]{1,6}){2}', version)
            or not isinstance(image, str) or not re.fullmatch(IMAGE, image)):
        raise ValueError('Invalid gateway release identity')
    return {'source': source, 'version': version, 'image': image,
            'sbom_sha256': check_sbom(directory / 'sbom.spdx.json')}


def _pin(directory: Path) -> tuple[Path, bytes]:
    _directory(directory, private=True)
    path, public = _operator_key()
    if path.resolve().is_relative_to(directory.resolve()):
        raise ValueError('Keep gateway trust outside the evidence directory')
    return path, public


def _verify(public: bytes, raw: bytes, signature: bytes):
    if not re.fullmatch(rb'-----BEGIN SSH SIGNATURE-----\n(?:[A-Za-z0-9+/=]+\n)+-----END SSH SIGNATURE-----\n?',
                        signature):
        raise ValueError('Expected one armored gateway signature')
    # Only the pinned key goes into allowed_signers. Supply a bounded snapshot
    # of the signature, not an untrusted path for ssh-keygen to reopen.
    with tempfile.TemporaryDirectory() as work:
        allowed = Path(work) / 'allowed_signers'
        allowed.write_bytes(b'gateway ' + public + b'\n')
        sig = Path(work) / 'release.json.sig'
        sig.write_bytes(signature)
        result = subprocess.run(['ssh-keygen', '-Y', 'verify', '-n', NAMESPACE, '-I', 'gateway',
                                 '-f', allowed, '-s', sig], input=raw, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=15, check=False)
        if result.returncode:
            raise ValueError('Gateway signature not verified')


def verify_evidence(build: dict, directory: Path) -> None:
    if not isinstance(build, dict) or set(build) != {'source', 'image', 'release_sha256'}:
        raise ValueError('Invalid gateway approval')
    _, public = _pin(directory)
    raw = _read(directory / 'release.json', 4096)
    if sha256(raw).hexdigest() != build['release_sha256']:
        raise ValueError('Unapproved gateway release')
    manifest = _document(raw)
    if 'version' not in manifest or manifest != _release(directory, build['source'], manifest['version'], build['image']):
        raise ValueError('Gateway release does not match approval or inventory')
    _verify(public, raw, _read(directory / 'release.json.sig', 4096))


def sign_release(directory: Path, source: str, version: str, image: str) -> dict:
    key, public = _pin(directory)
    if not os.environ.get('SSH_AUTH_SOCK'):
        raise ValueError('Expected a gateway signing agent')
    raw = json.dumps(_release(directory, source, version, image), sort_keys=True).encode()
    signature = subprocess.check_output(['ssh-keygen', '-Y', 'sign', '-n', NAMESPACE, '-f', key],
                                        input=raw, stderr=subprocess.DEVNULL, timeout=120,
                                        env={**os.environ, 'SSH_ASKPASS_REQUIRE': 'never'}, start_new_session=True)
    _verify(public, raw, signature)
    with (directory / 'release.json').open('xb') as release:
        release.write(raw)
    with (directory / 'release.json.sig').open('xb') as sig:
        sig.write(signature)
    return {'source': source, 'image': image, 'release_sha256': sha256(raw).hexdigest()}
