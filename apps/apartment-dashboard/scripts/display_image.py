"""Build an ARM64 gateway from an approved local Python digest and locked offline wheel."""

import argparse
import json
import os
import re
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from scripts.display_assets import ROOT
from scripts.display_release import publish, read

BASE = 'python:3.13-alpine@sha256:2dafa4c95926379dcc636436837cce19e084c7c42cf65f141e011529febca06e'
# uv.lock: websockets-15.0.1-py3-none-any.whl. No pip, index or build-time network.
WHEEL = 'f7a866fbc1e97b5c617ee4116daaa09b722101d4a3c170c787450ba409f9736f'


def local_docker() -> list[str]:
    if os.environ.get('BUILDX_BUILDER') or os.environ.get('BUILDKIT_HOST'):
        raise ValueError('Use the local Docker builder without overrides')
    endpoint = subprocess.check_output(
        ['docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'], text=True
    ).strip()
    if not endpoint.startswith('unix:///') or not Path(endpoint.removeprefix('unix://')).is_socket():
        raise ValueError('Expected a local Docker Unix socket')
    return ['docker', '--host', endpoint]


def build(base: str, context: Path) -> str:
    docker = local_docker()
    image = json.loads(subprocess.check_output([*docker, 'image', 'inspect', base]))[0]
    if image['Architecture'] != 'arm64' or image['Os'] != 'linux':
        raise ValueError('Expected a locally cached Linux ARM64 image')
    with tempfile.TemporaryDirectory() as work:
        result = Path(work) / 'id'
        subprocess.run([*docker, 'build', '--network=none', '--pull=false', '--build-arg', f'BASE={base}',
                        '--label', 'org.opencontainers.image.source=https://github.com/raisedadead/homelab',
                        '--iidfile', result, '--file', ROOT / 'gateway/Dockerfile', context], check=True)
        return result.read_text().strip()


def build_release(version: str, base: str, wheel: Path) -> dict:
    if not re.fullmatch(r'python:3\.13-alpine@sha256:[a-f0-9]{64}', base):
        raise ValueError('Expected an approved Python image digest')
    with tempfile.TemporaryDirectory() as work, wheel.open('rb') as source:
        if sha256(source.read()).hexdigest() != WHEEL:
            raise ValueError('Expected the locked websockets 15.0.1 pure Python wheel')
        context = Path(work).resolve()
        release = publish(ROOT, context / 'app', version=version)
        (context / 'app/ready.py').write_bytes(read(ROOT / 'gateway/ready.py', source=True))
        with ZipFile(source) as archive:
            archive.extractall(context / 'app')
        return {**release, 'image': build(base, context)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version')
    parser.add_argument('base', help='python:3.13-alpine@sha256:<approved digest>')
    parser.add_argument('wheel', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(build_release(args.version, args.base, args.wheel)))
    except ValueError as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
