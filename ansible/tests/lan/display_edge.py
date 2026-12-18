"""Plan without SSH; run the pinned permanent edge in a disposable host network namespace."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from edge import issue
from viewer import local_fixture

HERE = Path(__file__).resolve().parent
ANSIBLE = HERE.parents[1]
ROLE = ANSIBLE / 'roles/services/lan'


def plan(lab):
    policy = lab / 'policy.yml'
    policy.write_bytes((HERE / 'display-edge-inventory.yml').read_bytes())
    policy.chmod(0o600)
    config = lab / 'ansible.cfg'
    config.write_text('[defaults]\nstdout_callback = ansible.posix.json\n[inventory]\nenable_plugins = host_list\n')
    selection = {'lan_inventory': str(policy), 'gateway_origin': 'https://display.lan.example.test',
                 'gateway_ha_origin': 'https://ha.lan.example.test', 'edge_operation': 'deploy'}

    def play(inputs, reject=False):
        result = subprocess.run(
            [ANSIBLE / '.venv/bin/ansible-playbook', '-i', 'fixture,', '--limit', 'fixture',
             ANSIBLE / 'playbooks/display-edge.yml', '-e', json.dumps(inputs)],
            cwd=lab, env={'HOME': str(lab), 'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8',
                          'ANSIBLE_CONFIG': str(config), 'ANSIBLE_ROLES_PATH': str(ANSIBLE / 'roles'),
                          'ANSIBLE_SSH_EXECUTABLE': '/usr/bin/false', 'PYTHONDONTWRITEBYTECODE': '1'},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, timeout=20, check=False)
        assert 'lan.example.test' not in result.stdout and '172.29.74.' not in result.stdout
        report = json.loads(result.stdout)
        stats = report['stats']['fixture']
        assert result.returncode == (2 if reject else 0) and not stats['changed'] and not stats['unreachable'], stats
        return [task['hosts']['fixture'] for task in report['plays'][0]['tasks'] if 'fixture' in task['hosts']]

    approval, = [e['msg']['approval'] for e in play(selection) if e['action'] == 'ansible.builtin.debug']
    assert re.fullmatch('[0-9a-f]{64}', approval)
    stale = play(selection | {'edge_operation': 'withdraw', 'edge_approve': approval}, reject=True)
    assert stale[-1]['assertion'] == 'edge_approve == edge_digest'
    play(selection | {'gateway_ha_origin': 'https://other.lan.example.test'}, reject=True)
    return json.loads(subprocess.check_output([sys.executable, '-IB', ROLE / 'render.py', policy, '--edge']))['config']


def rehearse(lab):
    docker, base = local_fixture()
    (lab / 'Caddyfile').write_text(plan(lab))
    certs = lab / 'certs'
    certs.mkdir()
    with (lab / 'ca.crt').open('wb') as roots:
        for label in ('display', 'ha'):
            store = lab / label
            store.mkdir()
            issue(store, f'{label}.lan.example.test')
            (store / 'certs/first').rename(certs / label)
            roots.write((store / 'ca.crt').read_bytes())

    # Instead of host networking on the Mac, share only a disposable namespace.
    # Restore Linux's privileged-port floor: ordinary Docker bridges set it to 0.
    edge = yaml.safe_load((ROLE / 'files/compose.yaml').read_bytes())['services']['edge']
    assert edge.pop('container_name') == 'display-edge' and edge['network_mode'] == 'host'
    edge.update(network_mode='service:host', restart='no')
    sources = {'/certs': str(certs), '/run/lan': 'socket'}
    for mount in edge['volumes']:
        if mount['target'] in sources:
            mount['source'] = sources[mount['target']]
        if mount['source'] == 'socket':
            mount['type'] = 'volume'
            del mount['bind']
    script = f'{HERE}/display_edge_guest.py:/guest.py:ro'
    guest = {'image': base, 'pull_policy': 'never', 'entrypoint': ['python', '-IB', '/guest.py'],
             'cap_drop': ['ALL'], 'user': '10001:10001', 'read_only': True, 'security_opt': ['no-new-privileges:true']}
    host = guest | {'command': ['serve'], 'volumes': [script, 'socket:/run/lan'],
                    'networks': {'lan': {'ipv4_address': '172.29.74.2'}},
                    'sysctls': {'net.ipv4.ip_unprivileged_port_start': '1024'},
                    'healthcheck': {'test': ['CMD-SHELL', 'test -S /run/lan/display.sock'], 'interval': '1s'}}
    client = guest | {'volumes': [script, './ca.crt:/ca.crt:ro'],
                      'networks': {'lan': {'ipv4_address': '${CLIENT_IP:?}'}}}
    network = {'internal': True, 'driver_opts': {'com.docker.network.bridge.gateway_mode_ipv4': 'isolated'},
               'ipam': {'config': [{'subnet': '172.29.74.0/24'}]}}
    volume = {'driver_opts': {'type': 'tmpfs', 'device': 'tmpfs', 'o': 'uid=10001,gid=10001,mode=0700'}}
    spec = lab / 'compose.yaml'
    spec.write_text(yaml.safe_dump({'services': {'host': host, 'edge': edge, 'client': client},
                                    'networks': {'lan': network}, 'volumes': {'socket': volume}}))

    def compose(*args, ip='172.29.74.33'):
        subprocess.run([*docker, 'compose', '--env-file', os.devnull, '-p', lab.name, '-f', spec, *args],
                       env={**os.environ, 'CLIENT_IP': ip}, timeout=30, check=True)

    try:
        compose('up', '--detach', '--pull', 'never', '--no-build', '--wait', '--wait-timeout', '15', 'host', 'edge')
        for ip in ('172.29.74.33', '172.29.74.49', '172.29.74.65'):
            compose('run', '--rm', '-T', '--no-deps', '--pull', 'never', 'client', ip, ip=ip)
    finally:
        compose('down', '--volumes', '--timeout', '1')
    print('PASS: private plan, stale approval, isolated privileged port, exact TLS siblings, ACLs and forwarding')


if __name__ == '__main__':
    with TemporaryDirectory(prefix='display-edge-') as directory:
        os.umask(0o022)
        rehearse(Path(directory).resolve())
