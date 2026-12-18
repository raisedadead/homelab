"""Run one locally approved, short-lived power trial. Not part of the viewer release."""

import argparse
import asyncio
import json
import os
import re
import signal
import ssl
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from hashlib import sha256
from hmac import compare_digest
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlsplit

from websockets.exceptions import ConnectionClosed, WebSocketException
from websockets.http11 import Request
from websockets.protocol import State

from scripts.display_access import _private_path
from scripts.display_assets import ROOT, TYPES
from scripts.display_commands import APPROVAL_MS, CommandPolicy
from scripts.display_gateway import (
    ACCESS_ERRORS,
    COOKIE,
    Gateway,
    authority,
    synchronized,
    tls_context,
)
from scripts.display_package import _create, _decode, _encode, _private, _read
from scripts.display_source import _token, validate_source, watch
from scripts.trial_light import TrialLight

_LOOPBACK = '127.0.0.1'
_VIEWER = 'trial'
_REFRESH = 15


def _now():
    return int(time.time() * 1000)


def _binding(package: Path, revision: str, target: str) -> str:
    # Gateway validates the entire live package against the same pin. Join the
    # private evidence to it independently; the browser id is only a prefix.
    _private(package)
    manifest = _decode(_read(package / 'manifest.json'))
    if (not isinstance(manifest, dict) or manifest.pop('revision', None) != revision
            or sha256(_encode(manifest)).hexdigest() != revision or manifest.get('mode') != 'live'):
        raise ValueError('Wrong trial package')
    raw = _read(package / 'bindings.json')
    files = manifest.get('files')
    if not isinstance(files, dict) or sha256(raw).hexdigest() != files.get('bindings.json'):
        raise ValueError('Wrong trial bindings')
    bindings = _decode(raw)
    if not isinstance(bindings, list) or any(
        not isinstance(row, dict) or row.get('audio') is not False or row.get('verified') is not True
        for row in bindings
    ):
        raise ValueError('Trial requires verified lights only')
    match, = (row.get('registry_sha256') for row in bindings if row.get('id') == target)
    if not isinstance(match, str) or not re.fullmatch('[0-9a-f]{64}', match) or target != 'd' + match[:12]:
        raise ValueError('Invalid trial light')
    return match


def _command(wire):
    def unique(fields):
        obj = dict(fields)
        if len(obj) != len(fields):
            raise ValueError('Duplicate command field')
        return obj

    if not isinstance(wire, str):
        raise TypeError('Expected a text frame')
    request = json.loads(wire, object_pairs_hook=unique)
    if (not isinstance(request, dict) or not isinstance(request.get('requestId'), str)
            or not re.fullmatch('[a-zA-Z0-9_-]{1,64}', request['requestId'])):
        raise ValueError('Invalid request id')
    return request


