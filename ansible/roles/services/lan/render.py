"""Render one local DNS and HTTPS policy without contacting a target."""

import argparse
import os
import re
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

TEMPLATES = Path(__file__).with_name('templates')
PRIVATE = tuple(map(IPv4Network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))
LABEL = re.compile(r'[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?')


class InventoryLoader(yaml.SafeLoader):
    # A duplicate access or backend key must not silently override the first.
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError('Repeated inventory key')
        return result


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fields(row, *names):
    require(isinstance(row, dict) and row.keys() == set(names), 'Missing or unexpected inventory field')


def label(value):
    require(isinstance(value, str) and LABEL.fullmatch(value), 'Expected a lowercase DNS label')
    return value


def ipv4(value):
    require(isinstance(value, str), 'Expected a literal IPv4 address')
    return IPv4Address(value)


def validate(lan):
    fields(lan, 'mode', 'zone', 'host', 'address', 'legacy', 'clients', 'forwarders', 'services')
    require(lan['mode'] in ('pilot', 'household'), 'Specify a LAN scope')
    pilot = lan['mode'] == 'pilot'
    zone = lan['zone']
    require(isinstance(zone, str) and zone.startswith('lan.') and len(zone) <= 189,
            'Expected a LAN subdomain')
    parts = zone.split('.')
    require(len(parts) >= 3, 'Expected a parent domain')
    for part in parts:
        label(part)
    host = label(lan['host'])
    require(lan['legacy'] == host + '.' + zone[4:], 'Legacy name must match the host in the parent zone')
    address = ipv4(lan['address'])
    require(any(address in block for block in PRIVATE), 'Use a private LAN address')
    fields(lan['clients'], 'restricted', 'household', 'admin')
    networks = []
    for group, ranges in lan['clients'].items():
        require(isinstance(ranges, list), 'Expected client networks')
        if pilot:
            require(len(ranges) == (1 if group == 'restricted' else 0), 'Only one restricted pilot client')
        else:
            require(ranges, 'Declare each client class explicitly')
        for value in ranges:
            require(isinstance(value, str), 'Expected a client CIDR')
            net = IPv4Network(value)
            require(str(net) == value and any(net.subnet_of(block) for block in PRIVATE),
                    'Use a canonical private client CIDR')
            if pilot:
                require(net.prefixlen == 32 and address not in net, 'Pilot needs one distinct client address')
            require(not any(net.overlaps(other) for other in networks), 'Client ranges overlap')
            networks.append(net)
    require(isinstance(lan['forwarders'], list) and bool(lan['forwarders']) != pilot,
            'Use DNS upstreams only for the household scope')
    for value in lan['forwarders']:
        ip = ipv4(value)
        require(ip != address and not (ip.is_loopback or ip.is_link_local or ip.is_multicast
                                        or ip.is_unspecified or ip.is_reserved), 'Invalid DNS upstream')

    reserved = {host, 'localhost', 'ns', 'dns', 'ntp', 'router', 'gateway', 'www', 'local'}
    require(isinstance(lan['services'], list) and lan['services'], 'No LAN services')
    if pilot:
        require(len(lan['services']) == 1, 'Only one pilot service')
    for service in lan['services']:
        fields(service, 'label', 'backend', 'access', 'health', 'owner', 'egress', 'backup', 'recovery')
        name = label(service['label'])
        require(name not in reserved, 'Duplicate or reserved service name')
        reserved.add(name)
        require(service['access'] in ('display', 'household', 'admin'), 'Unknown access class')
        label(service['owner'])
        label(service['backup'])
        label(service['recovery'])
        require(isinstance(service['egress'], list), 'Declare egress dependencies, even if empty')
        for dependency in service['egress']:
            label(dependency)
        require(isinstance(service['health'], str) and re.fullmatch(r'/[a-zA-Z0-9_/-]*', service['health']),
                'Invalid health path')
        backend = service['backend']
        require(isinstance(backend, str), 'Expected an upstream target')
        if pilot:
            require(name == 'trial' and service['access'] == 'display' and not service['egress']
                    and backend == 'unix//run/lan/trial.sock' and service['backup'] == 'stateless',
                    'Pilot requires the stateless trial socket without dependencies')
        if backend == f'unix//run/lan/{name}.sock':
            continue
        match = re.fullmatch(r'http://([0-9.]+):([1-9][0-9]{0,4})', backend)
        if not match or int(match[2]) > 65535:
            raise ValueError('Use a service socket or a literal private HTTP endpoint')
        ip = ipv4(match[1])
        require(any(ip in block for block in PRIVATE) and ip != address and
                not any(ip in net for net in networks), 'Backend must be separate from the edge and clients')


def render(inventory, output):
    data = yaml.load(inventory.read_bytes(), Loader=InventoryLoader)
    fields(data, 'lan')
    validate(data['lan'])
    env = Environment(loader=FileSystemLoader(TEMPLATES), undefined=StrictUndefined,
                      trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
    if output.exists() or output.is_symlink():
        raise FileExistsError('Use a new revision directory')
    with TemporaryDirectory(dir=output.parent) as directory:
        stage = Path(directory)
        for name in ('unbound.conf', 'Caddyfile'):
            content = env.get_template(name + '.j2').render(lan=data['lan'])
            (stage / name).write_text(content)
        stage.rename(output)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inventory', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        render(args.inventory, args.output)
    except yaml.YAMLError:
        parser.error('Invalid inventory YAML')
    except (OSError, ValueError) as error:
        parser.error(str(error))
