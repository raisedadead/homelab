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
        for group, addresses in [('restricted', []), ('restricted', ['172.29.74.0/24']),
                                 ('restricted', ['172.29.74.2/32']),
                                 ('restricted', ['172.29.74.33/32', '172.29.74.34/32']),
                                 ('household', ['172.29.74.34/32']), ('admin', ['172.29.74.34/32'])]:
            with self.subTest(group=group, addresses=addresses):
                self.reject(original | {'clients': original['clients'] | {group: addresses}})
        for key, value in [('access', 'admin'), ('backend', 'http://172.29.72.4:8080'),
                           ('label', 'display'), ('egress', ['homeassistant']), ('backup', 'snapshot')]:
            with self.subTest(key=key):
                self.reject(original | {'services': [original['services'][0] | {key: value}]})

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
