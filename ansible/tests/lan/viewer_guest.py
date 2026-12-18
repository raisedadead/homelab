"""Disposable HA socket peer and HTTPS client. Executed in separate containers."""

import json
import ssl
import sys
from http.client import HTTPSConnection

from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect
from websockets.sync.server import unix_serve

HOST = 'display.lan.example.test'
ORIGIN = f'https://{HOST}'


def serve(ws):
    assert ws.request.path == '/api/websocket'
    ws.send('{"type":"auth_required"}')
    assert json.loads(ws.recv(timeout=3)) == {'type': 'auth', 'access_token': 'fictional'}
    ws.send('{"type":"auth_ok"}')
    for kind, result in [('config/area_registry/list', []), ('config/device_registry/list', []),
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
            if path == '/roster.json' and status == 200:
                assert json.loads(data)['devices'][0]['name'] == 'Arc'
                assert b'light.sample' not in data
            return result.getheader('Set-Cookie')
        finally:
            http.close()

    def stream(cookie):
        return connect(f'wss://{HOST}/v1', origin=ORIGIN, ssl=context, proxy=None, open_timeout=4,
                       close_timeout=1, additional_headers={'Cookie': cookie})

    value = sys.stdin.readline().strip()
    assert value
    if mode == 'revoked':
        get('/plan.svg', 401, {'Cookie': value})
        try:
            with stream(value):
                raise AssertionError('Revoked viewer received a new stream')
        except InvalidStatus as error:
            assert error.response.status_code == 403
        return
    get('/plan.svg', 401, {})
    headers = {'Authorization': f'Pair {value}', 'Sec-Fetch-Site': 'same-origin'}
    get('/pair', 403, headers | {'Origin': 'https://console.lan.example.test'})
    cookie = get('/pair', 200, headers)
    assert cookie and '; Secure; HttpOnly;' in cookie
    session = cookie.partition(';')[0]
    get('/pair', 403, headers)
    for path in ('/plan.svg', '/client.js', '/roster.json'):
        get(path, 200, {'Cookie': session})
    with stream(session) as ws:
        frame = json.loads(ws.recv(timeout=4))
        if frame is None:
            frame = json.loads(ws.recv(timeout=4))
        assert frame[0]['on'] is True and frame[1]['availability'] == 'unknown'
    print(session)  # Captured by the lab parent only; never logged or passed on argv.


if __name__ == '__main__':
    if sys.argv[1] == 'serve':
        with unix_serve(serve, '/run/display-ha/ha.sock') as server:
            server.serve_forever()
    else:
        probe(sys.argv[1])
