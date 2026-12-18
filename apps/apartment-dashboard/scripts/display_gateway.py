"""One approved package per HTTPS origin. Viewers have read access only."""

import argparse
import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import re
import sqlite3
import ssl
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from scripts.display_access import Access
from scripts.display_assets import FILES, ROOT, asset
from scripts.display_package import load_live_package
from scripts.display_source import validate_source, watch
from scripts.ha_feed import Roster

COOKIE = '__Host-display'
ACCESS_ERRORS = (ValueError, OSError, sqlite3.Error)
# Even malformed requests may include credentials. Never propagate handshake dumps.
_logger = logging.getLogger(__name__)
_logger.propagate = False
_logger.addHandler(logging.NullHandler())


def authority(origin: str) -> str:
    if not re.fullmatch(r'https://[a-z0-9.-]+(?::[1-9][0-9]{0,4})?', origin):
        raise ValueError('Expected canonical HTTPS origin')
    parsed = urlsplit(origin)
    if parsed.port == 443 or not parsed.hostname or any(
        not re.fullmatch('[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
        for label in parsed.hostname.split('.')
    ):
        raise ValueError('Invalid authority')
    return parsed.netloc


def private_address(address: str) -> str:
    ip = ipaddress.IPv4Address(address)
    if not (ip.is_loopback or any(ip in ipaddress.ip_network(block) for block in
                                  ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))):
        raise ValueError('Bind only to an explicit private interface')
    return str(ip)


def tls_context(cert: Path, key: Path):
    if (key.is_symlink() or not key.is_file() or key.stat().st_uid != os.getuid()
            or key.stat().st_mode & 0o077):
        raise ValueError('Expected private TLS key')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key, password=b'')
    return context


def synchronized():
    # Fail closed on the Pi, including when the time service is unavailable.
    result = subprocess.run(['timedatectl', 'show', '-p', 'NTPSynchronized', '--value'],
                            capture_output=True, timeout=3, check=True)
    return result.stdout.strip() == b'yes'


