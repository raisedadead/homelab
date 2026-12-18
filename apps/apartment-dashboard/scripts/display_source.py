"""Supervise one read-only HA subscription for the protected display."""

import logging
import os
import re
import ssl
import stat
import threading
from collections.abc import Callable
from functools import partial
from ipaddress import ip_address
from pathlib import Path
from time import monotonic

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect, unix_connect

from scripts.ha_feed import Roster, snapshots

# Frame debug logging would include the auth message, registry and raw events.
_logger = logging.getLogger(__name__)
_logger.disabled = True
_PING_INTERVAL = 10
_PING_TIMEOUT = 5
HA_SOCKET = 'unix:///run/display-ha/ha.sock'
_LOOPBACK = 'ws://127.0.0.1:8123/api/websocket'


def _policy(url: str, roster: Roster) -> Roster:
    # Only the HA endpoint. No userinfo, escaped delimiters, query or fragment.
    if url == HA_SOCKET:
        url = _LOOPBACK
    endpoint = re.fullmatch(
        r'(wss?)://([a-zA-Z0-9.-]{1,253}|\[[0-9a-fA-F:.]{2,45}\])(?::([0-9]{1,5}))?/api/websocket', url
    )
    if not endpoint or not 1 <= int(endpoint[3] or '443') <= 65535:
        raise ValueError('Invalid Home Assistant endpoint')
    scheme, host, _ = endpoint.groups()
    if scheme == 'ws' or host.startswith('['):
        try:
            address = ip_address(host.strip('[]'))
        except ValueError:
            raise ValueError('Invalid Home Assistant address') from None
        if (address.version == 6) != host.startswith('[') or (scheme == 'ws' and not address.is_loopback):
            raise ValueError('Use verified TLS outside numeric loopback')

    # Keep only the approved identities and kinds, fixed across all reconnects.
    if not isinstance(roster, Roster) or not 1 <= len(roster.devices) <= 256:
        raise ValueError('A bounded display roster is required')
    fixed = {}
    for device in roster.devices:
        key = device.get('id')
        audio = device.get('audio')
        if (not isinstance(key, str) or not re.fullmatch(r'd[0-9a-f]{12}', key)
                or key in fixed or not isinstance(audio, bool)):
            raise ValueError('Invalid display binding')
        fixed[key] = {'id': key, 'audio': audio}
    return Roster({}, list(fixed.values()))


def _token(path: Path) -> str:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY)
        try:
            info = os.fstat(fd)
            if (stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1
                    and stat.S_IMODE(info.st_mode) in (0o400, 0o600) and 0 < info.st_size <= 4097):
                data = os.read(fd, 4098)
                if len(data) == info.st_size and re.fullmatch(rb'[A-Za-z0-9_.-]{1,4096}\n?', data):
                    return data.rstrip(b'\n').decode('ascii')
        finally:
            os.close(fd)
    except OSError:
        pass  # Never propagate a path from the operating system.
    raise ValueError('Expected a private Home Assistant token file')


def validate_source(url: str, token_file: Path, roster: Roster) -> None:
    """Check local inputs before gateway startup, without contacting HA."""
    _policy(url, roster)
    _token(token_file)


class _Subscription:
    """Allow shutdown during a quiet subscription without losing the HA cursor."""

    def __init__(self, ws, stop):
        self.ws = ws
        self.stop = stop
        self.send = ws.send

    def recv(self, *, timeout):
        deadline = monotonic() + timeout if timeout is not None else None
        while not self.stop.is_set():
            remaining = 0.5 if deadline is None else deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            try:
                return self.ws.recv(timeout=min(remaining, 0.5))
            except TimeoutError:
                continue  # Transport ping/pong, not state changes, proves liveness.
        raise InterruptedError


def _session(url, token_file, roster, stop):
    try:
        token = _token(token_file)
        # The pinned synchronous client rejects redirects. Use system roots and
        # hostname verification without enabling SSLKEYLOGFILE via the environment.
        context = None
        if url.startswith('wss:'):
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.load_default_certs()
        open_stream = (partial(unix_connect, HA_SOCKET.removeprefix('unix://'), uri=_LOOPBACK)
                       if url == HA_SOCKET else partial(connect, url, ssl=context))
        with open_stream(proxy=None, compression=None, logger=_logger,
                         open_timeout=3, close_timeout=1, max_size=4 << 20, max_queue=4,
                         ping_interval=_PING_INTERVAL, ping_timeout=_PING_TIMEOUT) as ws:
            stream = snapshots(_Subscription(ws, stop), token, roster)
            del token
            for _, readings in stream:
                if stop.is_set():
                    return
                yield readings
    except (OSError, ValueError, WebSocketException):
        return  # A failed handshake, invalid feed or lost connection invalidates all readings.


def watch(url: str, token_file: Path, roster: Roster, publish: Callable[[list[dict] | None], None],
          stop: threading.Event) -> None:
    """Publish full projections and one loss marker per outage until stopped."""
    fixed = _policy(url, roster)
    delay = 1
    while not stop.is_set():
        for readings in _session(url, token_file, fixed, stop):
            publish(readings)
            delay = 1
        if stop.is_set():
            return
        if delay == 1:
            publish(None)
        stop.wait(delay)
        delay = min(30, delay * 2)
