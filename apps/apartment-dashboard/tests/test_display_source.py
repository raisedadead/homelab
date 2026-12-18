import json
import logging
import os
import tempfile
import threading
import unittest
from hashlib import sha256
from pathlib import Path
from queue import Queue
from unittest.mock import patch

from websockets.exceptions import ConnectionClosed
from websockets.frames import Opcode
from websockets.sync.server import serve, unix_serve

from scripts import display_source
from scripts.ha_feed import Roster

LAMP = {'id': 'reviewed', 'entity_id': 'light.sample'}
OTHER = {'id': 'different', 'entity_id': 'light.unlisted'}
KEY = 'd' + sha256(b'reviewed').hexdigest()[:12]
MISSING = 'd' + sha256(b'missing').hexdigest()[:12]
UNKNOWN = {'id': MISSING, 'availability': 'unknown'}


class DisplaySourceTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / 'fictional'
        self.path.touch(mode=0o600)
        self.path.write_text('sample\n')
        self.roster = Roster({}, [{'id': KEY, 'audio': False}, {'id': MISSING, 'audio': False}])

    def test_reject_unsafe_endpoints_and_ambiguous_bindings(self):
        for url in (
            'ws://localhost/api/websocket', 'ws://192.168.1.7/api/websocket', 'ws://[::]/api/websocket',
            'ws://127.1/api/websocket', 'ws://127.0.0.1:0/api/websocket', 'ws://127.0.0.1:65536/api/websocket',
            'wss://user:private@example.org/api/websocket', 'wss://example.org/api/websocket?private',
            'wss://example.org/api/websocket#private', 'wss://example.org/private',
            'ws://127.0.0.1\n/api/websocket', 'http://127.0.0.1/api/websocket',
            'unix:///run/docker.sock', 'unix:///run/display-ha/ha.sock?redirect=1',
        ):
            with self.subTest(url=url), self.assertRaises(ValueError) as error:
                display_source.validate_source(url, self.path, self.roster)
            self.assertNotIn('private', str(error.exception))
        for devices in ([], self.roster.devices * 2, [{'id': 'light.sample', 'audio': False}],
                        [{'id': KEY, 'audio': 0}], [{'id': KEY}]):
            with self.subTest(devices=devices), self.assertRaises(ValueError):
                display_source.validate_source('wss://example.org/api/websocket', self.path, Roster({}, devices))

    def test_require_bounded_private_regular_file(self):
        def reject(path):
            with self.assertRaises(ValueError) as error:
                display_source.validate_source('ws://[::1]/api/websocket', path, self.roster)
            self.assertNotIn(str(path), str(error.exception))
            self.assertNotIn('sample', str(error.exception))

        link = self.path.with_suffix('.link')
        link.symlink_to(self.path)
        reject(link)
        link.unlink()
        link.hardlink_to(self.path)
        reject(self.path)
        link.unlink()
        os.mkfifo(link, mode=0o600)
        reject(link)
        self.path.chmod(0o640)
        reject(self.path)
        self.path.chmod(0o600)
        for data in (b'', b'sample\nmore', b'x' * 4097, b'sample\x00', b'op://sample'):
            self.path.write_bytes(data)
            reject(self.path)
        self.path.unlink()
        reject(self.path)

    def start(self, process_request=None, *, local_socket=False):
        self.connections = Queue()
        self.updates = Queue()
        stop = threading.Event()
        done = threading.Event()

        def accept(ws):
            self.connections.put(ws)
            done.wait(10)  # The test thread drives each real WebSocket.

        if local_socket:
            path = str(self.path.with_suffix('.sock'))
            server = unix_serve(accept, path, ping_interval=None, close_timeout=1)
            url = f'unix://{path}'
            self.enterContext(patch.object(display_source, 'HA_SOCKET', url))
        else:
            server = serve(accept, '127.0.0.1', 0, process_request=process_request,
                           ping_interval=None, close_timeout=1)
            url = f'ws://127.0.0.1:{server.socket.getsockname()[1]}/api/websocket'
        listener = threading.Thread(target=server.serve_forever, daemon=True)
        listener.start()
        self.addCleanup(listener.join, 2)
        self.addCleanup(server.shutdown)
        self.addCleanup(done.set)
        worker = threading.Thread(target=display_source.watch,
                                  args=(url, self.path, self.roster, self.updates.put, stop), daemon=True)
        worker.start()

        def shutdown():
            stop.set()
            worker.join(2)
            self.assertFalse(worker.is_alive(), 'Worker did not stop')

        self.addCleanup(shutdown)

    def result(self, ws, kind, payload, **params):
        command = json.loads(ws.recv(timeout=2))
        number = command['id']
        self.assertEqual(command, {'id': number, 'type': kind, **params})
        ws.send(json.dumps({'type': 'result', 'id': number, 'success': True, 'result': payload}))
        return number

    def registry(self, entries, token='sample'):
        ws = self.connections.get(timeout=3)
        ws.send('{"type":"auth_required"}')
        self.assertEqual(json.loads(ws.recv(timeout=2)), {'type': 'auth', 'access_token': token})
        ws.send('{"type":"auth_ok"}')
        self.result(ws, 'config/area_registry/list', [])
        self.result(ws, 'config/device_registry/list', [])
        self.result(ws, 'config/entity_registry/list', entries)
        return ws

    def event(self, ws, number, event):
        ws.send(json.dumps({'type': 'event', 'id': number, 'event': event}))

    def test_loss_then_rebind_by_identity_with_fresh_readings(self):
        self.enterContext(self.assertNoLogs('websockets.client', logging.DEBUG))
        self.start()
        ws = self.registry([OTHER, LAMP])
        number = self.result(ws, 'subscribe_entities', None, entity_ids=['light.sample'])
        self.event(ws, number, {'a': {'light.sample': {'s': 'on', 'a': {'brightness': 255}},
                                      'light.unlisted': {'s': 'off'}}})
        self.assertEqual(self.updates.get(timeout=2), [
            {'id': KEY, 'availability': 'available', 'on': True, 'brightness': 100}, UNKNOWN])
        self.event(ws, number, {'c': {'light.unlisted': {'+': {'s': 'on'}}}})
        self.event(ws, number, {'c': {'light.sample': {'+': {'s': 'unavailable'}}}})
        self.assertEqual(self.updates.get(timeout=2), [{'id': KEY, 'availability': 'unavailable'}, UNKNOWN])
        self.path.write_text('rotated')
        self.roster.devices.append({'id': 'd' + sha256(b'different').hexdigest()[:12], 'audio': False})
        ws.close()
        self.assertIsNone(self.updates.get(timeout=2))
        ws = self.registry([{**LAMP, 'id': 'replacement'}, OTHER, {**LAMP, 'entity_id': 'light.new'}], 'rotated')
        number = self.result(ws, 'subscribe_entities', None, entity_ids=['light.new'])
        self.assertTrue(self.updates.empty())
        self.event(ws, number, {'a': {'light.new': {'s': 'off'}, 'light.sample': {'s': 'on'}}})
        self.assertEqual(self.updates.get(timeout=2), [
            {'id': KEY, 'availability': 'available', 'on': False, 'brightness': None}, UNKNOWN])
        self.event(ws, number, {'invalid': 'private'})
        self.assertIsNone(self.updates.get(timeout=2))

    def test_private_relay_only_subscribes_to_the_approved_lamp(self):
        self.start(local_socket=True)
        ws = self.registry([OTHER, LAMP])
        self.assertEqual(ws.request.path, '/api/websocket')
        self.assertEqual(ws.request.headers['Host'], '127.0.0.1:8123')
        number = self.result(ws, 'subscribe_entities', None, entity_ids=['light.sample'])
        self.event(ws, number, {'a': {'light.sample': {'s': 'off'}}})
        self.assertEqual(self.updates.get(timeout=2), [
            {'id': KEY, 'availability': 'available', 'on': False, 'brightness': None}, UNKNOWN])
        ws.close()
        self.assertIsNone(self.updates.get(timeout=2))

    def test_no_matching_target_never_subscribes_to_all_states(self):
        self.start()
        ws = self.registry([OTHER])
        with self.assertRaises(ConnectionClosed):
            ws.recv(timeout=2)
        self.assertIsNone(self.updates.get(timeout=2))

    def test_redirect_never_receives_authentication(self):
        paths = []

        def redirect(ws, request):
            paths.append(request.path)
            response = ws.respond(307, 'Redirect')
            response.headers['Location'] = '/untrusted'
            return response

        self.start(redirect)
        self.assertIsNone(self.updates.get(timeout=2))
        self.assertEqual(paths, ['/api/websocket'])

    def test_quiet_connection_survives_idle_but_not_lost_pongs(self):
        self.enterContext(patch.object(display_source, '_PING_INTERVAL', 0.1))
        self.enterContext(patch.object(display_source, '_PING_TIMEOUT', 0.5))
        self.start()
        ws = self.registry([LAMP])
        number = self.result(ws, 'subscribe_entities', None, entity_ids=['light.sample'])
        self.event(ws, number, {'a': {'light.sample': {'s': 'unknown'}}})
        self.assertEqual(self.updates.get(timeout=2), [{'id': KEY, 'availability': 'unknown'}, UNKNOWN])
        pongs = Queue()
        drop = threading.Event()
        send = ws.protocol.send_frame

        def respond(frame):
            if frame.opcode == Opcode.PONG:
                if drop.is_set():
                    return
                pongs.put(None)
            send(frame)

        with patch.object(ws.protocol, 'send_frame', respond):
            for _ in range(6):
                pongs.get(timeout=2)
            self.event(ws, number, {'c': {'light.sample': {'+': {'s': 'unavailable'}}}})
            self.assertEqual(self.updates.get(timeout=2), [{'id': KEY, 'availability': 'unavailable'}, UNKNOWN])
            drop.set()
            self.assertIsNone(self.updates.get(timeout=3))
