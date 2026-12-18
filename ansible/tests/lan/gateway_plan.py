"""Rehearse the unmodified gateway playbook with an invented host and no SSH or registry access."""

import json
import re
import shlex
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from viewer import APP, local_fixture

ANSIBLE = Path(__file__).resolve().parents[2]
TARGET = 'gateway-fixture'
HOST = 'first.example.test'
BUILD = {'source': 'a' * 40, 'image': 'ghcr.io/raisedadead/apartment-gateway@sha256:' + 'b' * 64}


# Run the activation tests' engine inside the guest. Persist its one container
# between CLI calls; the guest never sees a daemon socket or a registry client.
_ENGINE = '''
import json, os, sys
from pathlib import Path
sys.path.insert(0, '/root/lab')
from test_activate import LocalEngine, PowerCut, activate

engine = LocalEngine()
engine.project = 'apartment-gateway'
current = json.loads(Path('/root/current.json').read_text())

def cache(image):
    engine.images[image] = {'Id': image.split('@')[1], 'RepoDigests': [image], 'Os': 'linux', 'Architecture': 'arm64'}

cache(current['image'])
item = Path('/root/container.json')
if item.exists():
    engine.item = json.loads(item.read_text())
'''

_INTERRUPT = _ENGINE + '''
trial = json.load(sys.stdin)
cache(trial['image'])
root = activate.ROOT
compose = Path('/root/compose.yaml')
engine.packages.add(current['revision'])

def deploy(release, expected):
    return activate.transact(dict(release, action='deploy', expected_current=expected), compose, root=root, docker=engine)

if not item.exists():
    deploy(current, 'none')
engine.failure = 'power-cut'
try:
    deploy(trial, activate.fingerprint(current))
except PowerCut:
    item.write_text(json.dumps(engine.existing_item))
else:
    raise AssertionError('Expected an interrupted activation')
'''

_DOCKER = '#!/usr/bin/python3 -IB\n' + _ENGINE + '''
assert sys.argv[1:3] == ['--host', 'unix:///var/run/docker.sock']
args = sys.argv[3:]
if args[0] == 'exec':
    assert Path('/root/recreate').exists() and args[2:] == ['/gateway', 'ready', current['origin']]
else:
    assert args[0] in ('container', 'image', 'compose')
if args[0] == 'compose':
    assert os.environ['DISPLAY_IMAGE_SHA256'] == current['image'].split(':')[1]
    assert os.environ['DISPLAY_HA_ORIGIN'] == current.get('ha_origin', '')
    assert args[args.index('-f') + 1] == str(activate.ROOT / 'releases' / activate.fingerprint(current) / 'compose.yaml')
prior = engine.item
sys.stdout.buffer.write(engine.run(*args, extra=os.environ))
if args[0] == 'compose' and 'up' in args and prior:
    # The guest starts a fresh engine per command, including on recreation.
    engine.existing_item['Id'] = f"{int(prior['Id'], 16) + 1:064x}"
item.write_text(json.dumps(engine.item))
'''


def _prepare_recovery(guest, current):
    # Only public fixture sources go into the disposable filesystem. Provision
    # the ownership checks, a disconnected relay socket and an invented clock.
    setup = '''
import json, os, socket, sys
from pathlib import Path
current, files = json.load(sys.stdin)
os.umask(0o022)
for name, text in files.items():
    path = Path('/root') / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
Path('/root/current.json').write_text(json.dumps(current))
root = Path('/var/lib/display')
for path in (root / 'packages' / current['revision'], root / 'state', Path('/run/lan')):
    path.mkdir(mode=0o700, parents=True)
    os.chown(path, 10001, 10001)
token = root / 'token'
token.write_bytes(b'fictional')
token.chmod(0o400)
os.chown(token, 10001, 10001)
relay = Path('/run/display-ha/ha.sock')
relay.parent.mkdir(mode=0o755)
with socket.socket(socket.AF_UNIX) as sock:
    sock.bind(str(relay))
relay.chmod(0o600)
os.chown(relay, 10001, 10001)
clock = Path('/run/systemd/timesync')
clock.mkdir(parents=True)
marker = clock / 'synchronized'
marker.touch()
os.chown(marker, current['timesync_uid'], 0)
'''
    activation = 'roles/apps/display_gateway/files/activate.py'
    files = {'lab/' + activation: (ANSIBLE / activation).read_text(),
             'lab/test_activate.py': Path(__file__).with_name('test_activate.py').read_text(),
             'compose.yaml': (APP / 'gateway/compose.yaml').read_text()}
    subprocess.run([*guest, '/usr/bin/python3', '-IB', '-c', setup],
                   input=json.dumps([current, files]), text=True, check=True)


