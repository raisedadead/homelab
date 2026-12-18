"""The local HTTP/WS hop behind a TLS terminator; no IP listeners."""

import asyncio
import json
import os
import socket
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from websockets.asyncio.client import unix_connect
from websockets.exceptions import InvalidStatus

from scripts.display_access import Access
from scripts.display_gateway import Gateway, _host_clock
from tests.gateway_lab import HOST, package_for

ORIGIN = f'https://{HOST}'


class SocketTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.directory = self.work / 'lan'
        self.directory.mkdir(mode=0o700)
        self.path = self.directory / 'display.sock'
        self.database = self.work / 'viewers'
        self.package = package_for(self.work, 'fictional')
        self.revision = json.loads((self.package / 'manifest.json').read_bytes())['revision']
        self.gateway = Gateway(ORIGIN, None, self.package, self.database, revision=self.revision)

    async def get(self, path, extra='', host=HOST):
        reader, writer = await asyncio.open_unix_connection(self.path)
        try:
            writer.write(f'GET {path} HTTP/1.1\r\nHost: {host}\r\n{extra}Connection: close\r\n\r\n'.encode())
            result = (await asyncio.wait_for(reader.read(), 3)).decode()
            return int(result.split(' ', 2)[1]), result
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_owner_only_exclusive_socket(self):
        self.directory.chmod(0o750)
        with self.assertRaises(PermissionError):
            async with self.gateway.socket_server(self.path):
                self.fail('Exposed socket directory')
        self.directory.chmod(0o700)
        self.path.symlink_to(self.database)
        with self.assertRaises(ValueError):
            async with self.gateway.socket_server(self.path):
                self.fail('Replaced an unrelated path')
        self.path.unlink()
        with socket.socket(socket.AF_UNIX) as abandoned:
            abandoned.bind(str(self.path))
        async with self.gateway.socket_server(self.path) as server:
            self.assertEqual([s.family for s in server.sockets], [socket.AF_UNIX])
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
            with self.assertRaises(BlockingIOError):
                async with self.gateway.socket_server(self.path):
                    self.fail('Stole an active socket')
            self.assertEqual((await self.get('/roster.json'))[0], 401)
        self.assertFalse(self.path.exists())

    async def test_proxy_authority_pairing_frames_and_revocation(self):
        operator = Access(self.database)
        grant = operator.issue('wall', 60)
        pairing = f'Sec-Fetch-Site: same-origin\r\nAuthorization: Pair {grant}\r\n'
        async with self.gateway.socket_server(self.path):
            for route in ('/client.js', '/roster.json', '/plan.svg'):
                self.assertEqual((await self.get(route))[0], 401)
            self.assertEqual((await self.get('/pair', pairing + f'X-Forwarded-Host: {HOST}\r\n', 'other.test'))[0], 403)
            self.assertEqual((await self.get('/pair', pairing + f'Origin: http://{HOST}\r\n'))[0], 403)
            status, result = await self.get('/pair', pairing)
            self.assertEqual(status, 200)
            self.assertIn('; Secure; HttpOnly; Path=/; SameSite=Strict', result)
            self.assertEqual((await self.get('/pair', pairing))[0], 403)
            cookie = result.split('Set-Cookie: ')[1].split(';')[0]
            auth = f'Cookie: {cookie}\r\n'
            for route in ('/', '/client.js', '/roster.json', '/plan.svg'):
                status, response = await self.get(route, auth)
                self.assertEqual(status, 200)
                self.assertIn('Cache-Control: no-store', response)
                self.assertIn("frame-ancestors 'none'", response)
            self.assertEqual((await self.get('/bindings.json', auth))[0], 404)

            def stream(origin, value):
                return unix_connect(str(self.path), uri=f'ws://{HOST}/v1', origin=origin,
                                    additional_headers={'Cookie': value}, proxy=None)

            for origin, session in [(None, cookie), ('https://other.test', cookie), (ORIGIN, '')]:
                with self.assertRaises(InvalidStatus) as denial:
                    async with stream(origin, session):
                        self.fail('Unauthorized upgrade')
                self.assertEqual(denial.exception.response.status_code, 403)
            async with stream(ORIGIN, cookie) as ws:
                frame = [{'id': self.gateway.roster.devices[0]['id'], 'availability': 'available'}]
                for update in (None, frame, None, frame):
                    self.gateway.publish(update)
                    self.assertEqual(json.loads(await asyncio.wait_for(ws.recv(), 3)), update)
                operator.revoke('wall')
                await asyncio.wait_for(ws.wait_closed(), 4)
                self.assertEqual(ws.close_code, 4403)
            self.assertEqual((await self.get('/plan.svg', auth))[0], 401)

    def test_update_and_rollback_do_not_restore_grants(self):
        old = self.gateway.access
        secret = old.redeem(old.issue('wall', 60))
        assert secret is not None
        self.assertEqual(Gateway(ORIGIN, None, self.package, self.database,
                                 revision=self.revision).access.identify(secret), 'wall')
        second = self.work / 'second'
        second.mkdir(mode=0o700)
        package = package_for(second, 'replacement')
        with self.assertRaises(ValueError):
            Gateway(ORIGIN, None, package, self.database, revision=self.revision)
        self.assertEqual(old.identify(secret), 'wall')
        revision = json.loads((package / 'manifest.json').read_bytes())['revision']
        updated = Gateway(ORIGIN, None, package, self.database, revision=revision)
        self.assertIsNone(updated.access.identify(secret))
        pending = updated.access.issue('wall', 60)
        restored = Gateway(ORIGIN, None, self.package, self.database, revision=self.revision)
        self.assertIsNone(restored.access.redeem(pending))
        self.assertIsNone(restored.access.identify(secret))
        with self.assertRaises(ValueError):
            old.issue('wall', 60)

    def test_this_boot_time_sync_and_holdover(self):
        marker = self.work / 'synchronized'
        now = 1800000000
        marker.touch(mode=0o644)
        owner = marker.stat().st_uid
        with (patch.dict(os.environ, TIMESYNC_UID=str(owner)), patch('os.geteuid', return_value=owner + 1),
              patch('time.time', return_value=now), patch.object(Path, 'read_text', return_value='10000.0 0')):
            for age, ok in ((10001, False), (-1, False), (9900, True)):
                os.utime(marker, (now - age, now - age))
                self.assertEqual(_host_clock(marker), ok)
            with patch('os.geteuid', return_value=owner):
                self.assertFalse(_host_clock(marker))
            for mode in (0o664, 0o646):
                marker.chmod(mode)
                self.assertFalse(_host_clock(marker))
            marker.chmod(0o644)
            link = self.work / 'link'
            link.symlink_to(marker)
            self.assertFalse(_host_clock(link))
            marker.unlink()
            with self.assertRaises(FileNotFoundError):
                _host_clock(marker)

    def test_only_pinned_clock_owner(self):
        now = 1800000000
        with (patch.dict(os.environ), patch('os.geteuid', return_value=10001),
              patch('time.time', return_value=now), patch.object(Path, 'read_text', return_value='10000.0 0'),
              patch.object(Path, 'lstat') as marker):
            marker.return_value.st_mode = stat.S_IFREG | 0o644
            marker.return_value.st_mtime = now
            for owner, pin, wrong in ((0, '0', '4242'), (4242, '4242', '0')):
                marker.return_value.st_uid = owner
                os.environ.pop('TIMESYNC_UID', None)
                self.assertFalse(_host_clock())
                for invalid in ('', '00', '+4242', '4242 ', '123', wrong):
                    with self.subTest(owner=owner, pin=invalid):
                        os.environ['TIMESYNC_UID'] = invalid
                        self.assertFalse(_host_clock())
                os.environ['TIMESYNC_UID'] = pin
                self.assertTrue(_host_clock())
            with patch('time.time', return_value=20000):
                marker.return_value.st_mtime = 19900
                self.assertFalse(_host_clock())
