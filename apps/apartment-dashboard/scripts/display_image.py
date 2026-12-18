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
from scripts.display_release import publish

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
                        '--iidfile', result, '--file', ROOT / 'gateway/Dockerfile', context], check=True)
        return result.read_text().strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version')
    parser.add_argument('base', help='python:3.13-alpine@sha256:<approved digest>')
    parser.add_argument('wheel', type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r'python:3\.13-alpine@sha256:[a-f0-9]{64}', args.base):
        parser.error('Expected an approved Python image digest')
    with tempfile.TemporaryDirectory() as work, args.wheel.open('rb') as wheel:
        if sha256(wheel.read()).hexdigest() != WHEEL:
            parser.error('Expected the locked websockets 15.0.1 pure Python wheel')
        context = Path(work).resolve()
        release = publish(ROOT, context / 'app', version=args.version)
        with ZipFile(wheel) as archive:
            archive.extractall(context / 'app')
        print(json.dumps({**release, 'image': build(args.base, context)}))


if __name__ == '__main__':
    main()