class TrialGateway(Gateway):
    """One fresh viewer database, one non-renewable grant and one control stream."""

    def __init__(self, origin: str, package: Path, database: Path, light: TrialLight, *, revision: str):
        binding = light.light
        if _binding(package, revision, binding.id) != binding.registry_sha256:
            raise ValueError('Registry identity differs from the approved binding')
        # Never bind or reset a persistent viewer database, even on a failed start.
        _create(_private_path(database), b'')
        super().__init__(origin, None, package, database, revision=revision)
        self.light = light
        self.target = binding.id
        self.policy = CommandPolicy(self.access, origin, [binding])
        self.until = 0
        self.deadline = 0.0
        self.stopped = asyncio.Event()
        self._grant = self._session = None
        self._controlling = self._failed = False
        self._source = self._record = None
        self._sequence = self._loss = self._revision = 0
        self._sample = -1
        self._refresh = 0.0

        page = self.files['/']
        assert page is not None
        entry = '<script type="module" src="/client.js"></script>'
        if page[0].count(entry) != 1:
            raise ValueError('Unexpected display entry point')
        self._index = page[0].replace(entry, '<link rel="stylesheet" href="/light-controls.css">\n'
                                      '  <script type="module" src="/trial.js"></script>').encode()
        for name in ('trial.js', 'light-controls.js', 'light-controls.css'):
            path = ROOT / 'display' / name
            if path.resolve() != path or not path.is_file():
                raise ValueError('Missing trial asset')
            self.files['/' + name] = (path.read_text(), TYPES[path.suffix])

    def server(self, address, port, tls):
        if (address != _LOOPBACK or port != (urlsplit(self.origin).port or 443)
                or not isinstance(tls, ssl.SSLContext)):
            raise ValueError('Trial requires loopback HTTPS at the approved port')
        return super().server(address, port, tls)

    def clock_ok(self):
        return super().clock_ok() and time.monotonic() < self.deadline and _now() < self.until

    @asynccontextmanager
    async def trial(self, *, seconds: int):
        if self.until or type(seconds) is not int or not 1 <= seconds <= APPROVAL_MS // 1000:
            raise ValueError('Expected one bounded trial')
        self.deadline = time.monotonic() + seconds
        self.until = _now() + seconds * 1000
        code = self.access.issue(_VIEWER, seconds)
        self._grant = sha256(code.encode()).digest()
        timer = asyncio.get_running_loop().call_at(self.deadline, self.revoke)
        try:
            yield code
        finally:
            timer.cancel()
            self.revoke()

    def revoke(self):
        if not self.stopped.is_set():
            self._grant = self._session = None
            self.policy.revoke(_VIEWER)
            self.access.revoke(_VIEWER)
            self.stopped.set()

    def enroll(self, ws, headers):
        response = super().enroll(ws, headers)
        if response.status_code != 200 or not self._grant:
            return response
        # Only the exact locally issued code can consume the pre-authorized
        # grant. Re-pairing the same viewer never transfers it to a new cookie.
        if not compare_digest(self._grant, sha256(headers['Authorization'][5:].encode()).digest()):
            return response
        self._grant = None
        session = response.headers['Set-Cookie'].partition('=')[2].partition(';')[0]
        try:
            if not self.clock_ok() or self.access.identify(session) != _VIEWER:
                return ws.respond(403, 'Denied')
            self.policy.approve(session, {self.target: frozenset({'on'})}, self.until)
        except ACCESS_ERRORS:
            return ws.respond(403, 'Denied')
        self._session = sha256(session.encode()).digest()
        return response

    def _allowed(self, session):
        if self._session is None or not self.clock_ok():
            return False
        try:
            return (compare_digest(self._session, sha256(session.encode()).digest())
                    and self.access.identify(session) == _VIEWER)
        except ACCESS_ERRORS:
            return False

    def _cookie(self, request):
        values = [item.strip().partition('=')[2] for line in request.headers.get_all('Cookie')
                  for item in line.split(';') if item.strip().startswith(COOKIE + '=')]
        return values[0] if len(values) == 1 else ''

    def route(self, ws, request):
        if request.path == '/control':
            # Reuse the exact /v1 handshake checks and listener message limit.
            denial = super().route(ws, Request('/v1', request.headers))
            if denial is not None:
                return denial
            if self._controlling or self._failed or not self._allowed(self._cookie(request)):
                return ws.respond(403, 'Denied')
            return None
        response = super().route(ws, request)
        if (request.path == '/' and response is not None and response.status_code == 200
                and not self._failed and self._allowed(self._cookie(request))):
            response.body = self._index
            del response.headers['Content-Length']
            response.headers['Content-Length'] = str(len(self._index))
        return response

    def headers(self, ws, request, response):
        super().headers(ws, request, response)
        if request.path == '/' and response.body is self._index:
            name = 'Content-Security-Policy'
            policy = response.headers[name]
            del response.headers[name]
            response.headers[name] = policy.replace(f'wss://{self.host}/v1;',
                                                    f'wss://{self.host}/v1 wss://{self.host}/control;')

    def publish(self, records):
        super().publish(records)
        # Never let the independent subscription confirm a pending command:
        # an event in flight before the service call could look like success.
        current = None if self.frame == 'null' else next((r for r in records if r['id'] == self.target), None)
        if current != self._source:
            self._source = current
            self._sequence += 1
            if current is None:
                self._loss += 1
                self.policy.disconnect()

    def _observe(self, record, sequence):
        if record.get('id') != self.target:
            raise ValueError('Unexpected observation')
        self._revision += 1
        self._record = record
        self._sample = self._sequence if record == self._source else sequence
        self._refresh = time.monotonic() + _REFRESH
        self.policy.observe(record, self._revision, _now())

    async def _dispatch(self, request, session, connected):
        status, call = self.policy.submit(self.origin, session, request)
        if call is None:
            return status
        # A feed transition while recv() was waiting invalidates the displayed
        # revision even if the freshly read power has already switched back.
        sequence = self._sample
        expires = request['expires']
        deadline = time.monotonic() + (expires - _now()) / 1000

        def authorize():
            return (connected() and sequence == self._sequence and _now() < expires
                    and time.monotonic() < deadline)

        try:
            async with asyncio.timeout_at(deadline):
                before = await self.light.read()
                if (not authorize() or before != self._record
                        or before.get('on') is request['change']['on']):
                    self.policy.deny(call)
                    if connected():
                        self._observe(before, sequence)
                    return 'stale'
                after = await self.light.apply(call, authorize=authorize)
                if not connected() or _now() >= expires or time.monotonic() >= deadline:
                    self.policy.deny(call)
                    return 'timeout'
                self._observe(after, sequence)
                return self.policy.status(self.origin, session, request['requestId'])
        except (ValueError, TimeoutError) as error:
            # Never retry an uncertain send or reuse a failed command adapter.
            self.policy.deny(call)
            self._failed = True
            return 'timeout' if isinstance(error, TimeoutError) else 'denied'

    async def _control(self, ws, session):
        loss = self._loss

        def connected():
            return (ws.state is State.OPEN and not ws.transport.is_closing() and self._source is not None
                    and loss == self._loss and self._allowed(session))

        sent = 0
        result = None
        self._refresh = 0.0  # New connection: never reuse a previous tab's last revision.
        while connected():
            if result is None and (self._sample != self._sequence or time.monotonic() >= self._refresh):
                sequence = self._sequence
                try:
                    record = await asyncio.wait_for(self.light.read(), 4)
                    if not connected():
                        break
                    if sequence == self._sequence:
                        self._observe(record, sequence)
                except (ValueError, TimeoutError):
                    self._failed = True
                    break
                continue
            if sent != self._revision:
                sent = self._revision
                state = {'type': 'state', 'record': self._record, 'revision': sent, 'until': self.until}
                await asyncio.wait_for(ws.send(json.dumps(state)), 2)
            if result is not None:
                # Publish new evidence before releasing the client's pending state.
                if not connected():
                    break
                await asyncio.wait_for(ws.send(json.dumps(result)), 2)
                if self._failed:
                    break
                result = None
                continue
            try:
                wire = await asyncio.wait_for(ws.recv(), 0.5)
            except TimeoutError:
                continue
            if not connected():
                break
            try:
                request = _command(wire)
            except (TypeError, ValueError):
                await ws.close(1008)
                return
            status = await self._dispatch(request, session, connected)
            result = {'type': 'result', 'requestId': request['requestId'], 'status': status}
        await ws.close(1011 if self._failed or self._source is None or loss != self._loss else 4403)

    async def stream(self, ws):
        if ws.request.path != '/control':
            return await super().stream(ws)
        if self._controlling:
            await ws.close(1008)
            return
        self._controlling = True
        try:
            await self._control(ws, self._cookie(ws.request))
        except (ConnectionClosed, TimeoutError):
            return
        finally:
            self._controlling = False
            self.policy.disconnect()


