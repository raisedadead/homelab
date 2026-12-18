"""Pair or revoke a single read-only viewer from the gateway's local account."""

import argparse
import hashlib
import os
import re
import secrets
import sqlite3
import stat
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path

CODE_LIFETIME = 300
IDLE_LIMIT = 12 * 3600
MAX_LIFETIME = 30 * 86400
CHECKPOINT = 60  # Don't write to the gateway's storage on every open-stream authorization check.
MIN_CLOCK = 1735689600  # 2025-01-01 UTC; reject an unset clock even on a new installation.


def _check_directory(directory: Path) -> None:
    parent = directory.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or stat.S_IMODE(parent.st_mode) != 0o700
            or parent.st_uid != os.getuid() or os.getuid() != os.geteuid()):
        raise PermissionError('Use your own 0700 directory')


def _private_path(path: Path) -> Path:
    _check_directory(path.parent)
    app = Path(__file__).resolve().parents[1]
    root = app.parent.parent if app.parent.name == 'apps' else app
    directory = path.parent.resolve(strict=True)
    if directory.is_relative_to(root):
        raise PermissionError('Keep private files outside the checkout')
    return directory / path.name


def _viewer(viewer: str) -> None:
    if not isinstance(viewer, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', viewer):
        raise ValueError('Use an opaque viewer key of 1–64 letters, digits, underscores or hyphens')


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode('ascii')).digest()


