"""Loopback HTTPS/WSS with fictional observations and controllable HA send boundaries."""

import asyncio
import json
import socket
import tempfile
import time
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus
from websockets.typing import Origin

from scripts.display_access import Access
from scripts.display_commands import Light
from scripts.display_package import _encode
from scripts.display_trial import TrialGateway
from scripts.trial_light import TrialLight
from tests.gateway_lab import HOST, LOOPBACK, certificates, package_for
from tests.test_display_commands import binding


class Lamp(TrialLight):
    def __init__(self):
        self.light = Light(**binding('desk'))
        self.record = {'id': self.light.id, 'availability': 'available', 'on': False}
        self.report = self.record | {'on': True}
        self.ready = asyncio.Event()
        self.resume = asyncio.Event()
        self.resume.set()
        self.sent = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.checked = asyncio.Event()
        self.calls = []

    async def read(self):
        return self.record

    async def apply(self, call, *, authorize):
        self.ready.set()
        await self.resume.wait()
        allowed = authorize()
        self.checked.set()
        if not allowed:
            raise ValueError('Authorization lost')
        self.calls.append(call)
        self.sent.set()
        await self.release.wait()
        self.record = self.report
        return self.report


async def message(ws):
    return json.loads(await asyncio.wait_for(ws.recv(), 2))


class TrialTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.tls, cls.client, _ = certificates(Path(directory.name).resolve())

    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.package = package_for(self.work, 'desk')
        self.revision = json.loads((self.package / 'manifest.json').read_bytes())['revision']
        self.lamp = Lamp()
        with socket.socket() as reserved:
            reserved.bind((LOOPBACK, 0))
            self.port = reserved.getsockname()[1]
        self.host = f'{HOST}:{self.port}'
        self.origin = f'https://{self.host}'
        self.database = self.work / 'viewers'

    def gateway(self):
        return TrialGateway(self.origin, self.package, self.database, self.lamp, revision=self.revision)

    async def start(self, seconds=60):
        self.gateway_under_test = gateway = self.gateway()
        gateway.publish([self.lamp.record])
        code = await self.enterAsyncContext(gateway.trial(seconds=seconds))
        await self.enterAsyncContext(gateway.server(LOOPBACK, self.port, self.tls))
        return code

    async def get(self, path, extra='', host=None):
        reader, writer = await asyncio.open_connection(LOOPBACK, self.port, ssl=self.client, server_hostname=HOST)
        try:
            writer.write(f'GET {path} HTTP/1.1\r\nHost: {host or self.host}\r\n{extra}Connection: close\r\n\r\n'.encode())
            response = (await asyncio.wait_for(reader.read(), 2)).decode()
            return int(response.split(' ', 2)[1]), response
        finally:
            writer.close()
            await writer.wait_closed()

    def pairing(self, code):
        return f'Sec-Fetch-Site: same-origin\r\nAuthorization: Pair {code}\r\n'

    async def pair(self, code):
        status, response = await self.get('/pair', self.pairing(code))
        self.assertEqual(status, 200)
        self.assertIn('; Secure; HttpOnly; Path=/; SameSite=Strict', response)
        return response.split('Set-Cookie: ')[1].split(';')[0]

    def stream(self, cookie, *, path='/control', origin=None, host=None):
        return connect(f'wss://{host or self.host}{path}', host=LOOPBACK, port=self.port,
                       proxy=None, server_hostname=HOST, ssl=self.client, origin=Origin(origin or self.origin),
                       additional_headers={'Cookie': cookie})

    async def denied(self, cookie, **options):
        with self.assertRaises(InvalidStatus) as error:
            async with self.stream(cookie, **options):
                self.fail('Unexpected upgrade')
        self.assertEqual(error.exception.response.status_code, 403)

    async def control(self):
        cookie = await self.pair(await self.start())
        ws = await self.enterAsyncContext(self.stream(cookie))
        frame = await message(ws)
        self.assertEqual(frame['record'], self.lamp.record)
        return ws, self.request(frame), cookie

    def request(self, frame, request_id='first', on=True):
        return {'requestId': request_id, 'id': self.lamp.light.id, 'revision': frame['revision'],
                'expires': int(time.time() * 1000) + 4000, 'change': {'on': on}}

    async def test_exact_pair_only_no_session_transfer_or_command_on_v1(self):
        code = await self.start()
        operator = Access(self.database)
        passive = await self.pair(operator.issue('other', 60))
        await self.denied(passive)
        self.assertNotIn('/trial.js', (await self.get('/', f'Cookie: {passive}\r\n'))[1])
        self.assertEqual((await self.get('/pair', self.pairing(code), 'other.test'))[0], 403)
        self.assertEqual((await self.get('/pair', self.pairing(code) + 'Origin: null\r\n'))[0], 403)
        cookie = await self.pair(code)
        self.assertEqual((await self.get('/pair', self.pairing(code)))[0], 403)
        auth = f'Cookie: {cookie}\r\n'
        status, index = await self.get('/', auth)
        self.assertEqual(status, 200)
        self.assertIn('/trial.js', index)
        self.assertIn(f'wss://{self.host}/control', index)
        self.assertIn("frame-ancestors 'none'", index)
        self.assertEqual((await self.get('/bindings.json', auth))[0], 404)
        for path in ('/trial.js', '/light-controls.js', '/light-controls.css'):
            self.assertEqual((await self.get(path))[0], 401)
            self.assertEqual((await self.get(path, auth))[0], 200)
        await self.denied('')
        await self.denied(cookie, origin='null')
        await self.denied(cookie, host='other.example.test')
        await self.denied(f'{cookie}; {cookie}')
        await self.denied(cookie, path='/control?extra')
        async with self.stream(cookie, path='/v1') as ws:
            self.assertEqual(await message(ws), [self.lamp.record])
            await ws.send('{"on":true}')
            await asyncio.wait_for(ws.wait_closed(), 2)
            self.assertEqual(ws.close_code, 1008)
        replacement = await self.pair(operator.issue('trial', 60))
        await self.denied(cookie)
        await self.denied(replacement)
        self.assertFalse(self.lamp.calls)

    async def test_replay_external_change_and_authoritative_confirmation(self):
        ws, request, cookie = await self.control()
        await self.denied(cookie)
        await ws.send(json.dumps(request))
        update = await message(ws)
        self.assertEqual(update['record'], self.lamp.report)
        self.assertGreater(update['revision'], request['revision'])
        self.assertEqual(await message(ws), {'type': 'result', 'requestId': 'first', 'status': 'confirmed'})
        self.assertEqual([call.service for call in self.lamp.calls], ['light.turn_on'])
        await ws.send(json.dumps(request))
        self.assertEqual((await message(ws))['status'], 'duplicate')
        self.lamp.record = self.lamp.record | {'on': False}
        self.gateway_under_test.publish([self.lamp.report])
        self.gateway_under_test.publish([self.lamp.record])
        change = await message(ws)
        self.assertFalse(change['record']['on'])
        await ws.send(json.dumps(self.request(update, 'old', False)))
        self.assertEqual((await message(ws))['status'], 'stale')
        self.assertEqual(len(self.lamp.calls), 1)

    async def test_drift_during_preflight_refreshes_without_sending(self):
        ws, request, _ = await self.control()
        self.lamp.record = self.lamp.record | {'on': True}
        await ws.send(json.dumps(request))
        self.assertEqual((await message(ws))['record'], self.lamp.record)
        self.assertEqual((await message(ws))['status'], 'stale')
        await ws.send(json.dumps(request))
        self.assertEqual((await message(ws))['status'], 'duplicate')
        self.assertFalse(self.lamp.calls)

    async def test_feed_event_in_flight_cannot_confirm_command(self):
        ws, request, _ = await self.control()
        self.lamp.release.clear()
        await ws.send(json.dumps(request))
        await asyncio.wait_for(self.lamp.sent.wait(), 2)
        self.gateway_under_test.publish([self.lamp.report])
        self.lamp.report = self.lamp.record
        self.lamp.release.set()
        self.assertFalse((await message(ws))['record']['on'])
        self.assertEqual((await message(ws))['status'], 'contradicted')

    async def test_revocation_before_actual_send(self):
        ws, request, cookie = await self.control()
        self.lamp.resume.clear()
        await ws.send(json.dumps(request))
        await asyncio.wait_for(self.lamp.ready.wait(), 2)
        Access(self.database).revoke('trial')
        self.lamp.resume.set()
        await asyncio.wait_for(ws.wait_closed(), 2)
        self.assertFalse(self.lamp.calls)
        self.assertEqual((await self.get('/roster.json', f'Cookie: {cookie}\r\n'))[0], 401)

    async def test_disconnect_before_actual_send(self):
        ws, request, _ = await self.control()
        self.lamp.resume.clear()
        await ws.send(json.dumps(request))
        await asyncio.wait_for(self.lamp.ready.wait(), 2)
        await ws.close()
        self.lamp.resume.set()
        await asyncio.wait_for(self.lamp.checked.wait(), 2)
        self.assertFalse(self.lamp.calls)

    async def test_feed_loss_and_return_during_apply_still_invalidates_request(self):
        ws, request, cookie = await self.control()
        self.lamp.release.clear()
        await ws.send(json.dumps(request))
        await asyncio.wait_for(self.lamp.sent.wait(), 2)
        self.gateway_under_test.publish(None)
        self.gateway_under_test.publish([self.lamp.report])
        self.lamp.release.set()
        await asyncio.wait_for(ws.wait_closed(), 2)
        self.assertEqual(ws.close_code, 1011)
        async with self.stream(cookie) as fresh:
            self.assertEqual((await message(fresh))['record'], self.lamp.report)
            await fresh.send(json.dumps(request))
            self.assertEqual((await message(fresh))['status'], 'duplicate')
        self.assertEqual(len(self.lamp.calls), 1)

    async def test_late_pair_does_not_extend_deadline(self):
        code = await self.start(seconds=10)
        until = self.gateway_under_test.until
        with patch('time.time', return_value=(until - 2000) / 1000) as clock:
            cookie = await self.pair(code)
            async with self.stream(cookie) as ws:
                frame = await message(ws)
                self.assertEqual(frame['until'], until)
                request = self.request(frame)
                await ws.send(json.dumps(request))
                self.assertEqual((await message(ws))['status'], 'expired')
                clock.return_value = until / 1000
                await ws.send(json.dumps(request))
                await asyncio.wait_for(ws.wait_closed(), 2)
                self.assertEqual(ws.close_code, 4403)
        self.assertFalse(self.lamp.calls)

    async def test_strict_command_frames(self):
        cookie = await self.pair(await self.start())
        for wire, code in [(b'{}', 1008), ('{"requestId":"a","requestId":"b"}', 1008), ('x' * 257, 1009)]:
            async with self.stream(cookie) as ws:
                await message(ws)
                await ws.send(wire)
                await asyncio.wait_for(ws.wait_closed(), 2)
                self.assertEqual(ws.close_code, code)
        self.assertFalse(self.lamp.calls)

    async def test_no_reuse_of_lifetime_or_viewer_database(self):
        gateway = self.gateway()
        for seconds in (True, 0, 301):
            with self.assertRaises(ValueError):
                async with gateway.trial(seconds=seconds):
                    self.fail('Unexpected grant')
        with self.assertRaises(ValueError):
            gateway.server('192.168.1.1', self.port, self.tls)
        async with gateway.trial(seconds=60) as code:
            with self.assertRaises(FileExistsError):
                self.gateway()
            session = gateway.access.redeem(code)
            assert session
            self.assertEqual(gateway.access.identify(session), 'trial')
        self.assertIsNone(gateway.access.identify(session))
        with self.assertRaises(ValueError):
            async with gateway.trial(seconds=60):
                self.fail('Unexpected renewal')

    def test_full_registry_hash_not_just_opaque_prefix(self):
        manifest_path = self.package / 'manifest.json'
        bindings_path = self.package / 'bindings.json'
        bindings = json.loads(bindings_path.read_bytes())
        bindings[0]['registry_sha256'] = self.lamp.light.registry_sha256[:12] + '0' * 52
        raw = _encode(bindings)
        bindings_path.write_bytes(raw)
        manifest = json.loads(manifest_path.read_bytes())
        manifest['files']['bindings.json'] = sha256(raw).hexdigest()
        del manifest['revision']
        digest = sha256(_encode(manifest)).hexdigest()
        manifest_path.write_bytes(_encode(manifest | {'revision': digest}))
        with self.assertRaises(ValueError):
            self.gateway()
        self.revision = digest
        with self.assertRaises(ValueError):
            self.gateway()
        self.assertFalse(self.database.exists())
