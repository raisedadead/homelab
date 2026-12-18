"""Package the prebuilt ARM64 gateway without a base image or a network."""

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from scripts.display_assets import ROOT


def local_docker() -> list[str]:
    if os.environ.get('BUILDX_BUILDER') or os.environ.get('BUILDKIT_HOST'):
        raise ValueError('Use the local Docker builder without overrides')
    endpoint = subprocess.check_output(
        ['docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'], text=True
    ).strip()
    if not endpoint.startswith('unix:///') or not Path(endpoint.removeprefix('unix://')).is_socket():
        raise ValueError('Expected a local Docker Unix socket')
    return ['docker', '--host', endpoint]


def release_labels(version: str, source: str | None = None) -> dict[str, str]:
    if not re.fullmatch(r'(0|[1-9][0-9]{0,5})(\.(0|[1-9][0-9]{0,5})){2}', version):
        raise ValueError('Expected a numeric major.minor.patch version')
    labels = {
        'org.opencontainers.image.source': 'https://github.com/raisedadead/homelab',
        'org.opencontainers.image.version': version,
    }
    if source is not None:
        if not re.fullmatch('[a-f0-9]{40}', source):
            raise ValueError('Expected a full reviewed commit SHA')
        labels['org.opencontainers.image.revision'] = source
    return labels


def build_release(version: str, binary: Path, *, source: str | None = None) -> dict[str, str]:
    labels = release_labels(version, source)
    if binary.is_symlink() or not binary.is_file():
        raise ValueError('Expected a regular gateway binary')
    with tempfile.TemporaryDirectory() as work:
        context = Path(work) / 'context'
        context.mkdir()
        executable = shutil.copyfile(binary, context / 'gateway')
        # Docker's --platform declares the architecture even for a wrong-host executable.
        with executable.open('rb') as stream:
            header = stream.read(20)
        if not header.startswith(b'\x7fELF\x02\x01') or int.from_bytes(header[18:20], 'little') != 183:
            raise ValueError('Expected a little-endian ELF64 AArch64 gateway')
        result = Path(work) / 'id'
        command = [*local_docker(), 'build', '--platform=linux/arm64', '--pull=false',
                   '--network=none', '--provenance=false']
        for key, value in labels.items():
            command.extend(['--label', f'{key}={value}'])
        subprocess.run([*command, '--iidfile', result, '--file', ROOT / 'gateway/Dockerfile', context], check=True)
        image = result.read_text().strip()
        if not re.fullmatch('sha256:[a-f0-9]{64}', image):
            raise ValueError('Expected an immutable build ID')
        return {'version': version, 'image': image}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version')
    parser.add_argument('binary', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(build_release(args.version, args.binary)))
    except ValueError as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