class Access:
    """One pending code and one active session per viewer. No connections shared between calls."""

    def __init__(self, path: Path):
        self.path = _private_path(path)
        self._uri = self.path.as_uri() + '?mode=rw'
        self._epoch: bytes | None = None
        self._latest = MIN_CLOCK
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        with self._write() as db:
            if db.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchone() is None:
                db.execute('CREATE TABLE policy (latest REAL NOT NULL, revision TEXT, epoch BLOB)')
                db.execute('INSERT INTO policy (latest) VALUES (?)', (MIN_CLOCK,))
                db.execute('''CREATE TABLE viewers (
                    viewer TEXT PRIMARY KEY, code BLOB UNIQUE, code_until REAL, lifetime INTEGER,
                    secret BLOB UNIQUE, expires REAL, seen REAL)''')
                db.execute('CREATE TABLE revocations (viewer TEXT NOT NULL, revoked REAL)')

    @contextmanager
    def _write(self):
        _check_directory(self.path.parent)
        info = self.path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid()):
            raise PermissionError('Use an owner-only 0600 database')
        with closing(sqlite3.connect(self._uri, uri=True, timeout=1)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            yield db

    def bind(self, revision: str) -> None:
        """Bind a gateway to the digest of its approved package and origins."""
        if not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{64}', revision):
            raise ValueError('Invalid revision digest')
        with self._write() as db:
            previous, epoch = db.execute('SELECT revision, epoch FROM policy').fetchone()
            if previous != revision:
                # Even a rollback to a previous digest must not readmit an old gateway.
                epoch = secrets.token_bytes(16)
                db.execute('DELETE FROM viewers')
                db.execute('UPDATE policy SET revision = ?, epoch = ?', (revision, epoch))
            self._epoch = epoch

    @contextmanager
    def _transaction(self):
        # Sample after taking the writer lock: concurrent callers must not appear to go backwards.
        with self._write() as db:
            now = time.time()
            checkpoint, epoch = db.execute('SELECT latest, epoch FROM policy').fetchone()
            self._latest = max(self._latest, checkpoint)
            if now < self._latest:
                # Keep revocation available. Old credentials must not revive when the clock recovers.
                db.execute('UPDATE viewers SET code = NULL, secret = NULL WHERE code IS NOT NULL OR secret IS NOT NULL')
                yield db, None, epoch
            else:
                self._latest = now
                yield db, now, epoch
            if db.total_changes or self._latest - checkpoint >= CHECKPOINT:
                db.execute('UPDATE policy SET latest = ?', (self._latest,))

    def issue(self, viewer: str, lifetime: int) -> str:
        _viewer(viewer)
        if type(lifetime) is not int or not 1 <= lifetime <= MAX_LIFETIME:
            raise ValueError(f'Session lifetime must be 1–{MAX_LIFETIME} seconds')
        with self._transaction() as (db, now, epoch):
            # The local operator may issue without binding, but never a superseded gateway.
            if now is not None and (self._epoch is None or self._epoch == epoch):
                code = secrets.token_urlsafe(16)
                db.execute('''INSERT INTO viewers (viewer, code, code_until, lifetime) VALUES (?, ?, ?, ?)
                    ON CONFLICT(viewer) DO UPDATE SET code = excluded.code,
                    code_until = excluded.code_until, lifetime = excluded.lifetime''',
                           (viewer, _digest(code), now + CODE_LIFETIME, lifetime))
                return code
        raise ValueError('Check the gateway clock and revision before pairing')

    def redeem(self, code: str) -> str | None:
        if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9_-]{22}', code):
            return None
        with self._transaction() as (db, now, epoch):
            if now is None or self._epoch != epoch:
                return None
            row = db.execute('SELECT viewer, code_until FROM viewers WHERE code = ?', (_digest(code),)).fetchone()
            if row is None:
                return None
            viewer, until = row
            if now >= until:
                db.execute('UPDATE viewers SET code = NULL WHERE viewer = ?', (viewer,))
                return None
            secret = secrets.token_urlsafe(32)
            db.execute('''UPDATE viewers SET code = NULL, secret = ?, expires = ? + lifetime,
                seen = ? WHERE viewer = ?''', (_digest(secret), now, now, viewer))
            return secret

    def identify(self, secret: str) -> str | None:
        if not isinstance(secret, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}', secret):
            return None
        with self._transaction() as (db, now, epoch):
            if now is None or self._epoch != epoch:
                return None
            row = db.execute('SELECT viewer, expires, seen FROM viewers WHERE secret = ?',
                             (_digest(secret),)).fetchone()
            if row is None:
                return None
            viewer, expires, seen = row
            if now >= expires or now - seen >= IDLE_LIMIT:
                db.execute('UPDATE viewers SET secret = NULL WHERE viewer = ?', (viewer,))
                return None
            if now - seen >= CHECKPOINT:
                db.execute('UPDATE viewers SET seen = ? WHERE viewer = ?', (now, viewer))
            return viewer

    def revoke(self, viewer: str) -> None:
        _viewer(viewer)
        with self._transaction() as (db, now, _):
            result = db.execute('UPDATE viewers SET code = NULL, secret = NULL WHERE viewer = ?', (viewer,))
            if result.rowcount:
                db.execute('INSERT INTO revocations VALUES (?, ?)', (viewer, now))
                return
        raise ValueError('Unknown viewer')

    def status(self, viewer: str | None = None) -> str:
        if viewer is not None:
            _viewer(viewer)
        with self._transaction() as (db, now, epoch):
            pending, active = db.execute('''SELECT count(CASE WHEN code_until > ? THEN code END),
                count(CASE WHEN expires > ? AND seen > ? THEN secret END)
                FROM viewers WHERE ? IS NULL OR viewer = ?''',
                                         (now, now, (now or 0) - IDLE_LIMIT, viewer, viewer)).fetchone()
            count, last = db.execute('''SELECT count(*), max(revoked) FROM revocations
                WHERE ? IS NULL OR viewer = ?''', (viewer, viewer)).fetchone()
        clock = 'blocked' if now is None else 'ok'
        return (f'clock={clock} bound={int(epoch is not None)} pending={pending} active={active} revocations={count} '
                f'last_revoked_unix={int(last) if last else "-"}')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    commands = parser.add_subparsers(dest='command', required=True)
    issue = commands.add_parser('issue')
    issue.add_argument('viewer')
    issue.add_argument('--lifetime', required=True, type=int, help=f'1–{MAX_LIFETIME} seconds')
    issue.add_argument('--output', type=Path, help='new private file instead of a terminal')
    commands.add_parser('revoke').add_argument('viewer')
    commands.add_parser('status').add_argument('viewer', nargs='?')
    args = parser.parse_args()
    if not args.database.exists():
        parser.error('Start the gateway before managing viewers')
    access = Access(args.database)
    if args.command == 'issue':
        with access._write() as db:
            if not db.execute('SELECT 1 FROM policy WHERE epoch IS NOT NULL').fetchone():
                parser.error('Start the gateway before pairing')
    if args.command == 'status':
        print(access.status(args.viewer))
    elif args.command == 'revoke':
        access.revoke(args.viewer)
    elif args.output is not None:
        path = _private_path(args.output)
        if path in (Path(str(access.path) + suffix) for suffix in ('-journal', '-wal', '-shm')):
            parser.error('Reserved database path')
        with open(path, 'x', opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
            print(access.issue(args.viewer, args.lifetime), file=out)
    elif sys.stdout.isatty():
        print(access.issue(args.viewer, args.lifetime))
    else:
        parser.error('Use a terminal or --output with a new private file')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, sqlite3.Error) as error:
        sys.exit(f'Access operation failed ({type(error).__name__}). Check inputs, permissions and clock.')
