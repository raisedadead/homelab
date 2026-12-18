"""Use the cached ACME client and a private authority, not a DNS provider token."""

import subprocess
from pathlib import Path


def authorize():
    image = ('homeassistant/home-assistant:2026.12.2@sha256:'
             '03c0f60f78b6957be16883a996aca11ba3b8bb9cdde4110e6f926a85cdcb2c6d')
    subprocess.run(['docker', 'run', '--rm', '--pull=never', '--network=none', '--read-only',
                    '--user=10001:10001', '--cap-drop=ALL', '--security-opt=no-new-privileges',
                    '--entrypoint=python', '-i', image, '-IB', '-'],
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
    owner = challenge.validation_domain_name('lan.example.test') + '.'
    response, proof = challenge.response_and_validation(key)
    assert response.verify(challenge, key.public_key())
    expected = challenge.validation(key.public_key())

    # Separate from the split-horizon LAN resolver: only a TXT RRset is writable.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as authority, ThreadPoolExecutor(1) as pool:
        authority.bind(('127.0.0.1', 0))
        authority.settimeout(2)

        def verify(record):
            lookup = pool.submit(dns.query.udp, dns.message.make_query(owner, 'TXT'),
                                 '127.0.0.1', port=authority.getsockname()[1], timeout=2)
            packet, peer = authority.recvfrom(4096)
            query = dns.message.from_wire(packet)
            reply = dns.message.make_response(query)
            if record and query.question[0].name.to_text() == owner:
                reply.answer.append(dns.rrset.from_text(owner, 30, 'IN', 'TXT', record))
            authority.sendto(reply.to_wire(), peer)
            return any(rr.strings == (expected.encode(),) for answer in lookup.result().answer for rr in answer)

        assert not verify('stale-proof')
        assert verify(proof)
        assert not verify(None), 'TXT challenge survived cleanup'
