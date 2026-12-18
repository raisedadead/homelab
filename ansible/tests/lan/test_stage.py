import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from roles.apps.display_gateway.files import stage

IMAGE = 'ghcr.io/test-owner/apartment-gateway@sha256:' + 'a' * 64
TOKEN = 'fictional.bearer+/=='
REQUEST = {'image': IMAGE, 'token': TOKEN}
PAYLOAD = json.dumps(REQUEST)

# An executable, not a Docker wrapper. Never consult a daemon, PATH or a real home.
CLI = '''
import json, os, stat, sys
from pathlib import Path

root = Path(__file__).parent
mode = (root / 'mode').read_text()
args = sys.argv[1:]
with (root / 'calls').open('a') as log:
    print(args[5], file=log)
config = Path(args[3])
assert config.parent == root / 'run'
assert stat.S_IMODE(config.stat().st_mode) == 0o700
assert args[:5] == ['--host', 'unix:///var/run/docker.sock', '--config', str(config), 'image']
assert os.environ['HOME'] == os.environ['PATH'] == str(config)
assert not any(k.startswith('DOCKER_') or k == 'HTTPS_PROXY' for k in os.environ)
assert token not in str(os.environ) and token not in str(args)
assert not sys.stdin.read()
state = root / 'pulled'
if args[5] == 'inspect':
    assert not list(config.iterdir())
    assert args[6] == '--format' and args[8:] == [image]
    if mode == 'offline':
        sys.exit('daemon unavailable ' + token)
    if mode == 'missing' or not state.exists():
        sys.exit('Error response from daemon: No such image: ' + image)
    if mode == 'invalid':
        print('linux/arm64', token)
    elif mode == 'not-list':
        print('linux/arm64', json.dumps(image))
    else:
        print('linux/amd64' if mode == 'wrong-platform' else 'linux/arm64',
              json.dumps([image[:-1] + 'b' if mode == 'wrong-digest' else image]))
else:
    assert args[5:] == ['pull', '--platform', 'linux/arm64', image]
    with (config / 'config.json').open() as credentials:
        info = os.fstat(credentials.fileno())
        assert info.st_nlink == 0
        assert stat.S_IMODE(info.st_mode) == 0o600
        assert json.load(credentials) == {'auths': {'ghcr.io': {'registrytoken': token}}}
    print(token)
    print('private registry: ' + token, file=sys.stderr)
    if mode == 'denied':
        sys.exit(1)
    state.touch()
'''


class StageGateway(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.run_dir = self.root / 'run'
        self.run_dir.mkdir()
        cli = self.root / 'docker'
        cli.write_text(f'#!{sys.executable}\nimage = {IMAGE!r}\ntoken = {TOKEN!r}\n' + CLI)
        cli.chmod(0o700)
        self.enterContext(patch.object(stage, 'DOCKER', str(cli)))
        self.enterContext(patch.object(stage, 'runtime', return_value=str(self.run_dir)))
        self.enterContext(patch.dict(os.environ, HOME=str(self.root), DOCKER_CONFIG=str(self.root),
                                     DOCKER_CONTEXT='remote', DOCKER_HOST='tcp://example.test',
                                     HTTPS_PROXY='http://example.test'))
        self.original = self.root / 'config.json'
        self.original.write_text('{"credsStore":"untouched"}')

    def invoke(self, mode, payload=PAYLOAD, changed=None):
        (self.root / 'mode').write_text(mode)
        calls = self.root / 'calls'
        calls.write_text('')
        out, err = StringIO(), StringIO()
        with patch.object(sys, 'stdin', StringIO(payload)), redirect_stdout(out), redirect_stderr(err):
            status = stage.main()
        self.assertEqual(list(self.run_dir.iterdir()), [])
        self.assertEqual(self.original.read_text(), '{"credsStore":"untouched"}')
        if changed is None:
            self.assertNotEqual(status, 0)
            self.assertEqual(out.getvalue(), '')
            self.assertEqual(err.getvalue(), 'Gateway image staging failed\n')
        else:
            self.assertEqual(status, 0)
            self.assertEqual(err.getvalue(), '')
            self.assertEqual(json.loads(out.getvalue()), {'changed': changed})
        return calls.read_text().splitlines()

    def test_pull_once_then_use_verified_cache_without_credentials(self):
        self.assertEqual(self.invoke('normal', changed=True), ['inspect', 'pull', 'inspect'])
        self.assertEqual(self.invoke('normal', changed=False), ['inspect'])

    def test_no_pull_on_daemon_failure_or_retry_on_denial(self):
        self.assertEqual(self.invoke('offline'), ['inspect'])
        self.assertEqual(self.invoke('denied'), ['inspect', 'pull'])

    def test_require_platform_and_exact_repo_digest_after_pull_and_on_cache_hit(self):
        for mode in ('wrong-platform', 'wrong-digest', 'invalid', 'not-list', 'missing'):
            with self.subTest(mode=mode):
                (self.root / 'pulled').unlink(missing_ok=True)
                self.assertEqual(self.invoke(mode), ['inspect', 'pull', 'inspect'])
                if mode != 'missing':
                    self.assertEqual(self.invoke(mode), ['inspect'])

    def test_reject_unapproved_inputs_before_docker(self):
        for image in [IMAGE.upper(), IMAGE[:-1], IMAGE + '\n', IMAGE + ':latest',
                      IMAGE.replace('ghcr.io', 'ghcr.io.example.test'),
                      IMAGE.replace('ghcr.io', 'ghcr-io'),
                      IMAGE.replace('test-owner', 'user@owner'), IMAGE.replace('test-owner', '../owner'),
                      IMAGE.replace('apartment-gateway', 'other'), IMAGE.split('@')[0], None]:
            with self.subTest(image=image):
                self.assertEqual(self.invoke('normal', json.dumps(REQUEST | {'image': image})), [])
        for payload in ['{', '[]', '{"token":"other",' + PAYLOAD[1:],
                        json.dumps(REQUEST | {'username': 'unexpected'}),
                        json.dumps(REQUEST | {'token': ''}), json.dumps(REQUEST | {'token': 'a\nb'})]:
            self.assertEqual(self.invoke('normal', payload), [])


class RuntimePolicy(unittest.TestCase):
    def test_require_root_and_tmpfs(self):
        with patch.object(os, 'geteuid', return_value=1000), self.assertRaises(PermissionError):
            stage.runtime()
        for filesystem in ('tmpfs', 'ext4'):
            mounts = StringIO(f'none /run {filesystem} rw 0 0\n')
            with patch.object(os, 'geteuid', return_value=0), patch('builtins.open', return_value=mounts):
                if filesystem == 'tmpfs':
                    self.assertEqual(stage.runtime(), '/run')
                else:
                    with self.assertRaises(PermissionError):
                        stage.runtime()
