"""Offline light policy proof. No transport, retries or command route.

One serialized owner supplies verified package bindings joined to the current
registry, explicit approvals and trusted per-light observations. Replace the
policy on registry or package changes. Only status strings are client-facing.
"""

import re
import time
from collections import deque
from dataclasses import InitVar, dataclass, field
from hashlib import sha256

from scripts.display_access import Access
from scripts.display_gateway import ACCESS_ERRORS, authority

FRESH_MS = 45_000
REQUEST_MS = 5_000
APPROVAL_MS = 300_000
RATE = 16
_FIELDS = {'requestId', 'id', 'revision', 'expires', 'change'}
_ARGUMENT = {'brightness': 'brightness_pct', 'kelvin': 'color_temp_kelvin', 'rgb': 'rgb_color'}


def _now() -> int:
    return int(time.time() * 1000)


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


@dataclass(frozen=True, slots=True, repr=False)
class Light:
    """Package binding plus an independently resolved registry entry and supported ranges."""

    id: str
    registry_sha256: str
    verified: bool
    audio: bool
    registry_id: InitVar[str]
    entity_id: str
    brightness: bool = False
    kelvin: tuple[int, int] | None = None
    rgb: bool = False

    def __post_init__(self, registry_id):
        if (self.verified is not True or self.audio is not False or not isinstance(registry_id, str)
                or not re.fullmatch('[a-zA-Z0-9_-]{1,128}', registry_id)
                or self.registry_sha256 != sha256(registry_id.encode()).hexdigest()
                or self.id != 'd' + self.registry_sha256[:12] or not isinstance(self.entity_id, str)
                or not re.fullmatch(r'light\.[a-z0-9_]{1,249}', self.entity_id) or self.entity_id == 'light.all'):
            raise ValueError('Unverified light binding')
        limits = self.kelvin
        if (type(self.brightness) is not bool or type(self.rgb) is not bool
                or limits is not None and (not isinstance(limits, tuple) or len(limits) != 2
                                           or not _integer(limits[0], 1000, 10_000)
                                           or not _integer(limits[1], limits[0], 10_000))):
            raise ValueError('Invalid light capabilities')

    def valid(self, key, value):
        if key == 'on':
            return type(value) is bool
        if key == 'brightness':
            return self.brightness and _integer(value, 1, 100)
        if key == 'kelvin':
            return self.kelvin is not None and _integer(value, *self.kelvin)
        return (key == 'rgb' and self.rgb and isinstance(value, list) and len(value) == 3
                and all(_integer(channel, 0, 255) for channel in value))


@dataclass(frozen=True, slots=True, repr=False)
class ServiceCall:
    """Server-only result. An accepted call is never itself confirmation."""

    service: str
    entity_id: str
    data: dict


@dataclass(slots=True, repr=False)
class _Client:
    session_digest: bytes
    until: int = 0
    scopes: dict[str, frozenset[str]] = field(default_factory=dict)
    results: dict[str, str] = field(default_factory=dict)
    attempts: deque[int] = field(default_factory=lambda: deque(maxlen=RATE))


@dataclass(slots=True, repr=False)
class _Pending:
    client: _Client
    request_id: str
    started: int
    expires: int
    key: str
    value: object
    call: ServiceCall


