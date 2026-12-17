import json
import unittest
from http.client import HTTPConnection, RemoteDisconnected

from websockets.exceptions import ConnectionClosedError, InvalidStatus
from websockets.sync.client import connect
from websockets.typing import Origin

from scripts.display_preview import preview


class DisplayPreviewTest(unittest.TestCase):
    def setUp(self):
        self.port = self.enterContext(preview(interval=0.25))
        self.origin = Origin(f'http://127.0.0.1:{self.port}')
        self.url = f'ws://127.0.0.1:{self.port}/v1'

    def request(self, path, method='GET', **headers):
        client = HTTPConnection('127.0.0.1', self.port, timeout=2)
        try:
            client.request(method, path, headers=headers)
            response = client.getresponse()
            return response.status, response.headers, response.read()
        finally:
            client.close()

    def test_exact_public_files_only(self):
        for path, mime in [('/', 'text/html'), ('/plan.svg', 'image/svg+xml'), ('/client.js', 'text/javascript')]:
            status, headers, body = self.request(path)
            self.assertEqual(status, 200)
            self.assertTrue(body)
            if path == '/':
                self.assertIn(b'<html lang="en" data-preview', body)
            self.assertEqual(headers.get_content_type(), mime)
            self.assertEqual(headers['Cache-Control'], 'no-store')
            self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
        for path in ['/roster.json?token=x', '/display/index.html', '/preview/personal.js', '/output/private/',
                     '/preview/../scripts/ha_feed.py', '/%2e%2e/plan.svg', '//plan.svg']:
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 404)
        self.assertEqual(self.request('/v1')[0], 403)
        self.assertEqual(self.request('/', Host='example.org')[0], 403)
        self.assertEqual(self.request('/roster.json', Origin='null')[0], 403)
        self.assertEqual(self.request('/plan.svg', Origin='https://example.org')[0], 403)
        with self.assertRaises((RemoteDisconnected, ConnectionResetError)):
            self.request('/roster.json', 'POST')

    def test_reject_untrusted_upgrades(self):
        for url, site, headers in [
            (self.url, None, {}), (self.url, Origin('null'), {}),
            (self.url, Origin('https://example.org'), {}),
            (self.url, self.origin, {'Host': 'example.org'}),
            (self.url + '?x', self.origin, {}), (self.url[:-2] + 'plan.svg', self.origin, {}),
        ]:
            with self.subTest(url=url, site=site, headers=headers):
                with (
                    self.assertRaises(InvalidStatus) as error,
                    connect(url, origin=site, additional_headers=headers, proxy=None),
                ):
                    self.fail('Unexpected upgrade')
                self.assertEqual(error.exception.response.status_code, 403)

    def test_no_client_messages(self):
        for command in ['{"type":"call_service"}', b'']:
            with connect(self.url, origin=self.origin, proxy=None) as ws:
                ws.recv(timeout=2)
                ws.send(command)
                with self.assertRaises(ConnectionClosedError):
                    ws.recv(timeout=2)
                self.assertEqual(ws.close_code, 1008)

    def test_projected_full_snapshots_and_unmapped_light(self):
        status, _, body = self.request('/roster.json', Origin=self.origin)
        self.assertEqual(status, 200)
        roster = json.loads(body)
        devices = {d['name']: d['id'] for d in roster['devices']}
        self.assertNotIn(devices['Path lights'], {p['id'] for p in roster['plan']['pins']})
        with connect(self.url, origin=self.origin, proxy=None) as ws:
            frames = []
            for _ in range(4):
                frame = ws.recv(timeout=2)
                self.assertIsInstance(frame, str)
                self.assertNotIn('light.', frame)
                rows = json.loads(frame)
                self.assertCountEqual([row['id'] for row in rows], devices.values())
                frames.append({row['id']: row for row in rows})
        first, second, third, replay = frames
        self.assertEqual(first, replay)
        self.assertEqual(first[devices['Radio']]['volume'], 35)
        self.assertFalse(first[devices['Globe']]['on'])
        self.assertTrue(second[devices['Globe']]['on'])
        self.assertEqual(third[devices['Globe']], second[devices['Globe']])
        self.assertTrue(third[devices['Path lights']]['on'])
        self.assertIsNone(third[devices['Arc lamp']]['brightness'])