class Gateway:
    def __init__(self, origin: str, parent: str | None, package: Path, database: Path):
        self.host = authority(origin)
        if parent and (authority(parent) == self.host or urlsplit(parent).hostname == urlsplit(origin).hostname):
            raise ValueError('Use separate hosts for the display and Home Assistant')
        self.origin = origin
        self.parent = parent or "'none'"
        config, plan = load_live_package(package)
        self.roster = Roster({room['id']: room['name'] for room in config['rooms']}, config['devices'])
        self.keys = {d['id'] for d in self.roster.devices}
        self.files = {route: asset(route) for route in FILES}
        if not all(self.files.values()):
            raise ValueError('Incomplete display release')
        roster = json.dumps(config, separators=(',', ':'), allow_nan=False)
        self.files['/roster.json'] = (roster, 'application/json')
        self.files['/plan.svg'] = (plan.decode(), 'image/svg+xml')
        self.pair = (ROOT / 'display/pair.html').read_text()
        self.script = (ROOT / 'display/pair.js').read_text()
        self.access = Access(database)
        revision = hashlib.sha256(plan)
        revision.update(json.dumps([origin, parent, roster]).encode())
        self.access.bind(revision.hexdigest())
        self.offset = time.time() - time.monotonic()
        self.attempts: deque[float] = deque()
        self.frame = 'null'
        self.changed = asyncio.Event()

    def clock_ok(self):
        return abs(time.time() - time.monotonic() - self.offset) < 30

    def publish(self, records):
        # The worker hands us complete projected readings, never raw HA objects.
        if records is None or any(row['id'] not in self.keys for row in records):
            frame = 'null'
        else:
            frame = json.dumps(records, allow_nan=False, separators=(',', ':'))
            if len(frame) > 262144:
                frame = 'null'
        if self.frame != frame:
            self.frame = frame
            self.changed.set()
            self.changed = asyncio.Event()

    def authenticated(self, request):
        values = [field.strip().partition('=')[2] for line in request.headers.get_all('Cookie')
                  for field in line.split(';') if field.strip().startswith(COOKIE + '=')]
        if len(values) != 1 or not self.clock_ok():
            return False
        try:
            return self.access.identify(values[0]) is not None
        except ACCESS_ERRORS:
            return False

    def enroll(self, ws, headers):
        # GET with a non-simple header: no URL parameters, requests from forms or CORS.
        credentials = headers.get_all('Authorization')
        if (headers.get_all('Sec-Fetch-Site') != ['same-origin'] or len(credentials) != 1
                or not re.fullmatch(r'Pair [A-Za-z0-9_-]{22}', credentials[0])):
            return ws.respond(403, 'Denied')
        now = time.monotonic()
        while self.attempts and self.attempts[0] <= now - 60:
            self.attempts.popleft()
        if len(self.attempts) >= 10:
            return ws.respond(429, 'Too many attempts')
        self.attempts.append(now)
        try:
            secret = self.access.redeem(credentials[0][5:])
        except ACCESS_ERRORS:
            return ws.respond(503, 'Unavailable')
        if not secret:
            return ws.respond(403, 'Denied')
        response = ws.respond(200, 'Paired')
        response.headers['Set-Cookie'] = f'{COOKIE}={secret}; Secure; HttpOnly; Path=/; SameSite=Strict'
        return response

    def route(self, ws, request):
        headers = request.headers
        path = request.path
        origins = headers.get_all('Origin')
        if (not self.clock_ok() or headers.get_all('Host') != [self.host]
                or (origins and origins != [self.origin])):
            return ws.respond(403, 'Denied')
        if 'Upgrade' in headers or path == '/v1':
            if (headers.get_all('Upgrade') != ['websocket'] or path != '/v1'
                    or origins != [self.origin] or not self.authenticated(request)):
                return ws.respond(403, 'Denied')
            if len(ws.server.connections) >= 16:
                return ws.respond(503, 'Unavailable')
            return None
        if path == '/pair':
            return self.enroll(ws, headers)
        if path == '/pair.js':
            body, mime = self.script, 'text/javascript'
        elif not self.authenticated(request):
            if path != '/':
                return ws.respond(401, 'Pair this display')
            body, mime = self.pair, 'text/html'
        elif item := self.files.get(path):
            body, mime = item
        else:
            return ws.respond(404, 'Not found')
        response = ws.respond(200, body)
        del response.headers['Content-Type']
        response.headers['Content-Type'] = mime + '; charset=utf-8'
        return response

    def headers(self, ws, request, response):
        ancestors = self.parent if request.path == '/' else "'none'"
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cross-Origin-Resource-Policy'] = 'same-origin'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        if ancestors == "'none'":
            response.headers['X-Frame-Options'] = 'DENY'
        if request.path == '/plan.svg':
            policy = "sandbox; default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
        else:
            policy = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                      f"connect-src 'self' wss://{self.host}/v1; frame-ancestors {ancestors}; "
                      "base-uri 'none'; form-action 'none'; object-src 'none'")
        response.headers['Content-Security-Policy'] = policy

    async def stream(self, ws):
        # A received data message terminates the stream. WebSocket pings are transport only.
        incoming = asyncio.create_task(ws.recv())
        deadline = 0
        signal = self.changed
        try:
            while self.authenticated(ws.request):
                if incoming.done():
                    incoming.result()
                    await ws.close(1008)
                    return
                now = time.monotonic()
                if self.changed is not signal or now >= deadline:
                    signal = self.changed
                    await asyncio.wait_for(ws.send(self.frame), 5)
                    deadline = now + 20
                update = asyncio.create_task(signal.wait())
                try:
                    await asyncio.wait([update, incoming], timeout=min(2, deadline - time.monotonic()),
                                       return_when=asyncio.FIRST_COMPLETED)
                finally:
                    update.cancel()
            await ws.close(4403)
        except (ConnectionClosed, TimeoutError):
            return
        finally:
            incoming.cancel()
            await asyncio.gather(incoming, return_exceptions=True)

    def server(self, address, port, tls):
        return serve(self.stream, private_address(address), port, ssl=tls, process_request=self.route,
                     process_response=self.headers, server_header=None, compression=None, max_size=256,
                     max_queue=1, open_timeout=5, close_timeout=1, ping_interval=15, ping_timeout=10,
                     logger=_logger)


async def run(args):
    if not synchronized():
        raise ValueError('Clock not synchronized')
    tls = tls_context(args.cert, args.key)
    gateway = Gateway(args.origin, args.parent, args.package, args.database)
    validate_source(args.upstream, args.token_file, gateway.roster)
    loop = asyncio.get_running_loop()
    stop = threading.Event()

    def publish(records):
        loop.call_soon_threadsafe(gateway.publish, records)

    worker = threading.Thread(target=watch, args=(args.upstream, args.token_file, gateway.roster, publish, stop),
                              daemon=True)
    async with gateway.server(args.bind, urlsplit(args.origin).port or 443, tls):
        worker.start()
        try:
            while worker.is_alive() and gateway.clock_ok() and await asyncio.to_thread(synchronized):
                await asyncio.sleep(15)
            raise RuntimeError('Clock or subscription worker lost')
        finally:
            stop.set()
            await asyncio.to_thread(worker.join, 5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', required=True, help='Canonical HTTPS display origin')
    parser.add_argument('--parent', help='Exact HTTPS Home Assistant origin; framing denied by default')
    parser.add_argument('--bind', default='127.0.0.1')
    parser.add_argument('--upstream', required=True, help='HA WebSocket URL, without credentials')
    for name in ('package', 'database', 'cert', 'key', 'token-file'):
        parser.add_argument('--' + name, required=True, type=Path)
    try:
        asyncio.run(run(parser.parse_args()))
    except KeyboardInterrupt:
        pass
    except (*ACCESS_ERRORS, RuntimeError, subprocess.SubprocessError):
        parser.exit(1, 'Stopped. Check clock sync, private configuration, TLS and subscription health.\n')


if __name__ == '__main__':
    main()
