"""Stage a verified private gateway digest on the local Docker daemon."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

DOCKER = '/usr/bin/docker'
ACCOUNT = r'[a-z0-9](?:-?[a-z0-9])*'
IMAGE = rf'ghcr\.io/(?=[^/]{{1,39}}/){ACCOUNT}/apartment-gateway@sha256:[0-9a-f]{{64}}'


def request(pairs):
    data = dict(pairs)
    if len(pairs) != 2 or data.keys() != {'image', 'token'}:
        raise ValueError
    if not all(isinstance(value, str) for value in data.values()):
        raise TypeError
    if (not re.fullmatch(IMAGE, data['image'])
            or not re.fullmatch(r'[A-Za-z0-9._~+/-]+=*', data['token'])):
        raise ValueError
    return data


def runtime():
    if os.geteuid() != 0:
        raise PermissionError
    with open('/proc/self/mounts') as mounts:
        if [row.split()[2] for row in mounts if row.split()[1] == '/run'] != ['tmpfs']:
            raise PermissionError
    return '/run'


def docker(config, *args, auth_fd=None):
    return subprocess.run(
        [DOCKER, '--host', 'unix:///var/run/docker.sock', '--config', config, 'image', *args],
        env={'HOME': config, 'PATH': config}, cwd=config,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL if auth_fd is not None else subprocess.PIPE,
        stderr=subprocess.PIPE, pass_fds=() if auth_fd is None else (auth_fd,), timeout=300, check=False,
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


def stage(image, token):
    with TemporaryDirectory(dir=runtime(), prefix='gateway-') as config:
        if cached(config, image):
            return False
        # Only the pull inherits this anonymous 0600 file. Even a hard kill
        # cannot leave a readable credential behind in the runtime directory.
        with TemporaryFile(dir=config) as credentials:
            credentials.write(json.dumps({'auths': {'ghcr.io': {'registrytoken': token}}}).encode())
            credentials.seek(0)
            path = Path(config) / 'config.json'
            path.symlink_to(f'/dev/fd/{credentials.fileno()}')
            result = docker(config, 'pull', '--platform', 'linux/arm64', image, auth_fd=credentials.fileno())
            path.unlink()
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
