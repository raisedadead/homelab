"""Use the cached ACME client and a private authority, not a DNS provider token."""

import subprocess
import sys
from pathlib import Path


def authorize(name):
    image = ('homeassistant/home-assistant:2026.12.2@sha256:'
             '03c0f60f78b6957be16883a996aca11ba3b8bb9cdde4110e6f926a85cdcb2c6d')
    subprocess.run(['docker', 'run', '--rm', '--pull=never', '--network=none', '--read-only',
                    '--user=10001:10001', '--cap-drop=ALL', '--security-opt=no-new-privileges',
                    '--entrypoint=python', '-i', image, '-IB', '-', name],
                   input=Path(__file__).read_bytes(), check=True, timeout=10)


if __name__ == '__main__':
    import secrets
    import socket
    from concurrent.futures import ThreadPoolExecutor

    import dns.message
    import dns.query
    import dns.rrset
    import josepy
    from acme.challenges import DNS01
    from cryptography.hazmat.primitives.asymmetric import ec

    key = josepy.JWKEC(key=ec.generate_private_key(ec.SECP256R1()))
    challenge = DNS01(token=secrets.token_bytes(32))
    name = sys.argv[1]
    owner = challenge.validation_domain_name(name.removeprefix('*.')) + '.'
    target = owner if name.startswith('*.') else 'trial.challenge.example.test.'
    response, proof = challenge.response_and_validation(key)
    assert response.verify(challenge, key.public_key())
    expected = challenge.validation(key.public_key()).encode()

    # Separate from the split-horizon LAN resolver: only a TXT RRset is writable.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as authority, ThreadPoolExecutor(1) as pool:
        authority.bind(('127.0.0.1', 0))
        authority.settimeout(2)

        records = set()

        def lookup_txt():
            lookup = pool.submit(dns.query.udp, dns.message.make_query(owner, 'TXT'),
                                 '127.0.0.1', port=authority.getsockname()[1], timeout=2)
            packet, peer = authority.recvfrom(4096)
            query = dns.message.from_wire(packet)
            reply = dns.message.make_response(query)
            if target != owner:
                reply.answer.append(dns.rrset.from_text(owner, 30, 'IN', 'CNAME', target))
            if records:
                reply.answer.append(dns.rrset.from_text(target, 30, 'IN', 'TXT', *records))
            authority.sendto(reply.to_wire(), peer)
            chain = lookup.result().resolve_chaining()
            assert chain.canonical_name.to_text() == target
            return {b''.join(rr.strings) for rr in chain.answer or ()}

        assert not lookup_txt()
        records.add('stale-proof')
        stale = lookup_txt()
        assert stale == {b'stale-proof'} and expected not in stale
        records.add(proof)
        records.add('concurrent-proof')
        others = stale | {b'concurrent-proof'}
        assert lookup_txt() == others | {expected}
        records.remove(proof)
        assert lookup_txt() == others, 'Incorrect TXT cleanup'
