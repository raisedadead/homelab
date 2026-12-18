"""Rehearse the unmodified gateway playbook with an invented host and no SSH or registry access."""

import json
import re
import shlex
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

ANSIBLE = Path(__file__).resolve().parents[2]
APP = ANSIBLE.parent / 'apps/apartment-dashboard'
TARGET = 'gateway-fixture'
HOST = 'first.example.test'
BUILD = {'publisher': 'fixture/private', 'source': 'a' * 40, 'run': 12, 'signed': False,
         'image': 'ghcr.io/fixture/apartment-gateway@sha256:' + 'b' * 64}


def local_image():
    # Use the builder's actual digest and local Unix socket policy, not a tag or a second pin.
    command = 'from scripts.display_image import BASE, local_docker; print(BASE, *local_docker(), sep="\\n")'
    base, *docker = subprocess.check_output([APP / '.venv/bin/python', '-B', '-c', command],
                                            cwd=APP, text=True).splitlines()
    executable = shutil.which(docker[0])
    if not executable:
        raise FileNotFoundError('Local Docker CLI required')
    docker[0] = executable
    image, = json.loads(subprocess.check_output([*docker, 'image', 'inspect', base]))
    if (image['Os'], image['Architecture']) != ('linux', 'arm64'):
        raise ValueError('Expected the cached Linux ARM64 Python base')
    return docker, base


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
    for name in ('op', 'gh', 'scp', 'sftp'):
        guard = work / name
        guard.write_text('#!/bin/sh\necho "$0" > "$HOME/blocked"\nexit 1\n')
        guard.chmod(0o700)
    config = work / 'ansible.cfg'
    config.write_text('[defaults]\nstdout_callback = ansible.posix.json\n[inventory]\nenable_plugins = yaml\n')
    inventory = work / 'inventory.yml'
    compose = sha256((APP / 'gateway/compose.yaml').read_bytes()).hexdigest()
    variables = {'gateway_operation': 'deploy', 'gateway_timesync_uid': 101,
                 'gateway_origin': 'https://display.example.test', 'gateway_revision': 'c' * 64}

    def plan(host=HOST, build=BUILD, approve=None):
        connection = {'ansible_connection': 'ssh', 'ansible_host': host, 'ansible_user': 'root',
                      'ansible_python_interpreter': '/usr/bin/python3', 'ansible_ssh_executable': str(transport),
                      'ansible_ssh_transfer_method': 'piped'}
        inventory.write_text(json.dumps({'all': {'hosts': {TARGET: connection}}}))
        selection = variables | {'gateway_build': build}
        if approve is not None:
            selection['gateway_approve'] = approve
        result = subprocess.run(
            [ANSIBLE / '.venv/bin/ansible-playbook', '-i', inventory, '--limit', TARGET,
             ANSIBLE / 'playbooks/display-gateway.yml', '-e', json.dumps(selection)],
            cwd=work, env={'HOME': str(work), 'PATH': f'{work}:/usr/bin:/bin', 'LANG': 'en_US.UTF-8',
                           'ANSIBLE_CONFIG': str(config), 'ANSIBLE_ROLES_PATH': str(ANSIBLE / 'roles'),
                           'PYTHONDONTWRITEBYTECODE': '1', 'LAB_HOST': host, 'OP_ACCOUNT': 'fixture'},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, timeout=60, check=False,
        )
        if blocked.exists():
            raise AssertionError(f'Attempted forbidden command: {blocked.read_text()}')
        report = json.loads(result.stdout)
        play, = report['plays']
        events = [task['hosts'][TARGET] for task in play['tasks'] if TARGET in task['hosts']]
        failures = [event for event in events if event.get('failed')]
        stats = report['stats'][TARGET]
        if result.returncode != (0 if approve is None else 2) or stats['changed'] or stats['unreachable']:
            raise AssertionError((result.returncode, stats, failures))
        if approve is not None:
            failure, = failures
            assert failure.get('assertion') == 'gateway_approve == gateway_digest', failure
            assert failure['evaluated_to'] is False
        else:
            assert not failures
        review, = [event['msg'] for event in events if event['action'] == 'ansible.builtin.debug'
                   and not event.get('skipped')]
        assert review['image_digest'] == build['image'].split('@')[1]
        assert review['compose_sha256'] == compose
        state = review['state']
        assert state['current'] == state['previous'] == 'none' and state['changed'] is False
        assert re.fullmatch('[a-f0-9]{64}', state['candidate']) and re.fullmatch('[a-f0-9]{64}', review['approval'])
        return review['approval'], state['candidate']

    approval, candidate = plan()
    repeated = plan()
    assert repeated == (approval, candidate)
    other, same = plan(host='second.example.test')
    assert other != approval and same == candidate
    changed = BUILD | {'image': BUILD['image'][:-1] + 'd'}
    replacement, next_candidate = plan(build=changed)
    assert replacement != approval and next_candidate != candidate
    stale = plan(build=changed, approve=approval)
    assert stale == (replacement, next_candidate)
    subprocess.run([*guest, '/bin/sh', '-ec',
                    'test ! -e /var/lib/display/releases; set -- /tmp/display-compose-*; test ! -e "$1"'], check=True)


def main():
    docker, base = local_image()
    with TemporaryDirectory(prefix='gateway-plan-') as temp:
        container = subprocess.check_output(
            [*docker, 'run', '--detach', '--rm', '--network=none', '--pull=never', '--platform=linux/arm64',
             '--cap-drop=ALL', '--security-opt=no-new-privileges', base, 'sleep', '600'], text=True,
        ).strip()
        try:
            guest = [*docker, 'exec', '-i', container]
            subprocess.run([*guest, '/bin/sh', '-ec',
                            'ln -s /usr/local/bin/python3 /usr/bin/python3; mkdir -m 700 /var/lib/display'], check=True)
            rehearse(Path(temp).resolve(), guest)
        finally:
            subprocess.run([*docker, 'container', 'rm', '--force', container], check=True, stdout=subprocess.DEVNULL)
    print('PASS: stable Ansible plan, target and image binding, stale approval rejected before credentials')


if __name__ == '__main__':
    main()
