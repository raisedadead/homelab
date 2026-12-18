import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

from roles.services.lan.render import render

HERE = Path(__file__).resolve().parent


class LANInventory(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.input = Path(temp.name) / 'inventory.yml'
        self.output = Path(temp.name) / 'revision'
        self.inventory = (HERE / 'inventory.yml').read_text()

    def test_rejects_unsafe_inventory_before_publishing(self):
        original = yaml.safe_load(self.inventory)['lan']
        for field, value in [
            ('label', 'home'), ('label', 'display'), ('label', 'a.b'), ('label', '*'),
            ('label', 'Bad\nroute'), ('owner', ''), ('recovery', None), ('access', 'everyone'),
            ('egress', '*'), ('health', '/\nrespond 200'), ('backend', 'http://example.test:80'),
            ('backend', 'http://169.254.169.254:80'), ('backend', 'http://172.29.71.2:443'),
            ('backend', 'http://172.29.71.17:8000'), ('backend', 'http://172.29.72.4:65536'),
            ('backend', 'unix//run/docker.sock'), ('backend', 'unix//run/lan/display.sock'),
        ]:
            with self.subTest(field=field, value=value):
                lan = deepcopy(original)
                lan['services'][1][field] = value
                self.reject(lan)
        for field in ('access', 'owner', 'health', 'backup', 'recovery', 'egress'):
            with self.subTest(missing=field):
                lan = deepcopy(original)
                del lan['services'][1][field]
                self.reject(lan)
        for change in [
            {'zone': 'example.test'}, {'legacy': 'example.test'}, {'address': '0.0.0.0'},
            {'forwarders': [original['address']]},
            {'clients': original['clients'] | {'admin': ['172.29.71.0/24']}},
            {'clients': original['clients'] | {'restricted': ['0.0.0.0/0']}},
        ]:
            with self.subTest(change=change):
                self.reject(original | change)

    def reject(self, lan):
        self.input.write_text(yaml.safe_dump({'lan': lan}))
        with self.assertRaises(ValueError):
            render(self.input, self.output)
        self.assertFalse(self.output.exists())

    def test_pilot_cannot_expand_to_extra_clients_or_targets(self):
        original = yaml.safe_load((HERE / 'pilot-inventory.yml').read_bytes())['lan']
        for key, value in [('mode', 'household'), ('forwarders', ['172.29.74.3']),
                           ('services', original['services'] * 2)]:
            with self.subTest(key=key):
                self.reject(original | {key: value})
        self.reject_extra_clients(original)
        for key, value in [('access', 'admin'), ('backend', 'http://172.29.72.4:8080'),
                           ('label', 'display'), ('egress', ['homeassistant']), ('backup', 'snapshot')]:
            with self.subTest(key=key):
                self.reject(original | {'services': [original['services'][0] | {key: value}]})

    def display_pilot(self):
        lan = yaml.safe_load((HERE / 'pilot-inventory.yml').read_bytes())['lan']
        lan['mode'] = 'display-pilot'
        lan['services'] = yaml.safe_load(self.inventory)['lan']['services'][:1]
        return lan

    def test_display_pilot_rejects_other_services_and_clients(self):
        lan = self.display_pilot()
        display = lan['services'][0]
        for key, value in [
            ('label', 'trial'), ('access', 'household'), ('access', 'admin'),
            ('backend', 'http://172.29.72.4:8080'), ('health', '/health'),
            ('owner', 'infrastructure'), ('egress', []), ('egress', ['homeassistant', 'other']),
            ('backup', 'stateless'), ('recovery', 'redeploy-stateless'),
        ]:
            with self.subTest(key=key, value=value):
                self.reject(lan | {'services': [display | {key: value}]})
        trial = yaml.safe_load((HERE / 'pilot-inventory.yml').read_bytes())['lan']['services']
        for services in (trial, [display, *trial]):
            with self.subTest(services=services):
                self.reject(lan | {'services': services})
        self.reject(lan | {'forwarders': ['172.29.74.3']})
        self.reject_extra_clients(lan)

    def reject_extra_clients(self, lan):
        for group, addresses in [('restricted', []), ('restricted', ['172.29.74.0/24']),
                                 ('restricted', ['172.29.74.2/32']),
                                 ('restricted', ['172.29.74.33/32', '172.29.74.34/32']),
                                 ('household', ['172.29.74.34/32']), ('admin', ['172.29.74.34/32'])]:
            with self.subTest(group=group, addresses=addresses):
                self.reject(lan | {'clients': lan['clients'] | {group: addresses}})

    def test_display_pilot_publishes_only_display_for_one_client(self):
        self.input.write_text(yaml.safe_dump({'lan': self.display_pilot()}))
        render(self.input, self.output)
        dns = (self.output / 'unbound.conf').read_text()
        self.assertEqual([line.strip() for line in dns.splitlines() if 'local-data:' in line],
                         ['local-data: "display.lan.example.test. 60 IN A 172.29.74.2"'])
        self.assertIn('access-control: 172.29.74.33/32 refuse_non_local', dns)
        self.assertIn('local-zone: "." refuse', dns)
        self.assertNotIn('forward-zone:', dns)
        edge = (self.output / 'Caddyfile').read_text()
        self.assertEqual([line.strip() for line in edge.splitlines()
                          if line.strip().startswith(('host ', 'remote_ip ', 'reverse_proxy '))], [
            'host display.lan.example.test',
            'remote_ip 172.29.74.33/32',
            'reverse_proxy @service1 unix//run/lan/display.sock',
        ])
        self.assertIn('strict_sni_host', edge)
        self.assertIn('respond 403', edge)

    def test_permanent_edge_has_no_dns_or_extensible_routes(self):
        inventory = HERE / 'display-edge-inventory.yml'
        lan = yaml.safe_load(inventory.read_bytes())['lan']
        for change in [
            {'services': yaml.safe_load(self.inventory)['lan']['services']},
            {'forwarders': []}, {'host': 'home'}, {'legacy': 'home.example.test'},
            {'address': '0.0.0.0'}, {'address': '::'}, {'address': '127.0.0.1'},
            {'zone': 'lan.*.test'}, {'zone': 'lan.example.test\nrespond 200'},
            {'clients': lan['clients'] | {'admin': ['172.29.74.65/32']}},
        ]:
            with self.subTest(change=change):
                self.reject(lan | change)
        for ranges in [[], ['0.0.0.0/0'], ['127.0.0.1/32'], ['::/0'], ['172.29.74.33'],
                       ['172.29.74.1/24'], ['172.29.74.32/28', '172.29.74.33/32']]:
            with self.subTest(ranges=ranges):
                self.reject(lan | {'clients': {'restricted': ranges}})

        render(inventory, self.output)
        self.assertEqual([path.name for path in self.output.iterdir()], ['Caddyfile'])
        edge = (self.output / 'Caddyfile').read_text()
        self.assertEqual([line.strip() for line in edge.splitlines()
                          if line.strip().startswith(('https://', 'bind ', 'tls ', 'reverse_proxy '))], [
            'https://display.lan.example.test {', 'bind 172.29.74.2',
            'tls /certs/display/tls.crt /certs/display/tls.key',
            'reverse_proxy @allowed unix//run/lan/display.sock {',
            'https://ha.lan.example.test {', 'bind 172.29.74.2',
            'tls /certs/ha/tls.crt /certs/ha/tls.key',
            'reverse_proxy @allowed http://127.0.0.1:8123 {',
        ])

    def test_repeated_key_cannot_change_admin_to_public_display(self):
        self.input.write_text(self.inventory.replace('access: admin', 'access: admin\n      access: display'))
        with self.assertRaisesRegex(ValueError, 'Repeated'):
            render(self.input, self.output)
        self.assertFalse(self.output.exists())

    def test_new_service_is_atomic_and_prior_revision_survives(self):
        data = yaml.safe_load(self.inventory)
        console = data['lan']['services'].pop()
        self.input.write_text(yaml.safe_dump(data))
        render(self.input, self.output)
        original = {path.name: path.read_bytes() for path in self.output.iterdir()}
        self.assertEqual(set(original), {'unbound.conf', 'Caddyfile'})
        data['lan']['services'].append(console)
        self.input.write_text(yaml.safe_dump(data))
        with self.assertRaises(FileExistsError):
            render(self.input, self.output)
        second = self.output.with_name('next')
        render(self.input, second)
        for name, before in original.items():
            self.assertEqual((self.output / name).read_bytes(), before)
            self.assertNotIn(b'console.lan.example.test', before)
            self.assertIn(b'console.lan.example.test', (second / name).read_bytes())
