"""Publish one locally scanned ARM64 gateway to an existing standalone private package."""

import base64
import json
import re
import secrets
import shutil
import subprocess
import tempfile
from hashlib import sha256
from http.client import HTTPSConnection
from pathlib import Path
from urllib.parse import urlencode

PACKAGE = 'apartment-gateway'
MANIFESTS = ('application/vnd.oci.image.manifest.v1+json', 'application/vnd.docker.distribution.manifest.v2+json')
DIGEST = r'sha256:[0-9a-f]{64}'
ACCOUNT = r'(?=.{1,39}$)[a-z0-9](?:-?[a-z0-9])*'
TOKEN = r'[A-Za-z0-9._~+/-]+=*'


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


def package_id(package, account):
    owner = package.get('owner')
    require(isinstance(owner, dict) and owner.get('type') == account.get('type') == 'User'
            and owner.get('login') == account.get('login')
            and type(owner.get('id')) is int and type(account.get('id')) is int
            and owner['id'] == account['id'] > 0
            and package.get('visibility') == 'private' and package.get('package_type') == 'container'
            and package.get('name') == PACKAGE and type(package.get('id')) is int and package['id'] > 0
            and 'repository' in package and package['repository'] is None,
            'Require the existing private personal package with no linked repository')
    return package['id']


def check_package(owner: str, token: str, *, publisher: bool = False) -> tuple[int, int]:
    require(re.fullmatch(ACCOUNT, owner) and re.fullmatch(TOKEN, token), 'Invalid registry account or credential')

    def api(path):
        return json.loads(success(*get('api.github.com', path, f'Bearer {token}', 'application/vnd.github+json')))

    account = api('/user' if publisher else f'/users/{owner}')
    require(account.get('type') == 'User' and account.get('login', '').lower() == owner,
            'Expected the selected personal account')
    package = api(f'/users/{owner}/packages/container/{PACKAGE}')
    identity = package_id(package, account)
    return account['id'], identity


def denied(status, data):
    # A proxy error, 404 or arbitrary 403 is not registry proof.
    if status not in (401, 403):
        return False
    errors = json.loads(data).get('errors')
    return isinstance(errors, list) and bool(errors) and all(
        error.get('code') in ('DENIED', 'UNAUTHORIZED') for error in errors
    )


def check_access(name: str, basic: str, digest: str | None = None) -> tuple[bytes, str]:
    # Public GHCR packages also challenge bare requests. Exercise the anonymous
    # pull-token exchange for the very same resource that authenticated access read.
    scope = '/token?' + urlencode({'service': 'ghcr.io', 'scope': f'repository:{name}:pull'})
    target = f'/v2/{name}/' + (f'manifests/{digest}' if digest else 'tags/list')
    accept = ', '.join(MANIFESTS) if digest else 'application/json'

    def read_resource(status, body):
        token = json.loads(success(status, body))['token']
        require(isinstance(token, str) and re.fullmatch(TOKEN, token), 'Missing or invalid registry token')
        return get('ghcr.io', target, f'Bearer {token}', accept), token

    response, token = read_resource(*get('ghcr.io', scope, basic))
    content = success(*response)
    if not digest:
        listing = json.loads(content)
        tags = listing.get('tags')
        require(listing.get('name') == name and isinstance(tags, list) and tags
                and all(isinstance(tag, str) and tag for tag in tags), 'Require a tagged private bootstrap image')
    anonymous = get('ghcr.io', scope)
    if anonymous[0] == 200:
        anonymous, _ = read_resource(*anonymous)
    require(denied(*anonymous), 'Anonymous GHCR pull denial not established')
    return content, token


def verify_manifest(content, digest, config):
    require('sha256:' + sha256(content).hexdigest() == digest, 'Pushed manifest digest mismatch')
    manifest = json.loads(content)
    require(manifest['schemaVersion'] == 2 and manifest['mediaType'] in MANIFESTS and 'manifests' not in manifest
            and manifest['config']['digest'] == config and isinstance(manifest['layers'], list) and manifest['layers'],
            'Expected a single manifest for the scanned image config')


def push(docker: list[str], image: str, tag: str, auth: str) -> str:
    executable = shutil.which(docker[0])
    if not executable:
        raise ValueError('Docker CLI unavailable')
    with tempfile.TemporaryDirectory() as work:
        def run(*args, data=None):
            # No default Docker context, environmental credentials or external helpers.
            result = subprocess.run([executable, *docker[1:], '--config', work, 'image', *args],
                                    env={'HOME': work, 'PATH': work}, input=data, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True, check=True)
            return result.stdout.strip()

        require(not run('ls', '--quiet', tag), 'Refusing to replace a local tag')
        inspect = ('inspect', '--format', '{{.Id}}')
        local_id = run(*inspect, image)
        require(re.fullmatch(DIGEST, local_id), 'Expected an immutable Docker image')
        run('tag', image, tag)
        try:
            # Docker reads config.json from the push process's stdin pipe. No
            # credential bytes in a file, argv, environment or login/keychain.
            path = Path(work) / 'config.json'
            path.symlink_to('/dev/fd/0')
            try:
                output = run('push', '--platform=linux/arm64', tag,
                             data=json.dumps({'auths': {'ghcr.io': {'auth': auth}}}))
            finally:
                path.unlink()
        finally:
            require(run(*inspect, tag) == local_id, 'Local tag changed during publication; not removing it')
            run('rm', '--no-prune', tag)
    digest, = re.findall(rf'\bdigest: ({DIGEST})(?=\s|$)', output)
    return digest


def publish(owner: str, source: str, image: str, config: str, docker: list[str]) -> str:
    require(re.fullmatch(ACCOUNT, owner) and re.fullmatch('[0-9a-f]{40}', source)
            and re.fullmatch(DIGEST, image) and re.fullmatch(DIGEST, config),
            'Expected a personal account, full commit and immutable candidate IDs')
    require(docker[:2] == ['docker', '--host'] and len(docker) == 3 and docker[2].startswith('unix:///'),
            'Expected a local Docker Unix socket')

    def read(field):
        return subprocess.check_output(
            ['op', 'read', '--no-newline', f'op://1P-CLI-AND-API/Homelab-Gateway-Release/{field}'],
            text=True, stderr=subprocess.DEVNULL)

    publisher = read('publisher')
    require(publisher.lower() == owner, 'Publisher must match the selected package owner')
    token = read('publish-credential')
    package = check_package(owner, token, publisher=True)
    auth = base64.b64encode(f'{publisher}:{token}'.encode()).decode()
    name = f'{owner}/{PACKAGE}'
    _, pull = check_access(name, f'Basic {auth}')
    # A tag list can be paginated. Check the exact random tag independently.
    tag = f'sha-{source}-{secrets.token_hex(16)}'
    status, body = get('ghcr.io', f'/v2/{name}/manifests/{tag}', f'Bearer {pull}', ', '.join(MANIFESTS))
    require(status == 404 and [e['code'] for e in json.loads(body)['errors']] == ['MANIFEST_UNKNOWN'],
            'Could not establish that the release tag is unused')
    digest = push(docker, image, f'ghcr.io/{name}:{tag}', auth)
    require(check_package(owner, token, publisher=True) == package, 'Package changed during publication')
    content, _ = check_access(name, f'Basic {auth}', digest)
    verify_manifest(content, digest, config)
    return f'ghcr.io/{name}@{digest}'
