"""Build, smoke and scan a reviewed local gateway. Only --publish pushes and signs."""

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
from io import BytesIO
from pathlib import Path

from gateway.ci import evidence, publish, scan

APP = Path(__file__).resolve().parents[2]
ROOT = APP.parents[1]
INPUTS = ('gateway', 'scripts', 'display', 'shared', 'tests/*.py', 'tests/fixtures/display.svg')


def _validate(args):
    if 'GITHUB_ACTIONS' in os.environ:
        raise ValueError('Use a local operator checkout, not GitHub Actions')
    if not re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,6}){2}', args.version):
        raise ValueError('Expected numeric major.minor.patch')
    if not re.fullmatch('[a-f0-9]{40}', args.source):
        raise ValueError('Expected the exact reviewed commit SHA')
    if not re.fullmatch(publish.ACCOUNT, args.owner):
        raise ValueError('Expected a lowercase GitHub owner')
    if not args.wheel.is_absolute() or not args.wheel.is_file():
        raise ValueError('Use an absolute local wheel path')
    output = args.output
    if (not output.is_absolute() or output.resolve() != output or output.is_relative_to(ROOT)
            or os.path.lexists(output)):
        raise ValueError('Choose a new absolute output directory outside the checkout without symlinks')
    parent = output.parent.stat()
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid()
            or stat.S_IMODE(parent.st_mode) != 0o700):
        raise ValueError('Use an existing private 0700 parent directory')


def _checkout(source: str, tree: Path):
    def git(*args):
        return subprocess.check_output(['git', '--no-replace-objects', *args], cwd=ROOT,
                                       env={'PATH': os.environ['PATH'], 'GIT_NO_LAZY_FETCH': '1',
                                            'GIT_TERMINAL_PROMPT': '0'}, stderr=subprocess.DEVNULL)

    app = APP.relative_to(ROOT).as_posix()
    if git('rev-parse', '--verify', 'HEAD').decode().strip() != source:
        raise ValueError('HEAD must match the approved source')
    if git('status', '--porcelain', '--untracked-files=all', '--', app):
        raise ValueError('Use a clean dashboard checkout')
    # Never walk the working tree for build inputs, including ignored local data.
    data = git('archive', '--format=tar', f'{source}:{app}', '--', *INPUTS)
    with tarfile.open(fileobj=BytesIO(data), mode='r:') as tar:
        if any(not (entry.isfile() or entry.isdir()) for entry in tar):
            raise ValueError('Unexpected links or special files in reviewed source')
        tar.extractall(tree, filter='data')
    # Also catch ignored/untracked publisher modules and skip-worktree changes.
    for filename in (__file__, publish.__file__, scan.__file__, evidence.__file__):
        path = Path(filename)
        expected = tree / 'gateway/ci' / path.name
        if path.resolve() != APP / 'gateway/ci' / path.name or path.read_bytes() != expected.read_bytes():
            raise ValueError('Publisher must match the reviewed commit')


def _build(tree: Path, version: str, wheel: Path, archive: Path):
    # Discover the operator's selected socket without handing the build their Docker config.
    context = {key: os.environ[key] for key in ('PATH', 'HOME', 'DOCKER_CONTEXT', 'DOCKER_HOST',
                                               'BUILDX_BUILDER', 'BUILDKIT_HOST') if key in os.environ}
    python = [sys.executable, '-EsB']
    docker = json.loads(subprocess.check_output(
        [*python, '-c', 'import json; from scripts.display_image import local_docker; print(json.dumps(local_docker()))'],
        cwd=tree, env=context, stderr=subprocess.DEVNULL))
    home = archive.parent / 'home'
    home.mkdir(mode=0o700)
    env = {'PATH': os.environ['PATH'], 'HOME': str(home), 'DOCKER_CONFIG': str(home / '.docker'),
           'DOCKER_HOST': docker[-1], 'DOCKER_DEFAULT_PLATFORM': 'linux/arm64',
           'BUILDX_NO_DEFAULT_ATTESTATIONS': '1'}
    # Legacy Docker builders can emit progress to stdout even without a TTY.
    result = archive.parent / 'candidate.json'
    subprocess.run([*python, '-m', 'gateway.ci.build', version, wheel, '--archive', archive, '--result', result],
                   cwd=tree, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    candidate = json.loads(result.read_bytes())
    if (candidate.get('version') != version or not archive.is_file()
            or not all(re.fullmatch('sha256:[a-f0-9]{64}', candidate.get(key, '')) for key in ('image', 'config'))):
        raise ValueError('Invalid ARM64 build result')
    return docker, candidate['image'], candidate['config']


def _release(args):
    _validate(args)
    with tempfile.TemporaryDirectory() as work:
        tree = Path(work).resolve() / 'app'
        archive = tree.parent / 'gateway.tar'
        _checkout(args.source, tree)
        if args.publish:
            evidence.trusted_key()
            if not os.environ.get('SSH_AUTH_SOCK') or not Path(os.environ['SSH_AUTH_SOCK']).is_socket():
                raise ValueError('An operator SSH agent is required to sign')
        args.output.mkdir(mode=0o700)
        docker, image, config = _build(tree, args.version, args.wheel, archive)
        sbom = args.output / 'sbom.spdx.json'
        scan.scan(archive, sbom)
        digest = evidence.check_sbom(sbom)
        if not args.publish:
            return {'image': image, 'config': config, 'sbom_sha256': digest}
        remote = publish.publish(args.owner, args.source, image, config, docker)
        if evidence.check_sbom(sbom) != digest:
            raise ValueError('Inventory changed during publication; refusing to sign')
        build = evidence.sign_release(args.output, args.source, args.version, remote)
        return {'gateway_build': build, 'gateway_evidence_dir': str(args.output)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('version')
    parser.add_argument('wheel', type=Path)
    parser.add_argument('--source', required=True)
    parser.add_argument('--owner', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--publish', action='store_true', help='Approve pushing this build and signing its evidence')
    args = parser.parse_args(argv)
    try:
        result = _release(args)
    except (OSError, subprocess.SubprocessError, tarfile.TarError):
        parser.error('Local release failed; check checkout, permissions, cached inputs and tools')
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result))


if __name__ == '__main__':
    main()
