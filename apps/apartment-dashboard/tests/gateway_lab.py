"""Fictional identities only. Bridge two isolated HA frames over stdio, never a Docker port."""

import asyncio
import base64
import json
import os
import socket
import ssl
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosedError, InvalidStatus

from scripts.display_access import Access
from scripts.display_gateway import (
    COOKIE,
    Gateway,
    authority,
    private_address,
    tls_context,
)
from scripts.display_package import build_package, default_preferences

FIXTURE_BASE = 'python:3.13-alpine@sha256:2dafa4c95926379dcc636436837cce19e084c7c42cf65f141e011529febca06e'
HOST = 'display.example.test'
PARENT = 'ha.example.test'
OTHER = 'other.example.test'
LOOPBACK = '127.0.0.1'


def certificates(work):
    key, cert = work / 'key', work / 'cert'
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256',
                    '-nodes', '-days', '1', '-subj', f'/CN={HOST}', '-addext',
                    f'subjectAltName=DNS:{HOST},DNS:{PARENT},DNS:{OTHER}', '-keyout', key, '-out', cert],
                   check=True, stderr=subprocess.DEVNULL)
    public = subprocess.check_output(['openssl', 'x509', '-in', cert, '-pubkey', '-noout'])
    der = subprocess.check_output(['openssl', 'pkey', '-pubin', '-outform', 'DER'], input=public)
    return tls_context(cert, key), ssl.create_default_context(cafile=str(cert)), base64.b64encode(sha256(der).digest()).decode()


def package_for(work, identity, other='missing'):
    plan = Path('tests/fixtures/display.svg').read_bytes()
    identities = [identity, other]
    keys = ['d' + sha256(value.encode()).hexdigest()[:12] for value in identities]
    source = {
        'version': 1, 'mode': 'live', 'plan_sha256': sha256(plan).hexdigest(),
        'rooms': [{'id': 'one', 'name': 'Gallery'}],
        'devices': [{'id': key, 'room': 'one', 'name': name, 'audio': False}
                    for key, name in zip(keys, ['Arc', 'Unplaced'])],
        'bindings': [{'id': key, 'registry_id': value, 'verified': True} for key, value in zip(keys, identities)],
        'pins': [{'id': keys[0], 'x': 0.24, 'y': 0.31}],
    }
    package = work / 'release'
    build_package(source, plan, default_preferences(source), package)
    return package


async def probe(gateway, client_tls, port, initial):
    async def get(path, extra='', host=gateway.host):
        reader, writer = await asyncio.open_connection(LOOPBACK, port, ssl=client_tls, server_hostname=HOST)
        writer.write(f'GET {path} HTTP/1.1\r\nHost: {host}\r\n{extra}Connection: close\r\n\r\n'.encode())
        result = (await asyncio.wait_for(reader.read(), 3)).decode()
        writer.close()
        await writer.wait_closed()
        return int(result.split(' ', 2)[1]), result

    origin = gateway.origin
    grant = gateway.access.issue('probe', 60)
    pairing = f'Sec-Fetch-Site: same-origin\r\nAuthorization: Pair {grant}\r\n'
    for path in ('/plan.svg', '/client.js', '/roster.json'):
        assert (await get(path))[0] == 401
    assert (await get('/pair', pairing + 'Origin: null\r\n'))[0] == 403
    assert (await get('/pair', pairing, 'other.invalid'))[0] == 403
    status, response = await get('/pair', pairing)
    assert status == 200 and grant not in response
    assert (await get('/pair', pairing))[0] == 403
    session = response.split('Set-Cookie: ', 1)[1].split(';', 1)[0]
    assert session.startswith(COOKIE + '=')
    cookie = f'Cookie: {session}\r\n'
    assert (await get('/plan.svg', cookie * 2))[0] == 401
    for path in ('/bindings.json', '/roster.json?x', '/../source.json', '/manifest.json', '/readings.json'):
        assert (await get(path, cookie))[0] == 404
    status, roster = await get('/roster.json', cookie)
    assert status == 200 and 'no-store' in roster and 'registry_id' not in roster and 'entity_id' not in roster
    gateway.offset += 60
    assert (await get('/plan.svg', cookie))[0] == 403
    gateway.offset -= 60

    def stream(site, value):
        return connect(f'wss://{gateway.host}/v1', origin=site, additional_headers={'Cookie': value},
                       ssl=client_tls, proxy=None, host=LOOPBACK, port=port, server_hostname=HOST)

    for site, value in [(None, session), (origin + '.invalid', session), ('null', session), (origin, '')]:
        try:
            async with stream(site, value):
                raise AssertionError('Unexpected WebSocket upgrade')
        except InvalidStatus as error:
            assert error.response.status_code == 403
    async with stream(origin, session) as ws:
        assert json.loads(await ws.recv()) == initial
        await ws.send('command')
        try:
            await asyncio.wait_for(ws.recv(), 3)
            raise AssertionError('Unexpected client command accepted')
        except ConnectionClosedError:
            assert ws.close_code == 1008
    gateway.access.revoke('probe')
    assert (await get('/roster.json', cookie))[0] == 401
    for _ in range(8):
        assert (await get('/pair', pairing))[0] == 403
    assert (await get('/pair', pairing))[0] == 429


