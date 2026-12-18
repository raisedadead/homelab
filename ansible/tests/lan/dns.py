#!/usr/bin/env python3
"""Exercise the rendered fictional LAN with local Unbound and dig, without WAN."""

import argparse
import asyncio
import os
import re
import socket
import struct
from contextlib import asynccontextmanager
from ipaddress import IPv4Network
from pathlib import Path
from tempfile import TemporaryDirectory


class Upstream(asyncio.DatagramProtocol):
    """A counted UDP forwarder. Never recurse; drop packets during the outage."""

    requests = 0
    online = True

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, packet, peer):
        self.requests += 1
        if not self.online:
            return
        # Echo one uncompressed question, excluding any EDNS options.
        question = packet[12 : packet.index(b"\0", 12) + 5]
        label = question[1 : 1 + question[0]].lower()
        if label == b"absent":
            zone = b"\x07example\x04test\0"
            soa = b"\x02ns" + zone + b"\x0ahostmaster" + zone
            soa += struct.pack("!5I", 1, 3600, 600, 86400, 20)
            header = struct.pack("!5H", 0x8183, 1, 0, 1, 0)
            record = zone + struct.pack("!HHIH", 6, 1, 20, len(soa)) + soa
        else:
            ttl = 7200 if label == b"long" else 30
            header = struct.pack("!5H", 0x8180, 1, 1, 0, 0)
            record = struct.pack("!HHHIH", 0xC00C, 1, 1, ttl, 4) + socket.inet_aton("192.0.2.1")
        self.transport.sendto(packet[:2] + header + question + record, peer)


def fixture_config(rendered):
    source = (rendered / "unbound.conf").read_text()
    endpoints = re.findall(r"^\s*((?:interface|port|forward-addr):.*)$", source, re.MULTILINE)
    if endpoints != ["interface: 172.29.71.2", "port: 53", "forward-addr: 172.29.71.3"]:
        raise ValueError("expected the rendered ansible/tests/lan/inventory.yml fixture")
    # Remove Unbound's built-in .test zone so it cannot hide forwarding bugs.
    return source.replace("server:\n", 'server:\n    local-zone: "test." nodefault\n    outbound-msg-retry: 1\n')


def loopback_config(source, port, upstream_port, trusted):
    # Use both loopbacks for distinct clients without adding any IP aliases.
    blocked = IPv4Network("0.0.0.0/0").address_exclude(IPv4Network("127.0.0.0/8"))
    settings = [
        "interface: 127.0.0.1",
        "interface: ::1",
        "do-not-query-localhost: no",
        "do-not-query-address: ::/0",
        *(f"do-not-query-address: {net}" for net in blocked),
    ]
    config = (
        source.replace("interface: 172.29.71.2", "\n    ".join(settings))
        .replace("port: 53", f"port: {port}")
        .replace("do-ip6: no", "do-ip6: yes")
        .replace("forward-addr: 172.29.71.3", f"forward-addr: 127.0.0.1@{upstream_port}")
        .replace("172.29.71.32/28", "::1/128")
    )
    return config.replace(trusted, "127.0.0.1/32") if trusted else config


@asynccontextmanager
async def resolver(source, directory, upstream_port, trusted):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        conf = directory / "unbound.conf"
        conf.write_text(loopback_config(source, port, upstream_port, trusted))
    process = await asyncio.create_subprocess_exec(
        "unbound", "-dd", "-c", conf, stderr=asyncio.subprocess.PIPE
    )
    try:
        async with asyncio.timeout(3):
            while line := await process.stderr.readline():
                if b"start of service" in line:
                    break
                if b"error:" in line:
                    raise RuntimeError(line.decode())
            else:
                raise RuntimeError("Unbound stopped before startup")
        yield ("127.0.0.1", port), ("::1", port)
    finally:
        if process.returncode is None:
            process.terminate()
        await process.wait()


async def query(server, name, status="NOERROR", *, tcp=False, kind="A", address=None, ttl=None):
    host, port = server
    dig = await asyncio.create_subprocess_exec(
        "dig",
        f"@{host}",
        "-p",
        str(port),
        name + ".",
        kind,
        "+tcp" if tcp else "+notcp",
        "+tries=1",
        "+time=4",
        "+noall",
        "+comments",
        "+answer",
        "+authority",
        stdout=asyncio.subprocess.PIPE,
    )
    result = (await dig.communicate())[0].decode()
    assert dig.returncode == 0 and f"status: {status}," in result, (name, result)
    records = [line.split() for line in result.splitlines() if line and not line.startswith(";")]
    answers = [row for row in records if row[3] == kind]
    if address:
        assert len(answers) == 1 and answers[0][0] == name + "." and answers[0][4] == address, result
    else:
        assert not answers, result
    if ttl:
        assert records and 0 < int(records[0][1]) <= ttl, result


async def local_answers(server):
    for name in (
        "home.lan.example.test",
        "display.lan.example.test",
        "console.lan.example.test",
        "home.example.test",
    ):
        await query(server, name, address="172.29.71.2", ttl=60)
    await query(server, "unknown.lan.example.test", "NXDOMAIN", ttl=60)
    await query(server, "home.example.test", kind="AAAA")
    await query(server, "lan.example.test", "REFUSED", kind="DS")


async def restricted_answers(server):
    await query(server, "display.lan.example.test", tcp=True, address="172.29.71.2")
    await query(server, "nested.unknown.lan.example.test", "NXDOMAIN")
    await query(server, "cold.example.test", "REFUSED")


async def public_answers(server):
    await query(server, "www.example.test", address="192.0.2.1", ttl=30)
    await query(server, "long.example.test", address="192.0.2.1", ttl=3600)
    await query(server, "absent.example.test", "NXDOMAIN", ttl=20)


async def cached_answers(server):
    await query(server, "www.example.test", tcp=True, address="192.0.2.1", ttl=30)
    await query(server, "absent.example.test", "NXDOMAIN", ttl=20)


async def rehearse(source, directory):
    transport, upstream = await asyncio.get_running_loop().create_datagram_endpoint(
        Upstream, local_addr=("127.0.0.1", 0)
    )
    upstream_port = transport.get_extra_info("sockname")[1]
    try:
        async with resolver(source, directory, upstream_port, None) as (unknown, _):
            await query(unknown, "display.lan.example.test", "REFUSED")
        async with resolver(source, directory, upstream_port, "172.29.71.16/28") as (home, restricted):
            await local_answers(home)
            await restricted_answers(restricted)
            assert upstream.requests == 0, "private or restricted query escaped"
            await public_answers(home)
            await query(restricted, "www.example.test", "REFUSED")
            assert upstream.requests == 3
            upstream.online = False
            await cached_answers(home)
            assert upstream.requests == 3, "cache hit sent upstream"
        async with resolver(source, directory, upstream_port, "172.29.71.48/28") as (admin, restricted):
            await local_answers(admin)
            await restricted_answers(restricted)
            assert upstream.requests == 3
            await query(admin, "www.example.test", "SERVFAIL")
            assert upstream.requests > 3, "cold trusted lookup never tried the forwarder"
            await query(admin, "display.lan.example.test", address="172.29.71.2")
    finally:
        transport.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("DNS rehearsal requires Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rendered", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        os.environ["HOME"] = temp  # No per-user dig options.
        asyncio.run(rehearse(fixture_config(args.rendered), Path(temp)))
    print("DNS: local answers, ACLs, cache, WAN loss and cold restart passed on loopback")