async def run(args):
    if (os.getuid() == 0 or os.getuid() != os.geteuid() or sys.version_info[:2] != (3, 13)
            or version('websockets') != '15.0.1' or not synchronized()):
        raise ValueError('Check trial account, runtime and clock')
    authority(args.origin)
    if (not re.fullmatch(r'ws://127\.0\.0\.1:[1-9][0-9]{0,4}/api/websocket', args.upstream)
            or not 1 <= args.seconds <= APPROVAL_MS // 1000):
        raise ValueError('Expected a bounded trial with loopback HA')
    _private(args.work)
    if any(args.work.iterdir()):
        raise ValueError('Use a fresh private trial directory')
    for path in (args.cert, args.key, args.token_file, args.command_token_file):
        _private(path.parent)
    _read(args.cert)
    _read(args.key)
    tls = tls_context(args.cert, args.key)
    if compare_digest(_token(args.token_file), _token(args.command_token_file)):
        raise ValueError('Use separate read-only and command credentials')
    _binding(args.package, args.revision, args.target)
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    assert task is not None
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    async with TrialLight(args.upstream, args.command_token_file, args.target) as light:
        gateway = TrialGateway(args.origin, args.package, args.work / 'viewers', light, revision=args.revision)
        validate_source(args.upstream, args.token_file, gateway.roster)
        stop = threading.Event()

        def publish(records):
            loop.call_soon_threadsafe(gateway.publish, records)

        worker = threading.Thread(target=watch, args=(args.upstream, args.token_file, gateway.roster, publish, stop),
                                  daemon=True)
        pair = args.work / 'pair'
        async with (
            gateway.trial(seconds=args.seconds) as code,
            gateway.server(_LOOPBACK, urlsplit(args.origin).port or 443, tls),
        ):
            _create(pair, (code + '\n').encode())
            try:
                worker.start()
                while not gateway.stopped.is_set():
                    if not worker.is_alive() or not gateway.clock_ok() or not await asyncio.to_thread(synchronized):
                        raise RuntimeError('Trial supervision lost')
                    try:
                        await asyncio.wait_for(gateway.stopped.wait(), 10)
                    except TimeoutError:
                        pass
            finally:
                stop.set()
                pair.unlink(missing_ok=True)
                gateway.revoke()
                if worker.is_alive():
                    await asyncio.to_thread(worker.join, 5)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--origin', required=True, help='Canonical HTTPS origin; listener is loopback only')
    parser.add_argument('--upstream', required=True, help='HA ws://127.0.0.1:PORT/api/websocket')
    parser.add_argument('--target', required=True, help='One locally approved opaque display light id')
    parser.add_argument('--revision', required=True, help='Full approved live package SHA-256 revision')
    parser.add_argument('--seconds', type=int, required=True, help='Absolute lifetime from issuance, 1–300; SIGTERM ends early')
    for name, help_text in [('work', 'Empty private directory for new viewers database and one-use pair file'),
                            ('package', 'Verified lights-only live package'), ('cert', 'TLS certificate chain'),
                            ('key', 'Private TLS key'), ('token-file', 'Read-only subscription credential'),
                            ('command-token-file', 'Separate short-lived command credential')]:
        parser.add_argument('--' + name, required=True, type=Path, help=help_text)
    args = parser.parse_args()
    try:
        asyncio.run(run(args))
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    except (*ACCESS_ERRORS, RuntimeError, subprocess.SubprocessError, WebSocketException):
        parser.exit(1, 'Trial stopped. Check private inputs, runtime, clock, TLS and HA connectivity.\n')


if __name__ == '__main__':
    main()