async def serve_lab(work, ha):
    pipe = ha.stdin
    assert ha.stdout and pipe

    async def advance():
        pipe.write(b'\n')
        await pipe.drain()

    first = json.loads(await asyncio.wait_for(ha.stdout.readline(), 25))
    tls, client_tls, pin = certificates(work)
    package = package_for(work, first['registry_id'])
    database = work / 'viewers'

    async def deny(ws):
        await ws.close(1008)

    def embed(ws, request):
        response = ws.respond(200, '<meta name="viewport" content="width=device-width, initial-scale=1">'
                              '<style>body{margin:0}iframe{border:0;width:100%;height:100vh}</style>'
                              f'<iframe sandbox="allow-scripts allow-same-origin allow-forms allow-popups" src="{origin}/"></iframe>')
        del response.headers['Content-Type']
        response.headers['Content-Type'] = 'text/html'
        return response

    async with serve(deny, LOOPBACK, 0, ssl=tls, process_request=embed) as host:
        listener, = host.sockets
        port = listener.getsockname()[1]
        parent, denied = (f'https://{site}:{port}' for site in (PARENT, OTHER))
        with socket.socket() as reserved:
            reserved.bind((LOOPBACK, 0))
            port = reserved.getsockname()[1]
        origin = f'https://{HOST}:{port}'
        gateway = Gateway(origin, parent, package, database)
        gateway.publish(first['readings'])
        async with gateway.server(LOOPBACK, port, tls):
            await probe(gateway, client_tls, port, first['readings'])
        # Fresh gateway, same package and session DB. No live HA hostname or credential.
        gateway = Gateway(origin, parent, package, database)
        operator = Access(database)
        async with gateway.server(LOOPBACK, port, tls):
            print(json.dumps({'origin': origin, 'parent': parent, 'denied': denied, 'pin': pin,
                              'code': operator.issue('desktop', 120)}), flush=True)
            while True:
                try:
                    event = await asyncio.to_thread(input)
                except EOFError:
                    return
                if event == 'start':
                    gateway.publish(first['readings'])
                elif event == 'change':
                    await advance()
                    update = json.loads(await asyncio.wait_for(ha.stdout.readline(), 5))
                    gateway.publish(update['readings'])
                    await advance()
                    assert (await asyncio.wait_for(ha.wait(), 10)) == 0
                elif event == 'loss':
                    gateway.publish(None)
                elif event == 'revoke':
                    operator.revoke('desktop')
                elif event == 'exit':
                    return
                else:
                    raise ValueError('Unknown test command')
                print('ok', flush=True)


async def main():
    for parse, invalid in ((private_address, ['0.0.0.0', 'localhost', '::']),
                           (authority, ['https://trusted@ha.test', 'http://ha.test', 'https://*.test',
                                        'https://ha.test/', 'https://ha.test:443', 'https://ha.test#x'])):
        for item in invalid:
            try:
                parse(item)
            except ValueError:
                continue
            raise AssertionError('Accepted unsafe address')
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as temp:
        ha = await asyncio.create_subprocess_exec('tests/ha-container', '--browser', stdin=asyncio.subprocess.PIPE,
                                                  stdout=asyncio.subprocess.PIPE)
        try:
            await serve_lab(Path(temp).resolve(), ha)
        finally:
            if ha.stdin:
                ha.stdin.close()
            await asyncio.wait_for(ha.wait(), 12)


if __name__ == '__main__':
    asyncio.run(main())
