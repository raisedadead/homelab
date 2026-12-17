import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from websockets.exceptions import ConnectionClosedError, InvalidStatus
from websockets.sync.client import connect
from websockets.typing import Origin

from scripts.monitor import Monitor, stream, temporary_page


class MonitorTest(unittest.TestCase):
    def test_restrict_origin_route_and_session_before_any_data(self):
        monitor = Monitor()
        monitor.publish([{'id': 'lamp', 'on': True}])
        with monitor.listen() as port:
            base = f'ws://127.0.0.1:{port}'
            origin = Origin('null')
            for path, site in [('/v1', None), ('/v1', Origin('https://example.org')), ('/v2', origin)]:
                with self.assertRaises(InvalidStatus) as denial, connect(base + path, origin=site, proxy=None):
                    self.fail('Untrusted handshake accepted')
                self.assertEqual(denial.exception.response.status_code, 403)
            with connect(base + '/v1', origin=origin, proxy=None) as ws:
                ws.send('wrong-session')
                with self.assertRaises(ConnectionClosedError):
                    ws.recv(timeout=2)
                self.assertEqual(ws.close_code, 1008)
            self.assertFalse(monitor.joined.is_set())

    def test_replay_disconnect_recovery_and_denied_commands(self):
        monitor = Monitor()
        initial = [{'id': 'lamp', 'on': False}]
        monitor.publish(initial)
        with monitor.listen() as port:
            for _ in range(2):
                with connect(f'ws://127.0.0.1:{port}/v1', origin=Origin('null'), proxy=None) as ws:
                    ws.send(monitor.key)
                    self.assertEqual(json.loads(ws.recv(timeout=2)), initial)
                    monitor.publish(None)
                    monitor.publish(initial)
                    self.assertIsNone(json.loads(ws.recv(timeout=2)))
                    self.assertEqual(json.loads(ws.recv(timeout=2)), initial)
                    ws.send('{"type":"call_service"}')
                    with self.assertRaises(ConnectionClosedError):
                        ws.recv(timeout=2)
                    self.assertEqual(ws.close_code, 1008)

    def test_upstream_reconnect_requires_a_fresh_snapshot(self):
        roster = object()

        def feed(ws, token, previous):
            yield roster, [{'on': previous is roster}]
            raise ConnectionResetError

        with patch('scripts.monitor.upstream'), patch('scripts.monitor.snapshots', feed), patch('time.sleep'):
            source = stream('example', 'test')
            self.assertEqual(next(source), (roster, [{'on': False}]))
            self.assertEqual(next(source), (roster, None))
            self.assertEqual(next(source), (roster, [{'on': True}]))
            source.close()

    def test_session_page_is_private_exclusive_and_removed_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            with self.assertRaises(InterruptedError), temporary_page(work, 'session') as path:
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                with self.assertRaises(FileExistsError), temporary_page(work, 'other'):
                    self.fail('Overwrote active session')
                self.assertEqual(path.read_text(), 'session')
                raise InterruptedError
            self.assertFalse((work / 'monitor.html').exists())
