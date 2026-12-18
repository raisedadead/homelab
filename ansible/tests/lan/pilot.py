"""Exercise the rendered single-client policy twice with fresh service and client state."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from edge import issue


def rehearse(lab):
    docker = ['docker', 'compose', '--env-file', os.devnull, '-p', lab.name,
              '-f', str(Path(__file__).with_suffix('.yml'))]

    def compose(*args, client='172.29.74.33'):
        subprocess.run([*docker, *args], check=True, timeout=25,
                       env={**os.environ, 'LAB': str(lab), 'CLIENT_IP': client})

    # Recreate the entire shared network namespace, including Unbound's empty
    # cache, rather than restarting just one member of the namespace.
    for phase in ('initial', 'cold restart'):
        try:
            compose('up', '--pull', 'never', '--no-build', '--wait', '--wait-timeout', '10',
                    'resolver', 'edge', 'trial')
            for client in ('172.29.74.33', '172.29.74.32'):
                compose('run', '--rm', '-T', '--no-deps', '--pull', 'never', 'client', client,
                        client=client)
        finally:
            compose('down', '--volumes', '--timeout', '1')
        print(f'PASS ({phase}): one-client DNS to HTTPS, recursion, sibling and direct-port denials')


if __name__ == '__main__':
    endpoint = os.getenv('DOCKER_HOST')
    if os.getenv('DOCKER_CONTEXT') or not endpoint:
        endpoint = subprocess.check_output(
            ['docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'], text=True)
    if not endpoint.startswith('unix://'):
        raise SystemExit('Local Docker socket required')
    with TemporaryDirectory(prefix='lan-pilot-') as directory:
        lab = Path(directory).resolve()
        os.umask(0o022)  # Non-root guests read individual mounts, not the private parent.
        for name in ('unbound.conf', 'Caddyfile'):
            (lab / name).write_bytes((Path(sys.argv[1]) / name).read_bytes())
        # Bypass Docker's embedded resolver so Unbound sees the actual source.
        (lab / 'resolv.conf').write_text('nameserver 172.29.74.2\n')
        issue(lab)
        rehearse(lab)
