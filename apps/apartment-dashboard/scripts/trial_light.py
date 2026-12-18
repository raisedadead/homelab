"""Single-use, native loopback HA connection for an operator-approved light trial."""

import asyncio
import json
import logging
import math
import re
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from scripts.display_commands import REQUEST_MS, Light, ServiceCall
from scripts.display_package import _private
from scripts.display_source import _policy, _token
from scripts.ha_feed import Roster, _patch, _record

_logger = logging.getLogger(__name__)
_logger.disabled = True  # Even debug frames would expose the login and registry.


class _Direct(connect):
    def process_redirect(self, exc: Exception) -> Exception:
        return exc  # The asyncio client otherwise follows redirects before auth.


@dataclass(frozen=True, repr=False, slots=True)
class _Observation:
    record: dict
    changed: float
    context: str


def _context(value) -> str:
    if isinstance(value, dict):
        value = value.get('id')
    if not isinstance(value, str) or not value:
        raise ValueError('Missing HA context')
    return value


def _eligible(entry):
    return entry.get('disabled_by') is None and entry.get('hidden_by') is None


class TrialLight:
    """One serialized owner. Check light.registry_sha256 against the package before approval."""

    def __init__(self, upstream: str, token_file: Path, target_id: str):
        _policy(upstream, Roster({}, [{'id': target_id, 'audio': False}]))
        if not re.fullmatch(r'ws://127\.0\.0\.1:[0-9]+/api/websocket', upstream):
            raise ValueError('Expected native loopback Home Assistant')
        self._upstream = upstream
        self._token_file = token_file
        self._target = target_id
        self._number = 0
        self._ready = False
        self._sample: _Observation | None = None
        self._used: dict[int, ServiceCall] = {}

    async def __aenter__(self):
        if self._number:
            raise ValueError('Trial already started')
        try:
            _private(self._token_file.parent)
            token = _token(self._token_file)
            self._ws = await _Direct(self._upstream, proxy=None, compression=None, logger=_logger,
                                     open_timeout=3, close_timeout=1, max_size=4 << 20, max_queue=4)
        except (OSError, ValueError, WebSocketException):
            raise ValueError('Cannot open private Home Assistant connection') from None
        self._ready = True
        try:
            async with self._transaction():
                await self._receive('auth_required')
                await self._ws.send(json.dumps({'type': 'auth', 'access_token': token}))
                del token
                await self._receive('auth_ok')
                self.light, self._platform, self._device = await self._resolve()
            return self
        finally:
            if not self._ready:
                await self._ws.close()

    async def __aexit__(self, *exc):
        self._ready = False
        await self._ws.close()

    @asynccontextmanager
    async def _transaction(self):
        # Never queue, reconnect or continue after a cancelled/uncertain exchange.
        if not self._ready:
            raise ValueError('Trial connection not ready')
        self._ready = False
        try:
            async with asyncio.timeout(REQUEST_MS / 1000):
                yield
        except TimeoutError:
            raise
        except (KeyError, TypeError, ValueError, RecursionError, OverflowError, OSError, WebSocketException):
            raise ValueError('Home Assistant trial rejected') from None
        self._ready = True

    async def _receive(self, kind: str, number: int | None = None) -> dict:
        message = json.loads(await self._ws.recv())
        if (not isinstance(message, dict) or message.get('type') != kind
                or type(message.get('id')) is not type(number) or message.get('id') != number):
            raise ValueError('Unexpected Home Assistant response')
        return message

    async def _request(self, kind: str, **fields):
        self._number += 1
        await self._ws.send(json.dumps({'id': self._number, 'type': kind, **fields}))
        reply = await self._receive('result', self._number)
        if reply.get('success') is not True:
            raise ValueError('Home Assistant denied request')
        return reply.get('result')

    async def _resolve(self):
        entries = await self._request('config/entity_registry/list')
        if not isinstance(entries, list):
            raise TypeError('Invalid registry')
        match = None
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get('id'), str):
                raise TypeError('Invalid registry entry')
            digest = sha256(entry['id'].encode()).hexdigest()
            if 'd' + digest[:12] == self._target:
                if match is not None:
                    raise ValueError('Ambiguous registry identity')
                match = entry, digest
        if match is None:
            raise ValueError('Missing registry identity')
        entry, digest = match
        light = Light(self._target, digest, True, False, entry['id'], entry['entity_id'])
        platform = entry['platform']
        if (not _eligible(entry) or not isinstance(platform, str) or not re.fullmatch('[a-z0-9_]+', platform)
                or platform in ('group', 'scene', 'template')
                or sum(row.get('entity_id') == light.entity_id for row in entries) != 1):
            raise ValueError('Not an individual light')
        device = entry.get('device_id')
        if device is not None:
            devices = await self._request('config/device_registry/list')
            if (not isinstance(device, str) or not device or not isinstance(devices, list)
                    or not all(isinstance(row, dict) for row in devices)):
                raise ValueError('Invalid device registry')
            bound, = (row for row in devices if row.get('id') == device)
            if not _eligible(bound):
                raise ValueError('Disabled device')
        return light, platform, device

    async def _check_binding(self):
        if await self._resolve() != (self.light, self._platform, self._device):
            raise ValueError('Trial binding changed')

    def _project(self, message: dict) -> _Observation:
        added = message['event']['a'][self.light.entity_id]
        if not isinstance(added, dict) or not isinstance(added.get('a'), dict):
            raise TypeError('Missing light attributes')
        attrs = added['a']
        if ('entity_id' in attrs or 'entity_ids' in attrs or 'group_members' in attrs
                or attrs.get('is_hue_group') or attrs.get('is_group') or attrs.get('assumed_state')):
            raise ValueError('Not an observed individual light')
        changed = added['lc']
        if type(changed) not in (int, float) or not math.isfinite(changed) or changed <= 0:
            raise ValueError('Missing state timestamp')
        state = {}
        _patch(state, False, added, {})
        return _Observation(_record(self.light.id, False, state), changed, _context(added['c']))

    async def _snapshot(self, before: _Observation | None = None) -> _Observation:
        # Read only this entity. A delayed report can race an immediate
        # unsubscribe, so wait for its delta and fetch a new full observation.
        while True:
            await self._request('subscribe_entities', entity_ids=[self.light.entity_id])
            subscription = self._number
            sample = self._project(await self._receive('event', subscription))
            if sample == before:
                await self._receive('event', subscription)
            else:
                # An interleaved delta during the last registry check invalidates
                # the observation rather than authorizing a stale dispatch.
                await self._check_binding()
            await self._request('unsubscribe_events', subscription=subscription)
            if sample != before:
                return sample

    async def _current(self):
        await self._check_binding()
        return await self._snapshot()

    async def read(self) -> dict:
        async with self._transaction():
            self._sample = await self._current()
            return self._sample.record

    async def apply(self, call: ServiceCall, *, authorize: Callable[[], bool]) -> dict:
        async with self._transaction():
            if (id(call) in self._used or call.entity_id != self.light.entity_id or call.data != {}
                    or call.service not in ('light.turn_on', 'light.turn_off')):
                raise ValueError('Invalid trial command')
            self._used[id(call)] = call
            before = await self._current()
            desired = call.service == 'light.turn_on'
            power = before.record.get('on')
            if before != self._sample or type(power) is not bool or power == desired:
                raise ValueError('Changed, unavailable or already at target')
            self._sample = None
            if authorize() is not True:
                raise ValueError('Trial no longer authorized')
            result = await self._request('call_service', domain='light', service=call.service.removeprefix('light.'),
                                         target={'entity_id': self.light.entity_id}, service_data={})
            if not isinstance(result, dict):
                raise TypeError('Invalid service acknowledgement')
            context = _context(result['context'])
            if context == before.context:
                raise ValueError('Reused service context')
            after = await self._snapshot(before)
            if after.changed <= before.changed or after.context != context:
                raise ValueError('No fresh service observation')
            return after.record
