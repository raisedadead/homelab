"""Loopback HA, Unix display and separate clients inside the isolated edge rehearsal."""

import base64
import hashlib
import json
import os
import socket
import ssl
import sys
from http.client import HTTPResponse
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import UnixStreamServer
from threading import Thread

EDGE = '172.29.74.2'
DISPLAY = 'display.lan.example.test'
HA = 'ha.lan.example.test'


def _accept(key: str) -> str:
    challenge = (key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode('ascii')
    digest = hashlib.sha1(challenge, usedforsecurity=False).digest()
    return base64.b64encode(digest).decode('ascii')


class Upstream(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def do_GET(self):
        if self.headers.get('Upgrade', '').lower() == 'websocket':
            # RFC 6455 opening handshake followed by one unmasked text frame.
            self.send_response(101)
            self.send_header('Upgrade', 'websocket')
            self.send_header('Connection', 'Upgrade')
            self.send_header('Sec-WebSocket-Accept', _accept(self.headers['Sec-WebSocket-Key']))
            self.end_headers()
            self.wfile.write(b'\x81\x02ok')
            self.close_connection = True
            return
        peer = self.client_address[0] if self.client_address else 'socket'
        payload = json.dumps([peer, self.headers['Host'], self.headers['Origin'],
                              self.headers['X-Forwarded-For'], self.headers['X-Forwarded-Host'],
                              self.headers['X-Forwarded-Proto']]).encode()
        self.send_response(200)
        self.send_header('Connection', 'close')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def address_string(self):
        return self.client_address[0] if self.client_address else 'socket'


def serve():
    os.umask(0o177)
    with HTTPServer(('127.0.0.1', 8123), Upstream) as ha, UnixStreamServer('/run/lan/display.sock', Upstream) as display:
        Thread(target=display.serve_forever, daemon=True).start()
        ha.serve_forever()


def probe(client):
    context = ssl.create_default_context(cafile='/ca.crt')

    def request(name, status, host=None, extra=''):
        with socket.create_connection((EDGE, 443), timeout=2) as conn, context.wrap_socket(conn, server_hostname=name) as tls:
            cert = tls.getpeercert()
            assert cert and cert.get('subjectAltName') == (('DNS', name),)
            key = base64.b64encode(os.urandom(16)).decode('ascii') if status == 101 else None
            connection = 'Connection: close'
            if key is not None:
                connection = ('Upgrade: websocket\r\nSec-WebSocket-Version: 13\r\n'
                              f'Sec-WebSocket-Key: {key}\r\nConnection: Upgrade')
            tls.sendall((f'GET / HTTP/1.1\r\nHost: {host or name}\r\nOrigin: https://{name}\r\n'
                         f'{extra}{connection}\r\n\r\n').encode())
            with HTTPResponse(tls) as response:
                response.begin()
                assert response.status == status, (name, host, extra, response.status)
                if key is not None:
                    assert response.headers['Sec-WebSocket-Accept'] == _accept(key)
                    assert response.fp and response.fp.read(4) == b'\x81\x02ok'
                if status == 200:
                    assert json.loads(response.read()) == ['socket' if name == DISPLAY else '127.0.0.1',
                                                           name, f'https://{name}', client, host or name, 'https']

    for name, sibling in ((DISPLAY, HA), (HA, DISPLAY)):
        if client == '172.29.74.65':
            request(name, 403)
            request(name, 400, extra='X-Forwarded-For: 172.29.74.33\r\n')
            continue
        request(name, 200)
        if name == DISPLAY:
            request(name, 200, host=name + ':443')
        request(name, 101)
        request(name, 421, host=sibling)
        request(name, 403, host=name + ':8123')
        for header in ('Forwarded', 'X-Forwarded-For', 'X-Forwarded-Host', 'X-Forwarded-Proto',
                       'X-Forwarded-Port', 'X-Real-IP'):
            request(name, 400, extra=f'{header}: forged\r\n')
    try:
        request('other.lan.example.test', 403)
    except ssl.SSLError:
        pass
    else:
        raise AssertionError('Unapproved TLS name accepted')
    for port in (80, 2019, 8123):
        with socket.socket() as conn:
            conn.settimeout(1)
            assert conn.connect_ex((EDGE, port)) != 0


if __name__ == '__main__':
    if sys.argv[1] == 'serve':
        serve()
    else:
        probe(sys.argv[1])
