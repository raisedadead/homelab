"""Publish a scanned gateway on the protected Actions runner, never from a workstation."""

import base64
import json
import os
import re
import subprocess
import tempfile
from hashlib import sha256
from http.client import HTTPSConnection
from pathlib import Path
from urllib.parse import urlencode

PACKAGE = 'apartment-gateway'
MANIFESTS = ('application/vnd.oci.image.manifest.v1+json', 'application/vnd.docker.distribution.manifest.v2+json')
DIGEST = r'sha256:[0-9a-f]{64}'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def get(host, path, authorization=None, accept='application/json'):
    # No redirects, cookie jar, ambient registry auth or .netrc. Never log response bodies.
    headers = {'User-Agent': 'gateway-release', 'Accept': accept}
    if authorization:
        headers['Authorization'] = authorization
    connection = HTTPSConnection(host, timeout=30)
    try:
        connection.request('GET', path, headers=headers)
        with connection.getresponse() as response:
            return response.status, response.read()
    finally:
        connection.close()


def success(status, data):
    require(status == 200, f'Publisher access check failed (HTTP {status})')
    return data


def package_id(package, repo):
    linked = package.get('repository') or {}
    require(package['visibility'] == 'private' and package['package_type'] == 'container'
            and package['name'] == PACKAGE and package['owner']['id'] == repo['owner']['id']
            and linked.get('id') == repo['id'] and linked.get('private') is True,
            'Require the existing private package linked to this private mirror')
    return package['id']


def check_mirror(repository, source, token):
    def api(path):
        return json.loads(success(*get('api.github.com', path, f'Bearer {token}', 'application/vnd.github+json')))

    repo = api(f'/repos/{repository}')
    branch = api(f'/repos/{repository}/branches/main')
    require(repo['full_name'] == repository and repo['visibility'] == 'private' and repo['fork'] is False
            and repo['default_branch'] == 'main' and branch['protected'] is True and branch['commit']['sha'] == source,
            'Expected the approved head of the protected private mirror')
    scope = {'User': 'users', 'Organization': 'orgs'}[repo['owner']['type']]
    package = api(f"/{scope}/{repo['owner']['login']}/packages/container/{PACKAGE}")
    return package_id(package, repo)


def denied(status, data):
    # A proxy error, 404 or arbitrary 403 is not registry proof.
    return status in (401, 403) and any(
        error['code'] in ('DENIED', 'UNAUTHORIZED') for error in json.loads(data)['errors']
    )


def check_access(name, basic, digest=None):
    # Public GHCR packages also challenge bare requests. Exercise the anonymous
    # pull-token exchange for the very same resource that authenticated access read.
    scope = '/token?' + urlencode({'service': 'ghcr.io', 'scope': f'repository:{name}:pull'})
    target = f'/v2/{name}/' + (f'manifests/{digest}' if digest else 'tags/list')
    accept = ', '.join(MANIFESTS) if digest else 'application/json'

    def read_resource(status, body):
        token = json.loads(success(status, body))['token']
        require(isinstance(token, str) and token, 'Missing registry token')
        return get('ghcr.io', target, f'Bearer {token}', accept)

    content = success(*read_resource(*get('ghcr.io', scope, basic)))
    if not digest:
        listing = json.loads(content)
        require(listing['name'] == name and listing['tags'], 'Require a tagged private bootstrap image')
    anonymous = get('ghcr.io', scope)
    if anonymous[0] == 200:
        anonymous = read_resource(*anonymous)
    require(denied(*anonymous), 'Anonymous GHCR pull denial not established')
    return content


def verify_manifest(content, digest, config):
    require('sha256:' + sha256(content).hexdigest() == digest, 'Pushed manifest digest mismatch')
    manifest = json.loads(content)
    require(manifest['schemaVersion'] == 2 and manifest['mediaType'] in MANIFESTS
            and manifest['config']['digest'] == config and manifest['layers'],
            'Expected a single manifest for the scanned image config')


def push(image, tag, auth):
    # Use an isolated config instead of a login that could persist via a credential helper.
    with tempfile.TemporaryDirectory() as work:
        (Path(work) / 'config.json').write_text(json.dumps({'auths': {'ghcr.io': {'auth': auth}}}))
        docker = ['docker', '--config', work]
        subprocess.run([*docker, 'tag', image, tag], check=True)
        output = subprocess.check_output([*docker, 'push', '--platform=linux/arm64', tag], text=True,
                                         stderr=subprocess.STDOUT)
    digest, = re.findall(rf'\bdigest: ({DIGEST})\b', output)
    return digest


def main():
    token = os.environ.pop('GITHUB_TOKEN')
    repo = os.environ['GITHUB_REPOSITORY']
    source = os.environ['GITHUB_SHA']
    run = os.environ['GITHUB_RUN_ID']
    require(os.environ.get('GITHUB_ACTIONS') == 'true' and os.environ['GITHUB_EVENT_NAME'] == 'workflow_dispatch'
            and os.environ['GITHUB_REF'] == 'refs/heads/main' and os.environ['GITHUB_REF_PROTECTED'] == 'true'
            and os.environ['GITHUB_RUN_ATTEMPT'] == '1' and repo == os.environ['GATEWAY_PUBLISHER']
            and re.fullmatch('[a-f0-9]{40}', source) and source == os.environ['GATEWAY_APPROVED_SHA'],
            'Expected an approved private Actions dispatch')
    work = Path(os.environ['RUNNER_TEMP'])
    candidate = json.loads((work / 'candidate.json').read_bytes())
    image, config, version = candidate['image'], candidate['config'], candidate['version']
    require(re.fullmatch(DIGEST, image) and re.fullmatch(DIGEST, config)
            and re.fullmatch(r'[0-9]{1,6}(\.[0-9]{1,6}){2}', version),
            'Invalid candidate ID or version')
    evidence = work / 'gateway-evidence'
    sbom = (evidence / 'sbom.spdx.json').read_bytes()
    document = json.loads(sbom)
    require(document['spdxVersion'].startswith('SPDX-2.') and any(
        p['name'] == 'websockets' and p.get('versionInfo') == '15.0.1' for p in document['packages']
    ), 'Missing gateway runtime in the SPDX inventory')

    name = f"{repo.split('/')[0].lower()}/{PACKAGE}"
    auth = base64.b64encode(f"{os.environ['GITHUB_ACTOR']}:{token}".encode()).decode()
    package = check_mirror(repo, source, token)
    check_access(name, f'Basic {auth}')
    digest = push(image, f'ghcr.io/{name}:sha-{source}-{run}', auth)
    require(check_mirror(repo, source, token) == package, 'Package changed during publication')
    verify_manifest(check_access(name, f'Basic {auth}', digest), digest, config)

    release = {'image': f'ghcr.io/{name}@{digest}', 'source': source, 'version': version,
               'sbom_sha256': sha256(sbom).hexdigest()}
    with (evidence / 'release.json').open('x') as stream:
        json.dump(release, stream, sort_keys=True)
    print(f'Published Linux ARM64 manifest: {digest}')


if __name__ == '__main__':
    main()
