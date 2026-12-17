"""Open a temporary read-only apartment monitor on this Mac. No HTTP server."""

import hashlib
import json
import logging
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from websockets.exceptions import ConnectionClosed, WebSocketException
from websockets.sync.client import unix_connect
from websockets.sync.server import serve
from websockets.typing import Origin

from scripts.ha_feed import snapshots
from scripts.offline import ROOT, illustration, page

LIFETIME = 3600
SSH = ['ssh', '-T', '-oBatchMode=yes', '-oStrictHostKeyChecking=yes', '-oConnectTimeout=5',
       '-W', '127.0.0.1:8123']


@contextmanager
def upstream(target):
    # The decrypted token never crosses a local listening port or enters ssh's environment.
    local, remote = socket.socketpair()
    with local, remote, subprocess.Popen([*SSH, target], stdin=remote.fileno(), stdout=remote.fileno(),
                                         stderr=subprocess.DEVNULL) as ssh:
        remote.close()
        try:
            with unix_connect(uri='ws://localhost:8123/api/websocket', sock=local,
                              ping_interval=10, ping_timeout=10, close_timeout=2) as ws:
                yield ws
        finally:
            ssh.terminate()


class Monitor:
    def __init__(self):
        self.key = secrets.token_urlsafe(32)
        self.latest = 'null'
        self.clients = set()
        self.lock = threading.Lock()
        self.joined = threading.Event()

    def subscribe(self, ws):
        try:
            key = ws.recv(timeout=5)
            if not isinstance(key, str) or not secrets.compare_digest(key.encode(), self.key.encode()):
                ws.close(1008)
                return
            # The first send and registration are atomic relative to publication.
            with self.lock:
                ws.send(self.latest)
                self.clients.add(ws)
                self.joined.set()
            ws.recv()  # No client messages are legal after authentication.
            ws.close(1008)
        except (ConnectionClosed, TimeoutError):
            return
        finally:
            with self.lock:
                self.clients.discard(ws)

    def publish(self, records):
        data = json.dumps(records, allow_nan=False, separators=(',', ':'))
        with self.lock:
            if data == self.latest:
                return
            self.latest = data
            for client in self.clients:
                try:
                    client.send(data)
                except ConnectionClosed:
                    continue  # The receiver removes the closed client.

    @contextmanager
    def listen(self):
        def check(ws, request):
            if request.path != '/v1' or request.headers.get_all('Host') != [f'127.0.0.1:{port}']:
                return ws.respond(403, 'Forbidden')

        # file: has an opaque origin. 'null' is only a filter, never proof of identity.
        server = serve(self.subscribe, '127.0.0.1', 0, origins=[Origin('null')], process_request=check,
                       compression=None, max_size=128, open_timeout=5, close_timeout=1,
                       logger=logging.getLogger('apartment.monitor'))
        port = server.socket.getsockname()[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield port
        finally:
            server.shutdown()
            thread.join()
            with self.lock:
                clients = list(self.clients)
            for client in clients:
                client.close()


def bundle():
    return subprocess.check_output(['bun', 'build', 'preview/personal.js', '--target', 'browser', '--minify'],
                                   cwd=ROOT, text=True)


def document(roster, drawing, script, port, key):
    data = {'roomNames': roster.room_names, 'devices': roster.devices,
            'drawing': hashlib.sha256(drawing).hexdigest(),
            'plan': illustration(json.loads(drawing), roster.room_names),
            'live': {'port': port, 'key': key, 'expires': int((time.time() + LIFETIME) * 1000)}}
    return page(data, script, monitor_port=port)


def stream(target, token):
    roster = None
    delay = 1
    while True:
        try:
            with upstream(target) as ws:
                for current, records in snapshots(ws, token, roster):
                    roster = current
                    delay = 1
                    yield roster, records
        except (OSError, WebSocketException):
            if roster is None:
                raise
            yield roster, None
            time.sleep(delay)
            delay = min(30, delay * 2)


@contextmanager
def temporary_page(work, html):
    # A stable file URL keeps room pins tied to the drawing across sessions.
    path = work / 'monitor.html'
    with open(path, 'x', opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
        try:
            out.write(html)
            out.flush()
            yield path
        finally:
            path.unlink(missing_ok=True)


def stop(*_):
    raise SystemExit(0)


def main():
    token = os.environ.pop('HASS_TOKEN', '')
    if not token or token.startswith('op://') or len(sys.argv) != 3:
        sys.exit('Run via op run with a verified SSH target and private work directory.')
    work = Path(sys.argv[2]).resolve(strict=True)
    if work.is_relative_to(ROOT.parents[1]) or work.stat().st_mode & 0o077 or work.stat().st_uid != os.getuid():
        sys.exit('Use your own private directory outside the checkout (0700).')
    os.umask(0o077)
    # Never put handshake details, protocol frames or upstream errors in a transcript.
    logging.disable(logging.CRITICAL)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(LIFETIME)
    script = bundle()
    drawing = (work / 'illustration.json').read_bytes()
    monitor = Monitor()
    source = stream(sys.argv[1], token)
    try:
        roster, initial = next(source)
        monitor.publish(initial)
        with monitor.listen() as port, temporary_page(
            work, document(roster, drawing, script, port, monitor.key)
        ) as path:
            subprocess.run(['open', str(path)], check=True)
            if not monitor.joined.wait(timeout=60):
                sys.exit('No browser authenticated within one minute. Preview closed.')
            speakers = sum(bool(d.get('audio')) for d in roster.devices)
            print(f'Read-only browser connected: {len(roster.devices) - speakers} lights, '
                  f'{speakers} speakers. Expires in one hour.', flush=True)
            for _, records in source:
                monitor.publish(records)
    finally:
        source.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, WebSocketException, subprocess.CalledProcessError) as error:
        sys.exit(f'Monitor stopped ({type(error).__name__}). Check SSH, authorization and private inputs.')