def _assert_recovered(guest, candidate):
    verify = '''
import json, sys
from pathlib import Path
current = sys.argv[1]
store = Path('/var/lib/display/releases')
assert json.loads((store / 'state.json').read_text()) == {'current': current, 'previous': 'none'}
item = json.loads(Path('/root/container.json').read_text())
assert item['Config']['Labels']['com.docker.compose.project.config_files'] == str(store / current / 'compose.yaml')
assert item['Image'] == json.loads(Path('/root/current.json').read_text())['image'].split('@')[1]
assert item['HostConfig']['RestartPolicy']['Name'] == 'unless-stopped'
'''
    subprocess.run([*guest, '/usr/bin/python3', '-IB', '-c', verify, candidate], check=True)


def rehearse(work, guest):
    # Keep Ansible's SSH plugin, including its piped copy, but deliver only the
    # final command and stdin to this one disposable container. No SSH client.
    transport = work / 'ssh'
    transport.write_text(f'''#!/bin/sh
while [ "$#" -gt 2 ]; do shift; done
[ "$#" = 2 ] && [ "$1" = "$LAB_HOST" ] || exit 1
exec {shlex.join(guest)} /bin/sh -c "$2"
''')
    transport.chmod(0o700)
    # Make even an attempted credential read observable, with no real account,
    # agent, vault settings, user config, site inventory or executable in scope.
    blocked = work / 'blocked'
    for name in ('op', 'gh', 'ssh-keygen', 'scp', 'sftp'):
        guard = work / name
        guard.write_text(f'#!/bin/sh\necho "$0" >> {shlex.quote(str(blocked))}\nexit 1\n')
        guard.chmod(0o700)
    config = work / 'ansible.cfg'
    config.write_text('[defaults]\nstdout_callback = ansible.posix.json\n[inventory]\nenable_plugins = yaml\n')
    inventory = work / 'inventory.yml'
    compose = sha256((APP / 'gateway/compose.yaml').read_bytes()).hexdigest()
    runtime = {'timesync_uid': 101, 'origin': 'https://display.example.test', 'revision': 'c' * 64}
    variables = {'gateway_' + key: value for key, value in runtime.items()}

    role = work / 'roles/apps/display_gateway'
    shutil.copytree(ANSIBLE / 'roles/apps/display_gateway', role)

    def play(host=HOST, build=BUILD, approve=None, *, pending=None, withdraw=False, reject=False,
             deny_attestation=False, ha_origin=None, recreate=False):
        connection = {'ansible_connection': 'ssh', 'ansible_host': host, 'ansible_user': 'root',
                      'ansible_python_interpreter': '/usr/bin/python3', 'ansible_ssh_executable': str(transport),
                      'ansible_ssh_transfer_method': 'piped'}
        inventory.write_text(json.dumps({'all': {'hosts': {TARGET: connection}}}))
        operation = 'recreate' if recreate else 'withdraw' if withdraw else 'recover' if pending else 'deploy'
        selection = variables | {'gateway_build': build, 'gateway_operation': operation}
        if ha_origin is not None:
            selection['gateway_ha_origin'] = ha_origin
        if operation != 'deploy':
            selection['gateway_compose_sha256'] = compose
        if approve is not None:
            selection['gateway_approve'] = approve
        result = subprocess.run(
            [ANSIBLE / '.venv/bin/ansible-playbook', '-i', inventory, '--limit', TARGET,
             ANSIBLE / 'playbooks/display-gateway.yml', '-e', json.dumps(selection)],
            cwd=work, env={'HOME': str(work), 'PATH': f'{work}:/usr/bin:/bin', 'LANG': 'en_US.UTF-8',
                           'ANSIBLE_CONFIG': str(config), 'ANSIBLE_ROLES_PATH': str(work / 'roles'),
                           'PYTHONDONTWRITEBYTECODE': '1', 'LAB_HOST': host,
                           'DISPLAY_HA_ORIGIN': 'https://ambient.example.test'},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, timeout=60, check=False,
        )
        if deny_attestation:
            assert blocked.read_text().splitlines() == [str(work / 'gh')]
            blocked.unlink()
        elif blocked.exists():
            raise AssertionError(f'Attempted forbidden command: {blocked.read_text()}')
        report = json.loads(result.stdout)
        run, = report['plays']
        events = [task['hosts'][TARGET] for task in run['tasks'] if TARGET in task['hosts']]
        failures = [event for event in events if event.get('failed')]
        stats = report['stats'][TARGET]
        failed = reject or deny_attestation
        applied = approve is not None and not failed
        if result.returncode != (2 if failed else 0) or bool(stats['changed']) != applied or stats['unreachable']:
            raise AssertionError((result.returncode, stats, failures))
        if deny_attestation:
            failure, = failures
            assert 'Gateway attestation verification failed' in failure['stderr']
        elif reject:
            failure, = failures
            assert failure.get('assertion') == 'gateway_approve == gateway_digest', failure
            assert failure['evaluated_to'] is False
        else:
            assert not failures
        review, *reports = [event['msg'] for event in events if event['action'] == 'ansible.builtin.debug'
                            and not event.get('skipped')]
        assert review['operation'] == operation
        assert review['image_digest'] == build['image'].split('@')[1]
        assert review['source'] == build['source']
        assert review['ha_embedding'] is bool(ha_origin)
        assert not ha_origin or ha_origin not in result.stdout
        assert review['compose_sha256'] == compose
        state = review['state']
        assert state['previous'] == 'none' and state['changed'] is False
        if withdraw or recreate:
            assert state['current'] == state['candidate'] == candidate and 'pending' not in state
            assert re.fullmatch('[a-f0-9]{64}', state['container'])
            assert review['provenance'] == 'offline'
            if recreate:
                assert re.fullmatch('[a-f0-9]{64}', state['mount'])
            else:
                assert 'not revoked' in review['effect']
        elif pending:
            assert state['current'] == state['candidate'] == candidate and state['pending'] == pending
        else:
            assert state['current'] == 'none'
        assert re.fullmatch('[a-f0-9]{64}', state['candidate']) and re.fullmatch('[a-f0-9]{64}', review['approval'])
        if applied:
            assert review['approval'] == approve
            assert reports == [{'current': 'none' if withdraw else candidate, 'previous': 'none', 'changed': True}]
        else:
            assert not reports
        return review['approval'], state['candidate']

    approval, candidate = play()
    assert play(ha_origin='') == (approval, candidate)
    embedded, framed = play(ha_origin='https://ha.example.test', approve=approval, reject=True)
    assert embedded != approval and framed != candidate
    assert play(approve=approval, deny_attestation=True) == (approval, candidate)
    other, same = play(host='second.example.test')
    assert other != approval and same == candidate
    rebound, same = play(build=BUILD | {'source': '0' * 40}, approve=approval, reject=True)
    assert rebound != approval and same == candidate
    verifier = role / 'verify.py'
    original = verifier.read_bytes()
    verifier.write_bytes(original + b'\n')
    revised, same = play(approve=approval, reject=True)
    assert revised != approval and same == candidate
    verifier.write_bytes(original)
    changed = BUILD | {'image': BUILD['image'][:-1] + 'd'}
    replacement, next_candidate = play(build=changed)
    assert replacement != approval and next_candidate != candidate
    stale = play(build=changed, approve=approval, reject=True)
    assert stale == (replacement, next_candidate)
    subprocess.run([*guest, '/bin/sh', '-ec',
                    'test ! -e /var/lib/display/releases; set -- /tmp/display-compose-*; test ! -e "$1"'], check=True)

    current = runtime | {'image': BUILD['image'], 'compose_sha256': compose}
    _prepare_recovery(guest, current)

    def interrupt(image):
        trial = current | {'image': image}
        subprocess.run([*guest, '/usr/bin/python3', '-IB', '-c', _INTERRUPT],
                       input=json.dumps(trial), text=True, check=True)
        state = json.loads(subprocess.check_output([*guest, 'cat', '/var/lib/display/releases/state.json']))
        assert state['current'] == candidate and state['previous'] == 'none'
        return state['pending']['candidate']

    # Change only the interrupted trial. A and the operator's selected build
    # stay fixed, so reusing the old approval must fail specifically on pending.
    abandoned = interrupt(BUILD['image'][:-1] + 'e')
    obsolete, _ = play(pending=abandoned)
    pending = interrupt(changed['image'])
    assert pending == next_candidate != abandoned
    recovery, _ = play(pending=pending)
    assert recovery != obsolete
    rejected = play(pending=pending, approve=obsolete, reject=True)
    assert rejected == (recovery, candidate)
    # No Docker CLI exists in the fixture until the approved offline switch.
    subprocess.run([*guest, '/bin/sh', '-ec', 'cat > /usr/bin/docker; chmod 500 /usr/bin/docker'],
                   input=_DOCKER, text=True, check=True)
    play(pending=pending, approve=recovery)
    _assert_recovered(guest, candidate)
    recreate, _ = play(recreate=True)
    subprocess.run([*guest, '/bin/sh', '-ec',
                    ('cd /var/lib/display; printf fictional > replacement; chmod 400 replacement; '
                     'chown 10001:10001 replacement; mv replacement token; touch /root/recreate')],
                   check=True)
    remount, _ = play(recreate=True, approve=recreate, reject=True)
    assert remount != recreate
    play(recreate=True, approve=remount)
    _assert_recovered(guest, candidate)
    subprocess.run([*guest, 'rm', '/run/display-ha/ha.sock', '/root/compose.yaml'], check=True)
    withdrawal, _ = play(withdraw=True)
    assert withdrawal != recovery
    # A recreation from the same release invalidates the approved container ID.
    replace = '''
import json
from pathlib import Path
path = Path('/root/container.json')
item = json.loads(path.read_text())
item['Id'] = 'd' * 64
path.write_text(json.dumps(item))
'''
    subprocess.run([*guest, '/usr/bin/python3', '-IB', '-c', replace], check=True)
    renewed, _ = play(withdraw=True, approve=withdrawal, reject=True)
    assert renewed != withdrawal
    _assert_recovered(guest, candidate)
    play(withdraw=True, approve=renewed)
    subprocess.run([*guest, '/bin/sh', '-ec',
                    ('test "$(cat /root/container.json)" = null; test ! -e /var/lib/display/releases/state.json; '
                     f'test -f /var/lib/display/releases/{candidate}/compose.yaml')], check=True)


def main():
    docker, base = local_fixture()
    executable = shutil.which(docker[0])
    if not executable:
        raise FileNotFoundError('Local Docker CLI required')
    docker[0] = executable
    with TemporaryDirectory(prefix='gateway-plan-') as temp:
        container = subprocess.check_output(
            [*docker, 'run', '--detach', '--rm', '--network=none', '--pull=never', '--platform=linux/arm64',
             '--cap-drop=ALL', '--cap-add=CHOWN', '--security-opt=no-new-privileges', base, 'sleep', '600'], text=True,
        ).strip()
        try:
            guest = [*docker, 'exec', '-i', container]
            subprocess.run([*guest, '/bin/sh', '-ec',
                            'ln -s /usr/local/bin/python3 /usr/bin/python3; mkdir -m 700 /var/lib/display'], check=True)
            rehearse(Path(temp).resolve(), guest)
        finally:
            subprocess.run([*docker, 'container', 'rm', '--force', container], check=True, stdout=subprocess.DEVNULL)
    print('PASS: target, image, source and verifier binding, stale approval refusal, offline recovery and withdrawal')


if __name__ == '__main__':
    main()
