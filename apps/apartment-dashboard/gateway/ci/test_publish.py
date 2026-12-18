"""Offline registry policy checks; no Docker, network or credentials."""

import base64
import json
import subprocess
import tarfile
import tempfile
import unittest
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from gateway.ci.build import config_digest
from gateway.ci.publish import denied, package_id, publish, verify_manifest

ACCOUNT = {'login': 'Example', 'type': 'User', 'id': 2}
PACKAGE = {'id': 3, 'name': 'apartment-gateway', 'package_type': 'container',
           'visibility': 'private', 'owner': ACCOUNT, 'repository': None}


def digest(content):
    return 'sha256:' + sha256(content).hexdigest()


class PublicationPolicy(unittest.TestCase):
    def test_archive_identifies_exact_config_bytes_not_manifest_or_reencoded_json(self):
        config = {'os': 'linux', 'architecture': 'arm64', 'config': {
            'User': '10001:10001', 'Entrypoint': ['python', '-EsB', '-m', 'scripts.display_gateway']}}
        raw = json.dumps(config, indent=2).encode() + b'\n'
        blob = 'blobs/sha256/' + sha256(raw).hexdigest()
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'gateway.tar'
            for count in (1, 2):
                manifest = json.dumps([{'Config': blob}] * count).encode()
                with tarfile.open(path, 'w') as archive:
                    for name, data in (('manifest.json', manifest), (blob, raw)):
                        member = tarfile.TarInfo(name)
                        member.size = len(data)
                        archive.addfile(member, BytesIO(data))
                if count == 1:
                    self.assertEqual(config_digest(path), digest(raw))
                else:
                    with self.assertRaises(ValueError):
                        config_digest(path)

    def test_private_requires_correct_personal_owner_and_explicitly_unlinked_package(self):
        self.assertEqual(package_id(PACKAGE, ACCOUNT), 3)
        for change in ({'visibility': 'public'}, {'visibility': 'internal'}, {'repository': {}},
                       {'owner': ACCOUNT | {'id': 5}}, {'owner': ACCOUNT | {'type': 'Organization'}},
                       {'repository': {'id': 1, 'private': True}}, {'repository': {'private': False}},
                       {'name': 'other'}, {'package_type': 'npm'}, {'id': True}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                package_id(PACKAGE | change, ACCOUNT)
        for field in PACKAGE:
            with self.subTest(missing=field), self.assertRaises(ValueError):
                package_id({k: v for k, v in PACKAGE.items() if k != field}, ACCOUNT)

    def test_anonymous_pull_needs_registry_denial_not_absence_or_rate_limit(self):
        refusal = b'{"errors":[{"code":"DENIED"}]}'
        self.assertTrue(denied(403, refusal))
        self.assertFalse(denied(200, b'{"tags":["bootstrap"]}'))
        self.assertFalse(denied(404, refusal))
        self.assertFalse(denied(429, refusal))
        self.assertFalse(denied(403, b'{"errors":[{"code":"TOOMANYREQUESTS"}]}'))
        self.assertFalse(denied(403, b'{"errors":[{"code":"DENIED"},{"code":"TOOMANYREQUESTS"}]}'))

    def test_manifest_binds_pushed_bytes_and_scanned_image_not_index(self):
        image = digest(b'config')
        manifest = {'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.manifest.v1+json',
                    'config': {'digest': image}, 'layers': [{'digest': digest(b'layer')}]}
        raw = json.dumps(manifest).encode()
        verify_manifest(raw, digest(raw), image)
        with self.assertRaises(ValueError):
            verify_manifest(raw + b' ', digest(raw), image)
        with self.assertRaises(ValueError):
            verify_manifest(raw, digest(raw), digest(b'other config'))
        index = json.dumps({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.index.v1+json',
                            'manifests': [{'digest': digest(raw)}]}).encode()
        with self.assertRaises(ValueError):
            verify_manifest(index, digest(index), image)


class LocalPublication(unittest.TestCase):
    source = '1' * 40
    image = digest(b'local image')
    config = digest(b'scanned Linux ARM64 config')
    name = 'example/apartment-gateway'
    credential = 'invented-publisher-secret'
    auth = base64.b64encode(f'Example:{credential}'.encode()).decode()
    manifest = json.dumps({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.manifest.v1+json',
                           'config': {'digest': config}, 'layers': [{'digest': digest(b'layer')}]}).encode()

    def setUp(self):
        self.docker = ['docker', '--host', 'unix:///fictional/docker.sock']
        self.get = self.enterContext(patch('gateway.ci.publish.get'))
        self.read = self.enterContext(patch('gateway.ci.publish.subprocess.check_output'))
        self.read.side_effect = ['Example', self.credential]
        self.docker_run = self.enterContext(patch('gateway.ci.publish.subprocess.run'))
        self.enterContext(patch('gateway.ci.publish.shutil.which', return_value='/fictional/docker'))
        self.directory = None
        self.tag = None
        self.removed = []
        self.local = ''
        self.after_id = self.image
        self.fail_push = False
        self.docker_run.side_effect = self.docker_command
        self.before = self.responses({'name': self.name, 'tags': ['bootstrap']})
        self.unused = (404, b'{"errors":[{"code":"MANIFEST_UNKNOWN"}]}')
        self.after = self.responses(json.loads(self.manifest))
        self.get.side_effect = self.before + [self.unused] + self.after

    def responses(self, resource):
        return [(200, json.dumps(data).encode()) for data in (
            ACCOUNT, PACKAGE, {'token': 'authenticated'}, resource, {'token': 'anonymous'}
        )] + [(401, b'{"errors":[{"code":"UNAUTHORIZED"}]}')]

    def docker_command(self, argv, *, env, input, **kwargs):
        self.assertNotIn(self.auth, repr((argv, env)))
        self.assertNotIn(self.credential, repr((argv, env)))
        self.assertEqual(argv[1:4], [*self.docker[1:], '--config'])
        directory = Path(argv[4])
        self.directory = directory
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        command, *args = argv[6:]
        output = ''
        if command == 'ls':
            output = self.local
        elif command == 'inspect':
            output = self.image if args[-1] == self.image else self.after_id
        elif command == 'tag':
            self.assertEqual(args[0], self.image)
            self.tag = args[1]
        elif command == 'push':
            self.assertEqual(args, ['--platform=linux/arm64', self.tag])
            self.assertEqual((directory / 'config.json').readlink(), Path('/dev/fd/0'))
            self.assertEqual(json.loads(input), {'auths': {'ghcr.io': {'auth': self.auth}}})
            if self.fail_push:
                raise subprocess.CalledProcessError(1, argv)
            output = f'{self.tag}: digest: {digest(self.manifest)} size: 123'
        elif command == 'rm':
            self.removed.append(args[-1])
        else:
            self.fail(f'Unexpected Docker command: {command}')
        return subprocess.CompletedProcess(argv, 0, stdout=output)

    def release(self):
        return publish('example', self.source, self.image, self.config, self.docker)

    def test_publishes_only_after_bootstrap_checks_and_rechecks_exact_digest_anonymously(self):
        reference = self.release()
        self.assertEqual(reference, f'ghcr.io/{self.name}@{digest(self.manifest)}')
        self.assertEqual(self.removed, [self.tag])
        self.assertFalse(Path(str(self.directory)).exists())
        self.assertEqual([call.args[0] for call in self.read.call_args_list], [
            ['op', 'read', '--no-newline', f'op://1P-CLI-AND-API/Homelab-Gateway-Release/{field}']
            for field in ('publisher', 'publish-credential')])
        for call in self.get.call_args_list:
            if call.args[1].startswith('/token?'):
                self.assertIn(call.args[2:], ((), (f'Basic {self.auth}',)))
        for target in ('tags/list', f'manifests/{digest(self.manifest)}'):
            self.assertEqual([call.args[2] for call in self.get.call_args_list
                              if call.args[1] == f'/v2/{self.name}/{target}'],
                             ['Bearer authenticated', 'Bearer anonymous'])

    def test_rejects_untrusted_inputs_before_vault_access(self):
        cases: list[tuple[str, str, str, str, list[str]]] = [
            ('a--b', self.source, self.image, self.config, self.docker),
            ('a' * 40, self.source, self.image, self.config, self.docker),
            ('x/y', self.source, self.image, self.config, self.docker),
            ('example', 'a' * 39, self.image, self.config, self.docker),
            ('example', self.source, 'latest', self.config, self.docker),
            ('example', self.source, self.image, self.config.upper(), self.docker),
            ('example', self.source, self.image, self.config, ['docker', '--host', 'tcp://remote']),
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                publish(*case)
        self.read.assert_not_called()

    def test_wrong_publisher_never_reads_credential(self):
        self.read.side_effect = ['other']
        with self.assertRaises(ValueError):
            self.release()
        self.get.assert_not_called()

    def test_bad_account_missing_bootstrap_or_anonymous_access_blocks_push(self):
        for index, response in ((0, (200, json.dumps(ACCOUNT | {'login': 'other'}).encode())),
                                (1, (404, b'')), (2, (401, b'')), (3, (403, b'')),
                                (3, self.responses({'name': self.name, 'tags': []})[3]),
                                (5, (200, b'{}')), (5, (404, b'')), (6, (200, self.manifest)),
                                (6, (404, b'{"errors":[{"code":"NAME_UNKNOWN"}]}'))):
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.read.side_effect = ['Example', self.credential]
                responses = self.before + [self.unused]
                responses[index] = response
                self.get.side_effect = responses
                self.release()
        self.docker_run.assert_not_called()

    def test_rejects_replaced_linked_or_public_package_after_push(self):
        for index, response in ((1, (200, json.dumps(PACKAGE | {'id': 4}).encode())),
                                (1, (200, json.dumps(PACKAGE | {'repository': {'id': 1}}).encode())),
                                (5, (200, self.manifest))):
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.read.side_effect = ['Example', self.credential]
                responses = self.after.copy()
                responses[index] = response
                self.get.side_effect = self.before + [self.unused] + responses
                self.release()
            self.assertEqual(self.removed[-1], self.tag)

    def test_existing_local_tag_is_not_replaced_or_removed(self):
        self.local = self.image
        with self.assertRaises(ValueError):
            self.release()
        self.assertIsNone(self.tag)
        self.assertFalse(self.removed)

    def test_push_failure_removes_only_own_tag_and_config(self):
        self.fail_push = True
        with self.assertRaises(subprocess.CalledProcessError):
            self.release()
        self.assertEqual(self.removed, [self.tag])
        self.assertFalse(Path(str(self.directory)).exists())

    def test_replaced_local_tag_is_not_removed(self):
        self.after_id = digest(b'other')
        with self.assertRaises(ValueError):
            self.release()
        self.assertFalse(self.removed)
