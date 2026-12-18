"""Stage a verified public gateway digest on the local Docker daemon."""

import json
import os
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

DOCKER = '/usr/bin/docker'
IMAGE = r'ghcr\.io/raisedadead/apartment-gateway@sha256:[0-9a-f]{64}'


def request(pairs):
    data = dict(pairs)
    if len(pairs) != 1 or 'image' not in data:
        raise ValueError
    if not isinstance(data['image'], str) or not re.fullmatch(IMAGE, data['image']):
        raise ValueError
    return data


def runtime():
    if os.geteuid() != 0:
        raise PermissionError
    with open('/proc/self/mounts') as mounts:
        if [row.split()[2] for row in mounts if row.split()[1] == '/run'] != ['tmpfs']:
            raise PermissionError
    return '/run'


def docker(config, *args):
    # Empty PATH directory prevents Docker from discovering a credential helper.
    return subprocess.run(
        [DOCKER, '--host', 'unix:///var/run/docker.sock', '--config', config, 'image', *args],
        env={'HOME': config, 'PATH': config}, cwd=config,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if args[0] == 'inspect' else subprocess.DEVNULL,
        stderr=subprocess.PIPE, timeout=300, check=False,
    )


def cached(config, image):
    result = docker(config, 'inspect', '--format', '{{.Os}}/{{.Architecture}} {{json .RepoDigests}}', image)
    if result.returncode:
        if result.returncode == 1 and result.stderr.strip() in (
            f'Error: No such image: {image}'.encode(),
            f'Error response from daemon: No such image: {image}'.encode(),
        ):
            return False
        raise ValueError
    platform, digests = result.stdout.split(maxsplit=1)
    refs = json.loads(digests)
    if not isinstance(refs, list):
        raise TypeError
    if platform != b'linux/arm64' or image not in refs:
        raise ValueError
    return True


def stage(image):
    with TemporaryDirectory(dir=runtime(), prefix='gateway-') as config:
        if cached(config, image):
            return False
        result = docker(config, 'pull', '--platform', 'linux/arm64', image)
        if result.returncode or not cached(config, image):
            raise ValueError
        return True


def main():
    try:
        data = json.load(sys.stdin, object_pairs_hook=request)
        if not isinstance(data, dict):
            raise TypeError
        changed = stage(**data)
    except (TypeError, ValueError, OSError, subprocess.SubprocessError, RecursionError):
        print('Gateway image staging failed', file=sys.stderr)
        return 1
    print(json.dumps({'changed': changed}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
