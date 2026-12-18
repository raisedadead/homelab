import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from scripts.display_access import IDLE_LIMIT, MAX_LIFETIME, Access


class AccessTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / 'access.db'
        self.access = Access(self.path)

    def test_only_latest_code_pairs_and_replacement_rotates_just_one_session(self):
        first = self.access.issue('desk', 3600)
        second = self.access.issue('desk', 3600)
        self.assertIsNone(self.access.redeem(first))
        self.assertIsNone(self.access.identify(second))
        session = self.access.redeem(second)
        assert session is not None
        self.assertIsNone(self.access.redeem(second))
        other = self.access.redeem(self.access.issue('wall', 3600))
        assert other is not None
        renewal = self.access.issue('desk', 60)
        self.assertEqual(self.access.identify(session), 'desk')
        replacement = Access(self.path).redeem(renewal)
        assert replacement is not None
        self.assertIsNone(self.access.identify(session))
        self.assertEqual(self.access.identify(replacement), 'desk')
        self.assertEqual(self.access.identify(other), 'wall')
        data = self.path.read_bytes()
        for value in (first, second, session, other, renewal, replacement):
            self.assertFalse(value.encode() in data, 'Database contains a plaintext credential')

    def test_competing_redemptions_have_a_single_winner(self):
        code = self.access.issue('desk', 3600)
        gate = threading.Barrier(2, timeout=3)

        def redeem(store: Access):
            gate.wait()
            return store.redeem(code)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(redeem, [self.access, Access(self.path)]))
        self.assertEqual(results.count(None), 1)
        winner = next(value for value in results if value is not None)
        self.assertEqual(self.access.identify(winner), 'desk')

    def test_expiry_from_redemption_and_idle_timeout_survive_restart(self):
        start = 1800000000
        with patch('scripts.display_access.time.time', return_value=start) as clock:
            expired = self.access.issue('expired', 30)
            brief = self.access.issue('brief', 30)
            clock.return_value = start + 299
            session = self.access.redeem(brief)
            assert session is not None
            clock.return_value = start + 300
            self.assertIsNone(self.access.redeem(expired))
            clock.return_value = start + 328
            self.assertEqual(self.access.identify(session), 'brief')
            clock.return_value = start + 329
            self.assertIsNone(Access(self.path).identify(session))
            active = self.access.redeem(self.access.issue('active', MAX_LIFETIME))
            idle = self.access.redeem(self.access.issue('idle', MAX_LIFETIME))
            assert active and idle
            clock.return_value += IDLE_LIMIT - 1
            self.assertEqual(self.access.identify(active), 'active')
            clock.return_value += 1
            self.assertIsNone(Access(self.path).identify(idle))
            self.assertEqual(self.access.identify(active), 'active')

    def test_clock_rollback_invalidates_all_grants_even_after_recovery(self):
        start = 1800000000
        with patch('scripts.display_access.time.time', return_value=0) as clock:
            with self.assertRaises(ValueError):
                self.access.issue('desk', 30)
            clock.return_value = start
            session = self.access.redeem(self.access.issue('desk', 3600))
            pending = self.access.issue('wall', 3600)
            assert session is not None
            clock.return_value += 70
            self.assertEqual(self.access.identify(session), 'desk')
            clock.return_value -= 1
            with self.assertRaises(ValueError):
                Access(self.path).issue('third', 60)
            self.assertIsNone(self.access.identify(session))
            self.assertIn('clock=blocked', self.access.status())
            self.access.revoke('desk')
            clock.return_value += 2
            self.assertIsNone(self.access.redeem(pending))
            self.assertIsNone(self.access.identify(session))
            self.assertIsNotNone(self.access.redeem(self.access.issue('new', 3600)))

    def test_invalid_input_cannot_expand_or_replace_authorization(self):
        code = self.access.issue('desk', 60)
        for name in ('', 'two words', '../other', 'a' * 65):
            with self.assertRaises(ValueError):
                self.access.issue(name, 60)
        for seconds in (True, 0, -1, MAX_LIFETIME + 1):
            with self.assertRaises(ValueError):
                self.access.issue('desk', seconds)
        for invalid in ('', 'x' * 5000, code + '\n', '\ud800' * 22, '\ud800' * 43):
            self.assertIsNone(self.access.redeem(invalid))
            self.assertIsNone(self.access.identify(invalid))
        self.assertIsNotNone(self.access.redeem(code))

    def test_weakened_permissions_and_aliases_fail_closed(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        code = self.access.issue('desk', 60)
        self.path.chmod(0o644)
        with self.assertRaises(PermissionError):
            self.access.redeem(code)
        self.path.chmod(0o600)
        alias = self.path.with_name('alias.db')
        alias.symlink_to(self.path)
        with self.assertRaises(PermissionError):
            Access(alias)
        alias.unlink()
        alias.hardlink_to(self.path)
        with self.assertRaises(PermissionError):
            Access(alias)
        alias.unlink()
        self.path.parent.chmod(0o755)
        with self.assertRaises(PermissionError):
            self.access.redeem(code)

    def cli(self, *args: str):
        return subprocess.run([sys.executable, '-B', '-m', 'scripts.display_access', str(self.path), *args],
                              check=False, capture_output=True, text=True, timeout=5)

    def test_binding_changes_invalidate_pending_codes_sessions_and_old_gateways(self):
        first = 'a' * 64
        session = self.access.redeem(self.access.issue('desk', 300))
        assert session is not None
        pending = self.access.issue('wall', 300)
        self.access.bind(first)
        self.assertIsNone(self.access.identify(session))
        self.assertIsNone(self.access.redeem(pending))
        operator = Access(self.path)
        code = operator.issue('desk', 300)
        self.assertIsNone(operator.redeem(code))
        session = self.access.redeem(code)
        assert session is not None
        pending = operator.issue('wall', 300)
        current = Access(self.path)
        current.bind(first)
        with self.assertRaises(ValueError):
            current.bind(first.upper())
        self.assertEqual(current.identify(session), 'desk')
        current.bind('b' * 64)
        self.assertIsNone(current.identify(session))
        self.assertIsNone(current.redeem(pending))
        for revision in ('b' * 64, first):
            current.bind(revision)
            code = operator.issue('desk', 300)
            with self.assertRaises(ValueError):
                self.access.issue('desk', 300)
            self.assertIsNone(self.access.redeem(code))
            session = current.redeem(code)
            assert session is not None
            self.assertIsNone(self.access.identify(session))
            self.assertEqual(current.identify(session), 'desk')

    def test_subminute_rollback_cannot_revive_an_uncheckpointed_session(self):
        with patch('scripts.display_access.time.time', return_value=1800000000) as clock:
            session = self.access.redeem(self.access.issue('desk', 300))
            assert session is not None
            clock.return_value += 10
            self.assertEqual(self.access.identify(session), 'desk')
            clock.return_value -= 1
            self.assertIsNone(self.access.identify(session))
            clock.return_value += 2
            self.assertIsNone(Access(self.path).identify(session))

    def test_operator_output_is_exclusive_and_revocation_works_across_processes(self):
        path = self.path.with_name('pair')
        args = ('issue', 'desk', '--lifetime', '3600')
        self.assertNotEqual(self.cli(*args, '--output', str(path)).returncode, 0)
        self.access.bind('a' * 64)
        issued = self.cli(*args, '--output', str(path))
        self.assertEqual(issued.returncode, 0)
        self.assertFalse(issued.stdout or issued.stderr)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        code = path.read_text().strip()
        for denied in (self.cli(*args), self.cli(*args, '--output', str(path))):
            self.assertNotEqual(denied.returncode, 0)
            self.assertFalse(denied.stdout)
        session = self.access.redeem(code)
        assert session is not None
        pending = self.access.issue('desk', 3600)
        other = self.access.redeem(self.access.issue('wall', 3600))
        assert other is not None
        before = self.cli('status', 'desk')
        self.assertIn('pending=1 active=1', before.stdout)
        revoked = self.cli('revoke', 'desk')
        self.assertEqual(revoked.returncode, 0)
        self.assertIsNone(self.access.identify(session))
        self.assertIsNone(self.access.redeem(pending))
        self.assertEqual(self.access.identify(other), 'wall')
        after = self.cli('status')
        self.assertIn('pending=0 active=1 revocations=1', after.stdout)
        for result in (before, revoked, after):
            for private in (code, pending, session, other, 'desk', 'wall', str(self.path)):
                self.assertFalse(private in result.stdout + result.stderr, 'Private status output')
