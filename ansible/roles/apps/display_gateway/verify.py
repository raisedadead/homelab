"""Verify the approved gateway's GitHub provenance on the controller."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

REPO = 'raisedadead/homelab'
PACKAGE = 'ghcr.io/raisedadead/apartment-gateway'


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


def _verify(image, source):
    gh = shutil.which('gh')
    if not gh:
        sys.exit('GitHub CLI with attestation verification is required')
    # Keep only the controller's GitHub CLI login. The OCI keychain also
    # checks HOME and alternate registry auth files, not just DOCKER_CONFIG.
    config = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'gh'
    with TemporaryDirectory(prefix='gateway-verify-') as home:
        docker = Path(home) / '.docker'
        docker.mkdir()
        env = {'HOME': home, 'DOCKER_CONFIG': str(docker), 'PATH': '/usr/bin:/bin',
               'GH_CONFIG_DIR': os.environ.get('GH_CONFIG_DIR') or str(config),
               'GH_PROMPT_DISABLED': '1', 'GH_NO_UPDATE_NOTIFIER': '1'}
        result = subprocess.check_output(
            [gh, 'attestation', 'verify', 'oci://' + image, '--hostname', 'github.com', '--repo', REPO,
             '--source-digest', source, '--source-ref', 'refs/heads/main',
             '--signer-workflow', REPO + '/.github/workflows/gateway-release.yml', '--signer-digest', source,
             '--deny-self-hosted-runners', '--format', 'json'],
            env=env, cwd=home, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120,
        )
    verified = json.loads(result, object_pairs_hook=_unique)
    subject = {'name': PACKAGE, 'digest': {'sha256': image.split(':')[1]}}
    if not isinstance(verified, list) or not any(
        item['verificationResult']['statement']['subject'] == [subject] for item in verified
    ):
        raise ValueError


def main():
    try:
        build = json.load(sys.stdin, object_pairs_hook=_unique)
        if (not isinstance(build, dict) or build.keys() != {'image', 'source'}
                or not re.fullmatch(re.escape(PACKAGE) + r'@sha256:[a-f0-9]{64}', build['image'])
                or not re.fullmatch(r'[a-f0-9]{40}', build['source'])):
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        sys.exit('Expected the pinned gateway image and source commit')
    try:
        _verify(build['image'], build['source'])
    except (ValueError, TypeError, KeyError, OSError, RecursionError, subprocess.SubprocessError):
        sys.exit('Gateway attestation verification failed; check the approved release and GitHub CLI login')


if __name__ == '__main__':
    main()
