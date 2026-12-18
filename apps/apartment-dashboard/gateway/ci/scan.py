"""Offline gateway scans: stable Trivy >= 0.77.0 and a current ~/.cache/trivy DB."""

import argparse
import json
import os
import pwd
import re
import stat
import subprocess
import tempfile
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

TRIVY = '/opt/homebrew/bin/trivy'


def _require_version(output: bytes) -> None:
    match = re.match(rb'Version: ([0-9]+)\.([0-9]+)\.([0-9]+)(?:\r?\n|\Z)', output)
    if not match or tuple(map(int, match.groups())) < (0, 77, 0):
        raise ValueError('Gateway scans require stable Trivy 0.77.0 or newer')


def _require_database(cache: Path, now: datetime) -> None:
    # --skip-db-update alone permits stale data. Never extend the publisher's
    # update window, even if the operator downloaded the DB just now.
    db = cache / 'db'
    try:
        info = (db / 'trivy.db').stat()
        metadata = json.loads((db / 'metadata.json').read_bytes())
        updated = datetime.fromisoformat(metadata['UpdatedAt'])
        downloaded = datetime.fromisoformat(metadata['DownloadedAt'])
        due = datetime.fromisoformat(metadata['NextUpdate'])
        if (stat.S_ISREG(info.st_mode) and info.st_size and metadata['Version'] == 2
                and updated <= downloaded <= now < due and now - updated < timedelta(days=1)):
            return
    except (OSError, KeyError, TypeError, ValueError):
        raise ValueError('Missing or invalid Trivy database') from None
    raise ValueError('Require a current Trivy v2 database')


def _require_inventory(raw: bytes) -> None:
    def unique_fields(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError('Duplicate SPDX field')
        return result

    def invalid_number(value):
        raise ValueError('Invalid SPDX number')

    try:
        document = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_fields, parse_constant=invalid_number)
    except (ValueError, RecursionError):
        raise ValueError('Invalid SPDX JSON') from None
    if not isinstance(document, dict) or not document:
        raise ValueError('Expected a nonempty SPDX document')
    version, packages = document.get('spdxVersion'), document.get('packages')
    if (not isinstance(version, str) or not re.fullmatch(r'SPDX-2\.[0-9]+', version)
            or not isinstance(packages, list) or not all(isinstance(p, dict) for p in packages)):
        raise ValueError('Expected an SPDX 2.x package inventory')

    # Scratch has no distribution packages. Require Trivy to recover runtime
    # crates from the auditable binary, not just the image or executable name.
    # The full lock also contains dev, build and other targets' dependencies.
    with Path(__file__).resolve().parents[1].joinpath('Cargo.lock').open('rb') as lock:
        locked = tomllib.load(lock)['package']
    for name in ('axum', 'tokio', 'tungstenite', 'redb', 'roxmltree'):
        # Axum and the HA client can link different tungstenite versions.
        versions = {p['version'] for p in locked if p['name'] == name}
        found = set()
        for package in packages:
            if package.get('name') == name:
                crate_version = package.get('versionInfo')
                if not isinstance(crate_version, str):
                    raise ValueError(f'Invalid {name} version in the Rust binary inventory')
                found.add(crate_version)
        if not versions or versions != found:
            raise ValueError(f'Expected locked {name} in the Rust binary inventory')


def scan(archive: Path, sbom: Path, *, trivy: Path | None = None, cache_dir: Path | None = None) -> None:
    """Gate the saved image before creating a new SPDX inventory of that archive."""
    executable = trivy.resolve() if trivy else Path(TRIVY)
    cache = cache_dir.resolve() if cache_dir else Path(pwd.getpwuid(os.getuid()).pw_dir) / '.cache/trivy'
    _require_database(cache, datetime.now(UTC))
    # No checkout config, ignore files, user plugins, credentials or inherited
    # TRIVY_* overrides. Keep layer analysis (including findings) out of the DB cache.
    with tempfile.TemporaryDirectory(dir='/tmp') as work:
        env = {'HOME': work, 'TMPDIR': work, 'TRIVY_DISABLE_TELEMETRY': 'true'}

        def run(stage: str, *args: str, stdout: int = subprocess.DEVNULL):
            try:
                return subprocess.run(
                    [executable, *args], cwd=work, env=env, check=True, timeout=300,
                    stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.DEVNULL,
                ).stdout
            except (OSError, subprocess.SubprocessError):
                raise ValueError(f'Trivy {stage} failed; gateway release blocked') from None

        _require_version(run('version check', '--version', stdout=subprocess.PIPE))
        image = (
            'image', '--input', str(archive.resolve(strict=True)), '--cache-dir', str(cache),
            '--cache-backend', 'memory', '--ignorefile', os.devnull, '--offline-scan',
            '--skip-db-update', '--skip-java-db-update', '--skip-check-update',
            '--skip-version-check', '--no-progress',
        )
        run('secret scan', *image, '--scanners', 'secret', '--image-config-scanners', 'secret',
            '--exit-code', '1')
        run('vulnerability or OS support check', *image, '--scanners', 'vuln',
            '--severity', 'HIGH,CRITICAL', '--exit-code', '1', '--exit-on-eol', '1')
        with tempfile.TemporaryFile(dir=work) as output:
            run('inventory', *image, '--format', 'spdx-json', stdout=output.fileno())
            if not 0 < output.tell() <= 16 * 1024 * 1024:
                raise ValueError('Invalid SPDX inventory size')
            output.seek(0)
            raw = output.read()
        _require_inventory(raw)
        with sbom.open('xb') as destination:
            destination.write(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('archive', type=Path)
    parser.add_argument('sbom', type=Path, help='New SPDX JSON file')
    parser.add_argument('--trivy', type=Path, help='Trusted Trivy executable')
    parser.add_argument('--cache-dir', type=Path, help='Trivy cache containing db/')
    args = parser.parse_args(argv)
    try:
        scan(args.archive, args.sbom, trivy=args.trivy, cache_dir=args.cache_dir)
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
