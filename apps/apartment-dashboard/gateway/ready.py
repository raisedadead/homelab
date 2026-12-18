"""One local promotion check. No new route, exported session, HA command or log output."""

import json
import secrets
import socket
import sys
from http.client import HTTPConnection
from pathlib import Path

from websockets.sync.client import unix_connect

from scripts.display_access import Access

SOCKET = '/run/lan/display.sock'


def require(ok):
    if not ok:
        raise ValueError('Gateway readiness failed')


def check(origin):
    host = origin.removeprefix('https://')

    def get(path, status, headers):
        client = HTTPConnection(host, timeout=3)
        try:
            client.sock = socket.socket(socket.AF_UNIX)
            client.sock.settimeout(3)
            client.sock.connect(SOCKET)
            client.request('GET', path, headers={'Host': host, 'Origin': origin, **headers})
            response = client.getresponse()
            require(response.status == status and response.getheader('Cache-Control') == 'no-store')
            return response.getheader('Set-Cookie'), response.read()
        finally:
            client.close()

    access = Access(Path('/state/viewers'))
    viewer = 'release-' + secrets.token_hex(12)
    grant = access.issue(viewer, 60)
    try:
        headers = {'Authorization': 'Pair ' + grant, 'Sec-Fetch-Site': 'same-origin'}
        cookie, _ = get('/pair', 200, headers)
        if not cookie or '; Secure; HttpOnly;' not in cookie:
            raise ValueError('Missing secure session')
        get('/pair', 403, headers)
        session = {'Cookie': cookie.partition(';')[0]}
        _, body = get('/roster.json', 200, session)
        keys = {d['id'] for d in json.loads(body)['devices']}
        with unix_connect(SOCKET, uri=f'ws://{host}/v1', origin=origin, proxy=None, additional_headers=session,
                          open_timeout=4, close_timeout=1) as stream:
            frame = json.loads(stream.recv(timeout=4))
            if frame is None:
                frame = json.loads(stream.recv(timeout=12))
            require(frame and len(frame) == len(keys) and {d['id'] for d in frame} == keys)
    finally:
        access.revoke(viewer)
    get('/roster.json', 401, session)


if __name__ == '__main__':
    check(sys.argv[1])
