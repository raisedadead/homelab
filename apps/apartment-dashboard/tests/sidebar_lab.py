"""Run only from tests/sidebar.mjs. Two loopback TLS origins, one networkless HA guest."""

import asyncio
import json
import os
import re
import socket
import sys
import tempfile
from pathlib import Path

from scripts.display_gateway import Gateway
from scripts.display_image import local_docker
from tests.gateway_lab import HOST, LOOPBACK, PARENT, certificates, package_for
from tests.trial_lab import RELAY


async def copy(source, destination):
    try:
        while chunk := await source.read(65536):
            destination.write(chunk)
            await destination.drain()
    except ConnectionError:
        # Navigating away can abort an in-flight asset or WebSocket.
        pass
    finally:
        destination.close()


async def proxy(docker, cid, reader, writer):
    # The same byte relay as the light trial, once per HTTP/1.1 or WebSocket
    # connection. Serve HA's own HTML, bundles, authentication and WebSockets.
    child = await asyncio.create_subprocess_exec(*docker, 'exec', '-i', cid, 'python', '-IB', '-c', RELAY,
                                                 stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    assert child.stdin and child.stdout
    try:
        async with asyncio.TaskGroup() as group:
            group.create_task(copy(reader, child.stdin))
            group.create_task(copy(child.stdout, writer))
    finally:
        # Drain any final bytes if the browser closed during a response.
        await asyncio.wait_for(child.communicate(), 5)


async def serve(work, ha, replies, origin, port, docker, cid, initial):
    assert ha.stdin and ha.stdout
    tls, _, pin = certificates(work)
    package = package_for(work, initial['registry_id'])
    commands = asyncio.StreamReader()
    transport, _ = await asyncio.get_running_loop().connect_read_pipe(lambda: asyncio.StreamReaderProtocol(commands),
                                                                     sys.stdin)
    try:
        async with asyncio.TaskGroup() as clients:
            def accept(reader, writer):
                clients.create_task(proxy(docker, cid, reader, writer))

            async with await asyncio.start_server(accept, LOOPBACK, 0, ssl=tls, ssl_handshake_timeout=5) as frontend:
                parent = f'https://{PARENT}:{frontend.sockets[0].getsockname()[1]}'
                gateway = Gateway(origin, parent, package, work / 'viewers')
                gateway.publish(initial['readings'])
                async with gateway.server(LOOPBACK, port, tls):
                    print(json.dumps({'origin': origin, 'parent': parent, 'pin': pin, 'token': initial['token'],
                                      'code': gateway.access.issue('sidebar', 120)}), file=replies, flush=True)
                    while event := await commands.readline():
                        if event == b'revoke\n':
                            gateway.access.revoke('sidebar')
                        elif event in (b'change\n', b'loss\n', b'recover\n'):
                            ha.stdin.write(event)
                            await ha.stdin.drain()
                            gateway.publish(json.loads(await asyncio.wait_for(ha.stdout.readline(), 7)))
                        else:
                            raise ValueError('Unknown sidebar command')
                        print('ok', file=replies, flush=True)
                frontend.close()
                frontend.abort_clients()
    finally:
        transport.close()


async def main(work, replies):
    docker = local_docker()
    cidfile = work / 'cid'
    with socket.socket() as reserved:
        reserved.bind((LOOPBACK, 0))
        port = reserved.getsockname()[1]
        origin = f'https://{HOST}:{port}'
        env = {**os.environ, 'DOCKER_HOST': docker[-1], 'SIDEBAR_CIDFILE': str(cidfile), 'SIDEBAR_ORIGIN': origin}
        env.pop('DOCKER_CONTEXT', None)
        ha = await asyncio.create_subprocess_exec('tests/ha-container', '--sidebar', env=env,
                                                  stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    assert ha.stdin and ha.stdout
    try:
        initial = json.loads(await asyncio.wait_for(ha.stdout.readline(), 30))
        cid = cidfile.read_text().strip()
        assert re.fullmatch('[a-f0-9]{64}', cid)
        async with asyncio.timeout(80):
            await serve(work, ha, replies, origin, port, docker, cid, initial)
    finally:
        ha.stdin.close()
        assert await asyncio.wait_for(ha.wait(), 12) == 0


if __name__ == '__main__':
    os.umask(0o077)
    # Private child descriptor, never stdout or a command-line argument.
    with os.fdopen(3, 'w') as channel, tempfile.TemporaryDirectory() as temp:
        asyncio.run(main(Path(temp).resolve(), channel))
