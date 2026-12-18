"""Check the approved private build on the controller. Only a pull bearer leaves it."""

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from http.client import HTTPException
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

ITEM = 'op://1P-CLI-AND-API/Homelab-Gateway-Release'


def _load(name):
    # Under python -IB load only the controller checkout, never the evidence directory or cwd.
    path = Path(__file__).resolve().parents[4] / 'apps/apartment-dashboard/gateway/ci' / f'{name}.py'
    spec = spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


evidence = _load('evidence')
publish = _load('publish')


def require(condition):
    if not condition:
        raise ValueError('Gateway release not verified')


def _unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs))
    return data


def secret(field):
    value = subprocess.check_output(
        ['op', 'read', '--no-newline', '--account', os.environ['OP_ACCOUNT'], f'{ITEM}/{field}'],
        stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
    ).decode()
    require(value and not any(c.isspace() for c in value))
    return value


def pull_token(image):
    repo, digest = image.removeprefix('ghcr.io/').split('@')
    owner, _ = repo.split('/')
    username = secret('username')
    credential = secret('credential')
    publish.check_package(owner, credential)
    auth = 'Basic ' + base64.b64encode(f'{username}:{credential}'.encode()).decode()
    manifest, token = publish.check_access(repo, auth, digest)
    require('sha256:' + hashlib.sha256(manifest).hexdigest() == digest)
    require(re.fullmatch(r'[A-Za-z0-9._~+/-]+=*', token))
    return token


def main():
    try:
        require(not sys.stdout.isatty())
        request = json.load(sys.stdin, object_pairs_hook=_unique)
        require(isinstance(request, dict) and request.keys() == {'build', 'evidence_dir'})
        build = request['build']
        directory = Path(request['evidence_dir'])
        require(isinstance(build, dict) and directory.is_absolute())
        evidence.verify_evidence(build, directory)
        token = pull_token(build['image'])
    except (ValueError, TypeError, KeyError, AttributeError, OSError, HTTPException,
            subprocess.SubprocessError, RuntimeError):
        sys.exit('Release evidence or registry authorization failed')
    print(json.dumps({'image': build['image'], 'token': token}))


if __name__ == '__main__':
    main()
