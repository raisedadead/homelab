import json
import logging
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from websockets.asyncio.server import serve

from scripts import trial_light
from scripts.display_commands import ServiceCall
from scripts.trial_light import TrialLight

LAMP = {'id': 'reviewed', 'entity_id': 'light.sample', 'platform': 'demo', 'device_id': 'fixture'}
OTHER = {'id': 'other', 'entity_id': 'light.unlisted', 'platform': 'demo'}
DIGEST = sha256(b'reviewed').hexdigest()
KEY = 'd' + DIGEST[:12]


def power(on=True):
    return ServiceCall('light.turn_on' if on else 'light.turn_off', LAMP['entity_id'], {})


class TrialLightTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = root / 'credential'
        self.path.touch(mode=0o600)
        self.path.write_text('fictional')
        server = await self.enterAsyncContext(serve(self.ha, '127.0.0.1', 0, close_timeout=1))
        listener, = server.sockets
        self.url = f'ws://127.0.0.1:{listener.getsockname()[1]}/api/websocket'
        self.entries: list[dict] = [LAMP.copy(), OTHER.copy()]
        self.device = {'id': 'fixture'}
        self.state = {'s': 'off', 'a': {}, 'lc': 1.0, 'c': 'original'}
        self.calls = []
        self.scopes = []
        self.denied = False
        self.delayed = False
        self.report = self.update

    def update(self):
        self.state = {'s': 'on' if self.calls[-1]['service'] == 'turn_on' else 'off',
                      'a': {'brightness': 204}, 'lc': self.state['lc'] + 1, 'c': {'id': f'call{len(self.calls)}'}}

    async def ha(self, ws):
        await ws.send('{"type":"auth_required"}')
        if json.loads(await ws.recv()) != {'type': 'auth', 'access_token': 'fictional'}:
            return
        await ws.send('{"type":"auth_ok"}')
        async for wire in ws:
            cmd = json.loads(wire)
            number = cmd.pop('id')
            kind = cmd.pop('type')
            success = True
            if kind == 'config/entity_registry/list':
                result = self.entries
            elif kind == 'config/device_registry/list':
                result = [self.device]
            elif kind == 'subscribe_entities':
                self.scopes.append(cmd)
                result = None
            elif kind == 'unsubscribe_events':
                result = None
            elif kind == 'call_service':
                self.calls.append(cmd)
                success = not self.denied
                result = {'context': {'id': f'call{len(self.calls)}'}}
            else:
                return
            await ws.send(json.dumps({'type': 'result', 'id': number, 'success': success, 'result': result}))
            if kind == 'subscribe_entities':
                await ws.send(json.dumps({'type': 'event', 'id': number,
                                          'event': {'a': {LAMP['entity_id']: self.state}}}))
                if self.delayed:
                    self.delayed = False
                    self.update()
                    delta = {'c': {LAMP['entity_id']: {'+': {'s': 'on'}}}}
                    await ws.send(json.dumps({'type': 'event', 'id': number, 'event': delta}))
            elif kind == 'call_service' and success:
                self.report()

    def trial(self):
        return TrialLight(self.url, self.path, KEY)

    async def test_only_targeted_power_and_projected_observation_no_replay(self):
        self.enterContext(self.assertNoLogs('websockets.client', logging.DEBUG))
        async with self.trial() as light:
            self.assertEqual(light.light.registry_sha256, DIGEST)
            self.assertEqual(await light.read(), {'id': KEY, 'availability': 'available',
                                                  'on': False, 'brightness': None})
            first = power()
            self.assertEqual(await light.apply(first, authorize=lambda: True),
                             {'id': KEY, 'availability': 'available', 'on': True, 'brightness': 80})
            await light.read()
            self.assertIs((await light.apply(power(False), authorize=lambda: True))['on'], False)
            await light.read()
            with self.assertRaises(ValueError):
                await light.apply(first, authorize=lambda: True)
        self.assertEqual(self.calls, [{'domain': 'light', 'service': name, 'service_data': {},
                                       'target': {'entity_id': 'light.sample'}} for name in ('turn_on', 'turn_off')])
        self.assertEqual(self.scopes, [{'entity_ids': ['light.sample']}] * len(self.scopes))

    async def test_registry_drift_invalidates_approval_before_dispatch(self):
        for field, value in (('id', 'replacement'), ('entity_id', 'light.renamed'), ('platform', 'another'),
                             ('device_id', None), ('hidden_by', 'user'), ('disabled_by', 'integration')):
            self.entries[0] = LAMP.copy()
            with self.subTest(field=field):
                async with self.trial() as light:
                    await light.read()
                    self.entries[0] = {**LAMP, field: value}
                    with self.assertRaises(ValueError):
                        await light.apply(power(), authorize=lambda: True)
        self.assertEqual(self.calls, [])

    async def test_ambiguous_registry_group_scene_or_disabled_device(self):
        for entries in ([LAMP, LAMP], [LAMP, {**OTHER, 'entity_id': 'light.sample'}], [OTHER],
                        [{**LAMP, 'entity_id': 'scene.sample'}], [{**LAMP, 'platform': 'group'}]):
            self.entries = entries
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                async with self.trial() as light:
                    await light.read()
        self.entries = [LAMP]
        self.device['disabled_by'] = 'user'
        with self.assertRaises(ValueError):
            async with self.trial() as light:
                await light.read()
        self.assertEqual(self.scopes, [])

    async def test_changed_or_grouped_observation_never_dispatched(self):
        for fields in ({'a': {'entity_id': ['light.one']}}, {'s': 'unavailable'}, {'s': 'on'},
                       {'lc': 2.0}, {'a': {'assumed_state': True}}):
            with self.subTest(fields=fields):
                previous = self.state
                async with self.trial() as light:
                    await light.read()
                    self.state = {**previous, **fields}
                    with self.assertRaises(ValueError):
                        await light.apply(power(), authorize=lambda: True)
                self.state = previous
        self.assertEqual(self.calls, [])

    async def test_scope_and_final_authorization(self):
        for call in (power(False), ServiceCall('light.toggle', 'light.sample', {}),
                     ServiceCall('light.turn_on', 'light.unlisted', {}),
                     ServiceCall('light.turn_on', 'light.sample', {'brightness_pct': 90})):
            async with self.trial() as light:
                await light.read()
                with self.assertRaises(ValueError):
                    await light.apply(call, authorize=lambda: True)
        async with self.trial() as light:
            await light.read()
            previous = len(self.scopes)
            with self.assertRaises(ValueError):
                await light.apply(power(), authorize=lambda: len(self.scopes) == previous)
        self.assertEqual(self.calls, [])

    async def test_denial_does_not_confirm_or_replay(self):
        self.denied = True
        async with self.trial() as light:
            await light.read()
            with self.assertRaises(ValueError):
                await light.apply(power(), authorize=lambda: True)
            with self.assertRaises(ValueError):
                await light.apply(power(), authorize=lambda: True)
        self.assertEqual(len(self.calls), 1)

    async def test_matching_power_with_stale_timestamp_wrong_context_or_rebound_entity(self):
        def stale():
            self.update()
            self.state['lc'] -= 1

        def unrelated():
            self.update()
            self.state['c'] = 'wall-switch'

        def replaced():
            self.update()
            self.entries[0]['id'] = 'replacement'

        for report in (stale, unrelated, replaced):
            with self.subTest(report=report.__name__):
                self.report = report
                self.state['s'] = 'off'
                async with self.trial() as light:
                    await light.read()
                    with self.assertRaises(ValueError):
                        await light.apply(power(), authorize=lambda: True)
        self.assertEqual(len(self.calls), 3)

    async def test_delayed_change_racing_snapshot_requires_fresh_observation(self):
        def delay():
            self.delayed = True

        self.report = delay
        async with self.trial() as light:
            await light.read()
            self.assertEqual(await light.apply(power(), authorize=lambda: True),
                             {'id': KEY, 'availability': 'available', 'on': True, 'brightness': 80})
        self.assertEqual(len(self.calls), 1)

    async def test_ack_without_feedback_times_out_never_reissues(self):
        self.report = lambda: None
        async with self.trial() as light:
            await light.read()
            with patch.object(trial_light, 'REQUEST_MS', 500), self.assertRaises(TimeoutError):
                await light.apply(power(), authorize=lambda: True)
        self.assertEqual(len(self.calls), 1)

    async def test_no_remote_auth_or_insecure_token_storage(self):
        for url in ('wss://example.org/api/websocket', self.url + '?extra', 'ws://localhost:8123/api/websocket'):
            with self.assertRaises(ValueError):
                TrialLight(url, self.path, KEY)
        self.path.chmod(0o640)
        with self.assertRaises(ValueError):
            async with self.trial() as light:
                await light.read()
        self.assertEqual(self.scopes, [])
