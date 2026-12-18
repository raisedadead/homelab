"""Pair the native trial with disposable, networkless HA. Only tests/trial.mjs owns the pipes."""

import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from scripts.display_gateway import COOKIE
from scripts.display_image import local_docker
from scripts.display_source import watch
from scripts.display_trial import TrialGateway
from scripts.trial_light import TrialLight
from tests.gateway_lab import HOST, LOOPBACK, certificates, package_for

# As in tests/persistence-ha, preserve the actual HA handshake and frames. Each
# connection gets a fresh guest socket, never a Docker network or published port.
RELAY = '''
import os, select, socket, sys
with socket.create_connection(('127.0.0.1', 8123)) as peer:
    while True:
        ready, _, _ = select.select([0, peer], [], [])
        if peer in ready:
            if not (data := peer.recv(65536)):
                break
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        if 0 in ready:
            if not (data := os.read(0, 65536)):
                break
            peer.sendall(data)
'''


async def relay(listener, docker, cid):
    loop = asyncio.get_running_loop()
    async with asyncio.TaskGroup() as group:
        # Only the command adapter and read-only subscription need a connection.
        for _ in range(2):
            client, _ = await loop.sock_accept(listener)
            with client:
                client.setblocking(True)
                child = await asyncio.create_subprocess_exec(*docker, 'exec', '-i', cid, 'python', '-IB', '-c',
                                                             RELAY, stdin=client.fileno(), stdout=client.fileno())
            group.create_task(child.wait())
        listener.close()


async def denied(gateway, port, tls):
    access = gateway.access
    session = access.redeem(access.issue('probe', 60))
    assert session
    for origin, value in [(gateway.origin, ''), (gateway.origin, session), ('https://other.example.test', session)]:
        try:
            async with connect(f'wss://{gateway.host}/control', origin=origin, proxy=None,
                               additional_headers={'Cookie': f'{COOKIE}={value}'}, ssl=tls,
                               host=LOOPBACK, port=port, server_hostname=HOST):
                raise AssertionError('Unexpected control upgrade')
        except InvalidStatus as error:
            assert error.response.status_code == 403
    access.revoke('probe')


async def serve(work, ha, upstream, identities):
    assert ha.stdin and ha.stdout
    package = package_for(work, *identities)
    revision = json.loads((package / 'manifest.json').read_bytes())['revision']
    target, other = [d['id'] for d in json.loads((package / 'roster.json').read_bytes())['devices']]
    tls, client_tls, pin = certificates(work)
    with socket.socket() as reserved:
        reserved.bind((LOOPBACK, 0))
        port = reserved.getsockname()[1]
    origin = f'https://{HOST}:{port}'
    loop = asyncio.get_running_loop()
    stop = threading.Event()
    async with TrialLight(upstream, work / 'writer', target) as light:
        gateway = TrialGateway(origin, package, work / 'viewers', light, revision=revision)

        def publish(rows):
            loop.call_soon_threadsafe(gateway.publish, rows)

        async with gateway.trial(seconds=60) as code, gateway.server(LOOPBACK, port, tls) as server:
            await denied(gateway, port, client_tls)
            worker = asyncio.create_task(asyncio.to_thread(watch, upstream, work / 'reader', gateway.roster,
                                                            publish, stop))
            try:
                print(json.dumps({'origin': origin, 'pin': pin, 'code': code, 'target': target, 'other': other,
                                  'passive': gateway.access.issue('passive', 60)}), flush=True)
                while True:
                    try:
                        event = await asyncio.to_thread(input)
                    except EOFError:
                        return
                    if event == 'exit':
                        return
                    if event == 'revoke':
                        gateway.revoke()
                    elif event == 'drop-control':
                        control, = (ws for ws in server.connections if ws.request and ws.request.path == '/control')
                        await control.close(1011)
                    else:
                        ha.stdin.write((event + '\n').encode())
                        await ha.stdin.drain()
                        assert await asyncio.wait_for(ha.stdout.readline(), 7) == b'ok\n'
                    print('ok', flush=True)
            finally:
                stop.set()
                await asyncio.wait_for(worker, 5)


async def main(work):
    if sys.stdout.isatty():
        raise SystemExit('Run node tests/trial.mjs')
    docker = local_docker()
    cidfile = work / 'cid'
    env = {**os.environ, 'DOCKER_HOST': docker[-1], 'TRIAL_CIDFILE': str(cidfile)}
    env.pop('DOCKER_CONTEXT', None)
    ha = await asyncio.create_subprocess_exec('tests/ha-container', '--trial', env=env,
                                              stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    assert ha.stdin and ha.stdout
    try:
        identities = json.loads(await asyncio.wait_for(ha.stdout.readline(), 25))
        cid = cidfile.read_text().strip()
        assert re.fullmatch('[a-f0-9]{64}', cid)
        for name in ('reader', 'writer'):
            with (work / name).open('xb') as out:
                await asyncio.to_thread(subprocess.run, [*docker, 'exec', cid, 'cat', f'/config/credentials/{name}'],
                                        stdout=out, check=True, timeout=5)
        with socket.socket() as listener:
            listener.bind((LOOPBACK, 0))
            listener.listen(4)
            listener.setblocking(False)
            upstream = f'ws://{LOOPBACK}:{listener.getsockname()[1]}/api/websocket'
            async with asyncio.TaskGroup() as group:
                bridge = group.create_task(relay(listener, docker, cid))
                try:
                    await serve(work, ha, upstream, identities)
                finally:
                    bridge.cancel()
    finally:
        ha.stdin.close()
        assert await asyncio.wait_for(ha.wait(), 12) == 0


if __name__ == '__main__':
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as temp:
        asyncio.run(main(Path(temp).resolve()))