class CommandPolicy:
    def __init__(self, access: Access, origin: str, lights: list[Light]):
        authority(origin)
        self._access = access
        self._origin = origin
        self._lights = {light.id: light for light in lights}
        if not (1 <= len(lights) <= 256 and len(self._lights) == len(lights) == len({d.entity_id for d in lights})):
            raise ValueError('Expected distinct approved lights')
        self._clients: dict[str, _Client] = {}
        self._pending: dict[str, _Pending] = {}
        self._revision = dict.fromkeys(self._lights, 0)
        self._sampled: dict[str, int] = {}
        self._blocked = dict.fromkeys(self._lights, 'offline')
        self._loss = 0

    def approve(self, session: str, scopes: dict[str, frozenset[str]], until: int) -> None:
        """Operator only. Pairing or being visible never grants command access."""
        viewer = self._access.identify(session)
        now = _now()
        if not viewer or not _integer(until, now + 1, now + APPROVAL_MS) or not scopes:
            raise ValueError('Invalid approval')
        for target, ops in scopes.items():
            light = self._lights.get(target)
            # Every detail setter also turns the light on.
            if (not light or not isinstance(ops, frozenset) or 'on' not in ops
                    or not ops <= {'on', 'brightness', 'kelvin', 'rgb'}
                    or any(not getattr(light, op) for op in ops - {'on'})):
                raise ValueError('Invalid approval scope')
        self.revoke(viewer)
        digest = sha256(session.encode()).digest()
        client = self._clients.get(viewer)
        if not client or client.session_digest != digest:
            client = self._clients[viewer] = _Client(digest)
        client.scopes = scopes.copy()
        client.until = until

    def _finish(self, target, status):
        pending = self._pending.pop(target)
        pending.client.results[pending.request_id] = status

    def revoke(self, viewer: str) -> None:
        if client := self._clients.get(viewer):
            client.scopes.clear()
            for target, pending in list(self._pending.items()):
                if pending.client is client:
                    self._finish(target, 'denied')

    def disconnect(self) -> None:
        self._loss = _now()
        for target in list(self._pending):
            self._finish(target, 'offline')
        self._blocked = dict.fromkeys(self._lights, 'offline')

    def deny(self, call: ServiceCall) -> None:
        """A late service error cannot fail the next command on the same light."""
        self._expire(_now())
        for target, pending in self._pending.items():
            if pending.call is call:
                self._finish(target, 'denied')
                return

    def _expire(self, now):
        if self._pending:
            for target, pending in list(self._pending.items()):
                if now >= pending.expires:
                    self._finish(target, 'timeout')

    def observe(self, record: dict, revision: int, sampled: int) -> None:
        """New authoritative light event, not a repeated stream heartbeat. Times are epoch ms."""
        now = _now()
        self._expire(now)
        target = record['id']
        light = self._lights.get(target)
        if not light or type(revision) is not int or revision <= self._revision[target]:
            return
        if not _integer(sampled, max(self._loss, self._sampled.get(target, 0)), now):
            return
        self._revision[target] = revision
        self._sampled[target] = sampled
        pending = self._pending.get(target)
        if pending and sampled < pending.started:
            return  # An event already in flight cannot confirm this request.
        if now - sampled >= FRESH_MS:
            self._blocked[target] = 'stale'
        elif record.get('availability') != 'available' or type(record.get('on')) is not bool:
            self._blocked[target] = 'unavailable'
        else:
            self._blocked.pop(target, None)
        if pending:
            actual = record.get(pending.key)
            match = (light.valid(pending.key, actual) and actual == pending.value
                     and (pending.key == 'on' or record.get('on') is True))
            self._finish(target, self._blocked.get(target, 'confirmed' if match else 'contradicted'))

    def _client(self, origin, session):
        if origin != self._origin:
            return None
        try:
            viewer = self._access.identify(session)
        except ACCESS_ERRORS:
            return None
        client = self._clients.get(viewer) if viewer else None
        now = _now()
        self._expire(now)
        if (client and client.scopes and now < client.until
                and client.session_digest == sha256(session.encode()).digest()):
            return client
        return None

    def status(self, origin: str, session: str, request_id: str) -> str:
        client = self._client(origin, session)
        if not client or not isinstance(request_id, str):
            return 'denied'
        return client.results.get(request_id, 'denied')

    def submit(self, origin: str, session: str, request: object) -> tuple[str, ServiceCall | None]:
        client = self._client(origin, session)
        if not client:
            return 'denied', None
        if not isinstance(request, dict) or request.keys() != _FIELDS:
            return 'invalid', None
        token = request['requestId']
        if not isinstance(token, str) or not re.fullmatch('[a-zA-Z0-9_-]{1,64}', token):
            return 'invalid', None
        if token in client.results:
            return 'duplicate', None
        # Remember refused attempts too. Bound memory per pairing even under a flood.
        if len(client.results) >= RATE * APPROVAL_MS // 1000:
            return 'rate', None
        status, call = self._evaluate(client, request, _now())
        client.results[token] = status
        return status, call

    def _evaluate(self, client: _Client, request: dict, now: int) -> tuple[str, ServiceCall | None]:
        if len(client.attempts) == RATE and now - client.attempts[0] < 1000:
            return 'rate', None
        client.attempts.append(now)
        target, change = request['id'], request['change']
        if not isinstance(target, str) or target not in client.scopes:
            return 'denied', None
        if not isinstance(change, dict) or len(change) != 1:
            return 'invalid', None
        key, value = next(iter(change.items()))
        light = self._lights[target]
        if key not in client.scopes[target]:
            return 'denied', None
        if not light.valid(key, value):
            return 'invalid', None
        expires = request['expires']
        if not _integer(expires, now + 1, min(client.until, now + REQUEST_MS)):
            return 'expired', None
        if target in self._pending:
            return 'busy', None
        if target in self._blocked:
            return self._blocked[target], None
        revision = request['revision']
        if (type(revision) is not int or revision != self._revision[target]
                or not 0 <= now - self._sampled[target] < FRESH_MS):
            return 'stale', None
        service = 'light.turn_off' if value is False else 'light.turn_on'
        data = {} if key == 'on' else {_ARGUMENT[key]: value.copy() if isinstance(value, list) else value}
        call = ServiceCall(service, light.entity_id, data)
        expected = value.copy() if isinstance(value, list) else value
        self._pending[target] = _Pending(client, request['requestId'], now, expires, key, expected, call)
        self._blocked[target] = 'stale'  # Never reuse an uncertain revision, even after timeout.
        return 'pending', call
