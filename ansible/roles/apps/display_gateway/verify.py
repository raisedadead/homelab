"""Check the approved private build on the controller. Only a pull bearer leaves it."""

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlencode, urlsplit

WORKFLOW = '.github/workflows/gateway-release.yml'
MAX_SIZE = 16 * 1024 * 1024
ITEM = 'op://1P-CLI-AND-API/Homelab-Gateway-Release'


def require(condition):
    if not condition:
        raise ValueError('Gateway release not verified')


def validate(build):
    require(set(build) == {'publisher', 'run', 'source', 'image', 'signed'})
    owner, repo = build['publisher'].split('/')
    require(len(owner) <= 39 and re.fullmatch('[a-z0-9](?:-?[a-z0-9])*', owner))
    require(re.fullmatch('[a-z0-9][a-z0-9._-]{0,99}', repo))
    require(type(build['run']) is int and build['run'] > 0 and isinstance(build['signed'], bool))
    require(re.fullmatch('[0-9a-f]{40}', build['source']))
    require(re.fullmatch(rf'ghcr\.io/{owner}/apartment-gateway@sha256:[0-9a-f]{{64}}', build['image']))


def get(host, path, authorization='', *, download=False):
    # The artifact API redirects to a signed, expiring object URL. Never
    # follow a redirect with GitHub credentials, even on the same host.
    headers = {'User-Agent': 'homelab-gateway-release'}
    if authorization:
        headers['Authorization'] = authorization
    if host == 'ghcr.io' and path.startswith('/v2/'):
        headers['Accept'] = ('application/vnd.oci.image.manifest.v1+json, '
                             'application/vnd.docker.distribution.manifest.v2+json, '
                             'application/vnd.oci.image.index.v1+json, '
                             'application/vnd.docker.distribution.manifest.list.v2+json')
    conn = HTTPSConnection(host, timeout=30)
    try:
        conn.request('GET', path, headers=headers)
        response = conn.getresponse()
        if download and response.status == 302:
            url = urlsplit(response.getheader('Location', ''))
            require(url.scheme == 'https' and url.netloc == url.hostname and url.hostname
                    and url.hostname.endswith(('.blob.core.windows.net', '.githubusercontent.com',
                                               '.actions.githubusercontent.com')))
            return get(url.hostname, url.path + '?' + url.query)
        require(response.status == 200)
        body = response.read(MAX_SIZE + 1)
        require(len(body) <= MAX_SIZE)
        return body
    finally:
        conn.close()


def secret(field):
    value = subprocess.check_output(['op', 'read', '--account', os.environ['OP_ACCOUNT'], f'{ITEM}/{field}'],
                                    stderr=subprocess.DEVNULL, timeout=60).decode().strip()
    require(value and not any(c.isspace() for c in value))
    return value


def provenance(build, api):
    repo = build['publisher']
    sha = build['source']
    branch = json.loads(api('branches/main'))
    require(branch['protected'] is True and branch['commit']['sha'] == sha)
    job = f"actions/runs/{build['run']}"
    run = json.loads(api(job))
    for key in ('repository', 'head_repository'):
        require(run[key]['full_name'].lower() == repo and run[key]['private'] is True)
    require(run['id'] == build['run'] and run['run_attempt'] == 1 and run['event'] == 'workflow_dispatch'
            and run['path'] == WORKFLOW and run['head_branch'] == 'main' and run['head_sha'] == sha
            and run['status'] == 'completed' and run['conclusion'] == 'success')
    listing = json.loads(api(f'{job}/artifacts?name=gateway-evidence'))
    require(listing['total_count'] == 1)
    artifact, = listing['artifacts']
    require(artifact['name'] == 'gateway-evidence' and artifact['expired'] is False
            and artifact['workflow_run']['id'] == run['id'] and artifact['workflow_run']['head_sha'] == sha
            and type(artifact['id']) is int and 0 < artifact['size_in_bytes'] <= MAX_SIZE)
    archive = api(f"actions/artifacts/{artifact['id']}/zip", download=True)
    require(artifact['digest'] == 'sha256:' + hashlib.sha256(archive).hexdigest())
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        require(sorted(bundle.namelist()) == ['release.json', 'sbom.spdx.json'])
        require(sum(entry.file_size for entry in bundle.infolist()) <= MAX_SIZE)
        raw = bundle.read('release.json')
        sbom = bundle.read('sbom.spdx.json')
    manifest = json.loads(raw)
    require(manifest == {'source': sha, 'version': manifest['version'], 'image': build['image'],
                         'sbom_sha256': hashlib.sha256(sbom).hexdigest()})
    require(re.fullmatch(r'[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}', manifest['version']))
    inventory = json.loads(sbom)
    require(inventory['spdxVersion'].startswith('SPDX-') and inventory['packages'])
    return raw


def verify(build):
    validate(build)
    repo = build['publisher']
    token = secret('evidence')

    def api(path, **options):
        return get('api.github.com', f'/repos/{repo}/{path}', f'Bearer {token}', **options)

    raw = provenance(build, api)
    if build['signed']:
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'release.json'
            path.write_bytes(raw)
            subprocess.run(['gh', 'attestation', 'verify', path, '--repo', repo, '--hostname', 'github.com',
                            '--source-digest', build['source'], '--source-ref', 'refs/heads/main',
                            '--signer-workflow', f'{repo}/{WORKFLOW}', '--deny-self-hosted-runners',
                            '--no-public-good'], check=True, timeout=60, capture_output=True,
                           env={'PATH': os.environ['PATH'], 'GH_TOKEN': token, 'HOME': work,
                                'GH_PROMPT_DISABLED': '1', 'GH_NO_UPDATE_NOTIFIER': '1'})


def pull_token(image):
    repo, digest = image.removeprefix('ghcr.io/').split('@')
    scope = urlencode({'service': 'ghcr.io', 'scope': f'repository:{repo}:pull'})
    credentials = f"{secret('username')}:{secret('credential')}".encode()
    auth = 'Basic ' + base64.b64encode(credentials).decode()
    token = json.loads(get('ghcr.io', '/token?' + scope, auth))['token']
    require(re.fullmatch(r'[A-Za-z0-9._~+/-]+=*', token))
    # A registry may issue a bearer with fewer permissions than requested.
    # Verify both actual read access and the image digest before sending it.
    path = f'/v2/{repo}/manifests/{digest}'
    manifest = get('ghcr.io', path, 'Bearer ' + token)
    require('sha256:' + hashlib.sha256(manifest).hexdigest() == digest)
    return token


def main():
    try:
        require(not sys.stdout.isatty())
        build = json.load(sys.stdin)
        verify(build)
        token = pull_token(build['image'])
    except (ValueError, TypeError, KeyError, AttributeError, OSError, HTTPException,
            subprocess.SubprocessError, zipfile.BadZipFile, RuntimeError):
        sys.exit('Release evidence or registry authorization failed')
    print(json.dumps({'image': build['image'], 'token': token}))


if __name__ == '__main__':
    main()
