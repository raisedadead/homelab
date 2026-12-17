import json
import unittest
from pathlib import Path

import trimesh
import yaml

from scripts.card import make_card, make_sidebar


class MarkerSafety(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene = trimesh.load_scene('output/apartment.glb', process=False, merge_primitives=True)

    def setUp(self):
        self.plan = json.loads(Path('config/floorplan.json').read_text())
        self.config = yaml.safe_load(Path('config/bindings.yaml').read_text())

    def test_misplaced_anchor_cannot_dispatch_to_wrong_mesh(self):
        self.config['bindings'][0]['mesh_node'] = 'thermometer'
        with self.assertRaisesRegex(ValueError, 'does not match anchor'):
            make_card(self.plan, self.config, self.scene)

    def test_real_entity_cannot_enter_preview(self):
        self.config['bindings'][0]['entity'] = 'light.not_a_demo'
        with self.assertRaisesRegex(ValueError, 'demo entity'):
            make_card(self.plan, self.config, self.scene)

    def test_demo_prefix_cannot_hide_another_target(self):
        self.config['bindings'][0]['entity'] = 'light.demo_pendant,light.other'
        with self.assertRaisesRegex(ValueError, 'demo entity'):
            make_card(self.plan, self.config, self.scene)

    def test_sensor_cannot_toggle(self):
        self.config['bindings'][1]['tap_action'] = 'toggle'
        with self.assertRaisesRegex(ValueError, 'Unsupported marker action'):
            make_card(self.plan, self.config, self.scene)

    def test_presets_cannot_override_action_or_target(self):
        card = make_card(self.plan, self.config, self.scene)
        for key, value in [('perform_action', 'light.turn_off'), ('target', {'entity_id': 'all'})]:
            with self.subTest(key=key):
                presets = self.config['presets'].copy()
                presets[0] = {**presets[0], key: value}
                with self.assertRaisesRegex(ValueError, 'Presets may only'):
                    make_sidebar(card, presets)

    def test_missing_sensor_is_not_silently_dropped(self):
        self.config['bindings'].pop()
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            make_card(self.plan, self.config, self.scene)
