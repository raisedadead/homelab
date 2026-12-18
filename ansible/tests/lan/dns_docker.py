"""Run the DNS probes from separate source addresses on an isolated Docker LAN."""

import asyncio
import os
import subprocess
import sys
from ipaddress import IPv4Address
from pathlib import Path
from tempfile import TemporaryDirectory

from dns import (
    Upstream,
    cached_answers,
    fixture_config,
    local_answers,
    public_answers,
    query,
    restricted_answers,
)


class Forwarder(Upstream):
    def datagram_received(self, packet, peer):
        self.online = not Path('/tmp/offline').exists()
        super().datagram_received(packet, peer)
        Path('/tmp/count').write_text(str(self.requests))


async def serve():
    await asyncio.get_running_loop().create_datagram_endpoint(Forwarder, local_addr=('172.29.71.3', 53))
    Path('/tmp/count').write_text('0')
    await asyncio.Event().wait()


async def probe(phase):
    server = ('172.29.71.2', 53)
    if phase == 'unknown':
        await query(server, 'display.lan.example.test', 'REFUSED')
        await query(server, 'www.example.test', 'REFUSED')
    elif phase == 'private':
        await local_answers(server)
        await query(server, IPv4Address(server[0]).reverse_pointer, 'NXDOMAIN', kind='PTR')
    elif phase == 'public':
        await public_answers(server)
    elif phase == 'restricted':
        await restricted_answers(server)
        await query(server, 'www.example.test', 'REFUSED')
    elif phase == 'cached':
        await cached_answers(server)
    elif phase == 'cold':
        await local_answers(server)
        await query(server, 'www.example.test', 'SERVFAIL')
        await query(server, 'display.lan.example.test', address='172.29.71.2')
    else:
        raise ValueError(phase)


def rehearse(lab):
    docker = ['docker', 'compose', '--env-file', os.devnull, '-p', lab.name,
              '-f', str(Path(__file__).with_suffix('.yml'))]

    def compose(*args, client='172.29.71.33'):
        return subprocess.check_output([*docker, *args], timeout=20, text=True,
                                       env={**os.environ, 'LAB': str(lab), 'CLIENT_IP': client})

    def run(ip, phase):
        compose('run', '--rm', '-T', '--pull', 'never', '--no-deps', 'client', '--probe', phase, client=ip)

    def count():
        return int(compose('exec', '-T', 'upstream', 'cat', '/tmp/count'))

    try:
        compose('up', '--detach', '--pull', 'never', '--no-build', '--wait', '--wait-timeout', '10',
                'upstream', 'resolver')
        run('172.29.71.65', 'unknown')
        run('172.29.71.17', 'private')
        assert count() == 0, 'private miss reached forwarder'
        run('172.29.71.17', 'public')
        run('172.29.71.33', 'restricted')
        assert count() == 3, 'restricted lookup reached forwarder'
        compose('exec', '-T', 'upstream', 'touch', '/tmp/offline')
        run('172.29.71.49', 'cached')
        assert count() == 3, 'cache hit reached forwarder'
        compose('restart', '--timeout', '1', 'resolver')
        run('172.29.71.33', 'restricted')
        assert count() == 3, 'cold restricted lookup reached forwarder'
        run('172.29.71.49', 'cold')
        assert count() > 3, 'cold admin lookup never reached forwarder'
    finally:
        compose('down', '--volumes', '--timeout', '1')
    print('DNS: isolated Docker source ACLs, private misses, cache and cold restart without WAN passed')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('DNS rehearsal requires Python assertions')
    if sys.argv[1] in ('--serve', '--probe'):
        if not Path('/.dockerenv').is_file():
            raise SystemExit('Synthetic DNS addresses are for the isolated Docker LAN only')
        asyncio.run(serve() if sys.argv[1] == '--serve' else probe(sys.argv[2]))
    else:
        endpoint = os.getenv('DOCKER_HOST') or subprocess.check_output(
            ['docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'], text=True
        )
        if not endpoint.startswith('unix://'):
            raise SystemExit('Local Docker required')
        with TemporaryDirectory(prefix='lan-dns-') as temp:
            lab = Path(temp)
            config = lab / 'unbound.conf'
            config.write_text(fixture_config(Path(sys.argv[1])))
            config.chmod(0o644)  # Non-root container reads only this fictional fixture.
            rehearse(lab)
