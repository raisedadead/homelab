"""Disposable HA socket peer and HTTPS client. Executed in separate containers."""

import json
import os
import re
import ssl
import sys
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection

sys.path.insert(0, '/websockets.whl')
from websockets.exceptions import (
    ConnectionClosedError,
    InvalidStatus,
    WebSocketException,
)
from websockets.sync.client import connect
from websockets.sync.server import unix_serve

HOST = 'display.lan.example.test'
ORIGIN = f'https://{HOST}'


def serve(ws):
    assert ws.request.path == '/api/websocket'
    ws.send('{"type":"auth_required"}')
    assert json.loads(ws.recv(timeout=3)) == {'type': 'auth', 'access_token': 'fictional'}
    ws.send('{"type":"auth_ok"}')
    for kind, result in [('config/device_registry/list', []),
                         ('config/entity_registry/list', [{'id': 'lamp', 'entity_id': 'light.sample'}]),
                         ('subscribe_entities', None)]:
        request = json.loads(ws.recv(timeout=3))
        assert request['type'] == kind
        if kind == 'subscribe_entities':
            assert request['entity_ids'] == ['light.sample']
        ws.send(json.dumps({'id': request['id'], 'type': 'result', 'success': True, 'result': result}))
    ws.send(json.dumps({'id': request['id'], 'type': 'event', 'event': {'a': {'light.sample': {'s': 'on'}}}}))
    # No command is permitted after the read-only subscription.
    for _ in ws:
        raise AssertionError('Unexpected write to Home Assistant')


def _check_stream(ws, mode, key, missing):
    unknown = {'id': missing, 'availability': 'unknown'}
    available = {'id': key, 'availability': 'available'}
    initial = [available | {'on': True, 'brightness': 80 if mode != 'probe' else None}, unknown]
    changed = [{'id': key, 'availability': 'unavailable'}, unknown]
    restored = [available | {'on': False, 'brightness': None}, unknown]
    previous, expected = {
        'probe': (None, initial),
        'ha-pair': (None, initial),
        'ha-change': (initial, changed),
        'ha-drop': (changed, None),
        'ha-restore': (None, restored),
    }[mode]
    # A fresh stream may open just before the requested transition. Accept
    # only its exact predecessor while waiting, never an unrelated snapshot.
    frame = json.loads(ws.recv(timeout=4))
    if frame == previous:
        frame = json.loads(ws.recv(timeout=4 if mode == 'probe' else 8))
    assert frame == expected, 'Unexpected viewer snapshot'


def probe(mode):
    context = ssl.create_default_context(cafile='/ca.crt')

    def get(path, status, headers):
        http = HTTPSConnection(HOST, context=context, timeout=4)
        try:
            http.request('GET', path, headers=headers)
            result = http.getresponse()
            assert result.status == status, (path, result.status)
            assert result.getheader('Cache-Control') == 'no-store'
            data = result.read()
            if path == '/':
                assert result.headers.get_content_type() == 'text/html'
                if 'Cookie' in headers:
                    assert b'/client.js' in data and b'/pair.js' not in data
                else:
                    assert b'/pair.js' in data and b'/client.js' not in data
                policy = {item.strip() for item in result.getheader('Content-Security-Policy', '').split(';')}
                assert {"default-src 'none'", "script-src 'self'", "frame-ancestors 'none'",
                        f"connect-src 'self' wss://{HOST}/v1"} <= policy
            if path == '/roster.json' and status == 200:
                assert json.loads(data) == {
                    'version': 1, 'rooms': [{'id': 'one', 'name': 'Gallery'}],
                    'devices': [{'id': key, 'room': 'one', 'name': 'Arc', 'audio': False},
                                {'id': missing, 'room': 'one', 'name': 'Unplaced', 'audio': False}],
                    'plan': {'pins': [{'id': key, 'x': 0.24, 'y': 0.31}]},
                }
            return result.getheader('Set-Cookie')
        finally:
            http.close()

    def stream(cookie, origin=ORIGIN):
        return connect(f'wss://{HOST}/v1', origin=origin, ssl=context, proxy=None, open_timeout=4,
                       close_timeout=1, additional_headers={'Cookie': cookie})

    def deny_stream(cookie, origin):
        try:
            with stream(cookie, origin):
                raise AssertionError('Unauthorized WebSocket upgrade')
        except InvalidStatus as error:
            assert error.response.status_code == 403

    value = sys.stdin.readline().strip()
    pairing = mode in ('probe', 'ha-pair')
    session_format = r'__Host-display=[A-Za-z0-9_-]{43}'
    assert re.fullmatch(r'[A-Za-z0-9_-]{22}' if pairing else session_format, value)
    if mode == 'revoked':
        get('/plan.svg', 401, {'Cookie': value})
        deny_stream(value, ORIGIN)
        return
    key = 'd' + sha256(b'lamp').hexdigest()[:12] if mode == 'probe' else os.environ['DISPLAY_KEY']
    missing = 'd' + sha256(b'missing').hexdigest()[:12]
    session = value
    if pairing:
        get('/', 200, {})
        get('/plan.svg', 401, {})
        headers = {'Authorization': f'Pair {value}', 'Sec-Fetch-Site': 'same-origin'}
        get('/pair', 403, headers | {'Origin': 'https://console.lan.example.test'})
        cookie = get('/pair', 200, headers)
        assert cookie and '; Secure; HttpOnly;' in cookie
        session = cookie.partition(';')[0]
        assert re.fullmatch(session_format, session)
        get('/pair', 403, headers)
        get('/', 200, {'Cookie': session})
        deny_stream(session, 'https://console.lan.example.test')
        get('/plan.svg', 200, {'Cookie': session})
        get('/client.js', 200, {'Cookie': session})
        get('/bindings.json', 404, {'Cookie': session})
    get('/roster.json', 200, {'Cookie': session})
    with stream(session) as ws:
        _check_stream(ws, mode, key, missing)
        if pairing:
            ws.send('{"type":"command"}')
            try:
                ws.recv(timeout=4)
                raise AssertionError('Unexpected message after client command')
            except ConnectionClosedError:
                assert ws.close_code == 1008
    if pairing:
        print(session)  # Captured by the lab parent only; never logged or passed on argv.


if __name__ == '__main__':
    if sys.argv[1] == 'serve':
        with unix_serve(serve, '/run/display-ha/ha.sock') as server:
            server.serve_forever()
    else:
        try:
            probe(sys.argv[1])
        except (HTTPException, WebSocketException, ValueError) as error:
            # A malformed response or handshake can include private headers.
            sys.exit(f'Viewer request failed ({type(error).__name__})')
