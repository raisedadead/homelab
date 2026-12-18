"""Build and smoke one local ARM64 candidate; no registry access or publication."""

import argparse
import json
import shutil
import subprocess
import tarfile
import tempfile
from hashlib import sha256
from pathlib import Path

from scripts.display_assets import FILES, ROOT
from scripts.display_image import build_release, local_docker, release_labels


def stage_sources(destination: Path) -> None:
    """Scan and compile the same public inputs, outside the checkout."""
    destination.mkdir(mode=0o700)
    modules = ('access', 'assets', 'feed', 'main', 'office', 'office/home', 'office/scope',
               'package', 'probe', 'server')
    for name in (
        'gateway/Cargo.toml', 'gateway/Cargo.lock', 'gateway/Dockerfile',
        *(f'gateway/src/{module}.rs' for module in modules),
        *FILES.values(), 'display/pair.html', 'display/pair.js',
        'display/office.html', 'display/office.js', 'display/office.css',
        'display/light-controls.js', 'display/light-controls.css',
    ):
        path = ROOT / name
        if not path.is_relative_to(ROOT) or path.resolve() != path or not path.is_file():
            raise ValueError('Expected a regular public source file')
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


def config_digest(path: Path, version: str, *, source: str | None = None) -> str:
    # Docker's image ID can name a manifest rather than its config. Read the
    # exact config bytes from the single platform archive consumed by Trivy.
    with tarfile.open(path, 'r:') as archive:
        def read(name):
            member = archive.getmember(name)
            if not member.isfile():
                raise ValueError('Expected a regular image metadata file')
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError('Missing image metadata')
            return stream.read()

        manifest, = json.loads(read('manifest.json'))
        raw = read(manifest['Config'])
    info = json.loads(raw)
    runtime = info['config']
    if (info['os'] != 'linux' or info['architecture'] != 'arm64' or len(manifest['Layers']) != 1
            or runtime.get('User') != '10001:10001' or runtime.get('Entrypoint') != ['/gateway']
            or runtime.get('Cmd') or runtime.get('Labels') != release_labels(version, source)):
        raise ValueError('Unexpected gateway image or runtime')
    return 'sha256:' + sha256(raw).hexdigest()


def main():
    from tests.gateway_container import smoke

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version')
    parser.add_argument('binary', type=Path)
    parser.add_argument('--source', help='Reviewed commit on protected main; omit for local builds')
    parser.add_argument('--archive', type=Path, help='Keep a new local scan archive')
    parser.add_argument('--result', type=Path, help='Write candidate JSON to a new file instead of stdout')
    args = parser.parse_args()
    release = build_release(args.version, args.binary, source=args.source)
    image = release['image']
    docker = local_docker()
    with tempfile.TemporaryDirectory() as work:
        path = args.archive or Path(work) / 'gateway.tar'
        with path.open('xb') as stream:
            subprocess.run([*docker, 'image', 'save', '--platform=linux/arm64', image], stdout=stream, check=True)
        release['config'] = config_digest(path, args.version, source=args.source)
    smoke(docker, image, args.version)
    if args.result is None:
        print(json.dumps(release))
    else:
        with args.result.open('x') as stream:
            json.dump(release, stream)


if __name__ == '__main__':
    main()
