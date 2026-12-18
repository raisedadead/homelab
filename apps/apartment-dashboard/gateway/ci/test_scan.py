"""Offline policy checks using invented Trivy metadata and no installed scanner."""

import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from gateway.ci.scan import (
    _require_database,
    _require_inventory,
    _require_version,
    main,
    scan,
)


class ScanPolicy(unittest.TestCase):
    def test_inventory_requires_locked_package_in_unambiguous_spdx(self):
        package = {'name': 'websockets', 'versionInfo': '15.0.1'}
        inventory = {'spdxVersion': 'SPDX-2.3', 'packages': [package]}
        for change in ({'spdxVersion': 'SPDX-3.0'}, {'packages': []}, {'packages': [package, None]},
                       {'packages': [package | {'name': 'other'}]},
                       {'packages': [package | {'versionInfo': '15.0.0'}]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                _require_inventory(json.dumps(inventory | change).encode())
        for raw in (b'{}', b'[]', b'null', b'{"packages":[],' + json.dumps(inventory).encode()[1:]):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                _require_inventory(raw)

    def test_requires_stable_supported_version(self):
        _require_version(b'Version: 0.77.0\n')
        _require_version(b'Version: 0.100.1\n')
        for version in (b'0.76.99', b'0.80.0-rc.1', b'dev', b'0.77'):
            with self.subTest(version=version), self.assertRaises(ValueError):
                _require_version(b'Version: ' + version + b'\n')

    def test_recent_download_cannot_rescue_expired_old_or_future_data(self):
        now = datetime(2026, 12, 18, 12, tzinfo=UTC)
        hour = timedelta(hours=1)
        current = {'Version': 2, 'UpdatedAt': (now - hour).isoformat(),
                   'DownloadedAt': now.isoformat(), 'NextUpdate': (now + hour).isoformat()}
        with tempfile.TemporaryDirectory() as work:
            cache = Path(work)
            db = cache / 'db'
            db.mkdir()
            metadata = db / 'metadata.json'
            metadata.write_text(json.dumps(current))
            with self.assertRaises(ValueError):
                _require_database(cache, now)
            (db / 'trivy.db').write_bytes(b'fictional database')
            _require_database(cache, now)
            for change in ({'NextUpdate': now.isoformat()}, {'UpdatedAt': (now - 24 * hour).isoformat()},
                           {'DownloadedAt': (now + hour).isoformat()}, {'UpdatedAt': (now + hour).isoformat()},
                           {'DownloadedAt': (now - 2 * hour).isoformat()}, {'Version': 1},
                           {'NextUpdate': '2026-12-18T18:00:00'}, {'UpdatedAt': None}):
                metadata.write_text(json.dumps(current | change))
                with self.subTest(change=change), self.assertRaises(ValueError):
                    _require_database(cache, now)


class ScannerFailure(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.scanner = home / 'trivy'
        self.archive = home / 'gateway.tar'
        self.archive.write_bytes(b'fictional image')
        self.sbom = home / 'sbom.spdx.json'
        self.enterContext(patch('gateway.ci.scan.TRIVY', str(self.scanner)))
        self.enterContext(patch('gateway.ci.scan.pwd.getpwuid', return_value=SimpleNamespace(pw_dir=home)))
        db = home / '.cache/trivy/db'
        db.mkdir(parents=True)
        (db / 'trivy.db').write_bytes(b'fictional database')
        now = datetime.now(UTC)
        (db / 'metadata.json').write_text(json.dumps({
            'Version': 2, 'UpdatedAt': (now - timedelta(hours=1)).isoformat(),
            'DownloadedAt': now.isoformat(), 'NextUpdate': (now + timedelta(hours=1)).isoformat(),
        }))

    def test_explicit_scanner_and_cache_only_export_valid_inventory(self):
        cache = self.archive.parent / 'runner-cache'
        (self.archive.parent / '.cache/trivy').rename(cache)
        executable = self.archive.parent / 'runner-trivy'
        executable.write_text("""#!/bin/sh
[ -z "$TRIVY_SKIP_FILES" ] || exit 1
if [ "$1" = --version ]; then
    echo 'Version: 0.77.0'
elif [ "$2" = --input ]; then
    case "$*" in
        *--format*) /bin/cat "$3" ;;
    esac
fi
""")
        executable.chmod(0o700)
        with self.assertRaisesRegex(ValueError, 'Invalid SPDX'):
            scan(self.archive, self.sbom, trivy=executable, cache_dir=cache)
        self.assertFalse(self.sbom.exists())
        data = b'{"spdxVersion":"SPDX-2.3","packages":[{"name":"websockets","versionInfo":"15.0.1"}]}'
        self.archive.write_bytes(data)
        with patch.dict('os.environ', TRIVY_SKIP_FILES='*'):
            main([str(self.archive), str(self.sbom), '--trivy', str(executable), '--cache-dir', str(cache)])
        self.assertEqual(self.sbom.read_bytes(), data)

    def test_missing_scanner_blocks_inventory(self):
        with self.assertRaisesRegex(ValueError, 'version check'):
            scan(self.archive, self.sbom)
        self.assertFalse(self.sbom.exists())

    def test_nonzero_scan_blocks_inventory(self):
        self.scanner.write_text("""#!/bin/sh
if [ "$1" = --version ]; then
    echo 'Version: 0.77.0'
    exit 0
fi
exit 1
""")
        self.scanner.chmod(0o700)
        with self.assertRaisesRegex(ValueError, 'secret scan'):
            scan(self.archive, self.sbom)
        self.assertFalse(self.sbom.exists())
