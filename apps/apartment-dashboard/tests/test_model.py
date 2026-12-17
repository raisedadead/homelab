import json
import unittest
from xml.etree import ElementTree

import numpy as np

from scripts import model


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((model.ROOT / 'config' / 'floorplan.json').read_text())

    def test_refuses_non_demo_or_unscaled_data(self):
        for change in ({'synthetic': False}, {'synthetic': 1}, {'units': 'cm'},
                       {'source_ids': ['scan']}, {'coordinate_frame': 'Y-up'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                model.validate(self.plan | change)

    def test_bow_tie_boundary(self):
        self.plan['rooms'][0]['boundary'] = [[0, 0], [5, 4], [0, 4], [5, 0]]
        with self.assertRaisesRegex(ValueError, 'rectangle'):
            model.validate(self.plan)

    def test_wall_gap(self):
        self.plan['walls'][0]['end'][0] -= .03
        with self.assertRaisesRegex(ValueError, 'wall'):
            model.validate(self.plan)

    def test_window_past_wall_or_ceiling(self):
        window = next(o for o in self.plan['openings'] if o['type'] == 'window')
        for change in ({'offset': 3}, {'sill': 1.5}, {'width': -.1}, {'wall_id': 'east'}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'opening'):
                model.validate(self.plan | {'openings': [self.plan['openings'][0], window | change]})

    def test_foreign_nonfinite_or_outside_anchor(self):
        anchor = self.plan['anchors'][0]
        for change in ({'id': 'studio'}, {'room_id': 'elsewhere'}, {'position': [2, 2, float('nan')]},
                       {'position': [5.01, 2, 1.5]}, {'position': [2, 1, 3]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                model.validate(self.plan | {'anchors': [anchor | change, *self.plan['anchors'][1:]]})

    def test_rotated_furniture_corner_outside_despite_centre_inside(self):
        chair = next(f for f in self.plan['furniture'] if f['primitive'] == 'armchair')
        chair.update(position=[4.5, 1.7, 0], rotation=45)
        with self.assertRaisesRegex(ValueError, 'Outside'):
            model.validate(self.plan)

    def test_table_can_rest_on_but_not_penetrate_rug(self):
        table = next(f for f in self.plan['furniture'] if f['primitive'] == 'coffee_table')
        table['position'][2] -= .001
        with self.assertRaisesRegex(ValueError, 'overlaps'):
            model.validate(self.plan)

    def test_reference_tolerance_is_inclusive_and_signed(self):
        width = next(r for r in self.plan['measurements'] if r['id'] == 'width')
        for length, ok in ((4.9, True), (5.1, True), (4.899, False), (5.101, False)):
            with self.subTest(length=length):
                result, = model.measure([width], {'width': length})
                self.assertEqual(result['passed'], ok)
                self.assertAlmostEqual(result['residual'], length - 5)

    def test_failed_reference_survives_in_diagnostic_plan_without_rescaling(self):
        width = next(r for r in self.plan['measurements'] if r['id'] == 'width')
        width['reference_length'] = 6
        report = model.validate(self.plan)
        self.assertFalse(report['valid'])
        svg = ElementTree.fromstring(model.overlay(self.plan, report['measurements']))
        self.assertIn('Width: 5.0000 m · FAIL', ''.join(svg.itertext()))

    def test_anchor_mesh_centres_follow_world_coordinates_and_not_room_centre(self):
        self.plan['anchors'][0]['position'] = [3.14, 1.3, 2.28]
        report = model.validate(self.plan)
        materials = json.loads((model.ROOT / 'config' / 'materials.json').read_text())
        scene = model.scene_for(self.plan, model.palette(materials))
        for name, expected in [('pendant', [3.14, 2.28, -1.3]), ('thermometer', [.5, 1.5, -3.65])]:
            transform, geom = scene.graph[name]
            centre = scene.geometry[geom].bounds.mean(axis=0)
            np.testing.assert_allclose((transform @ [*centre, 1])[:3], expected, atol=1e-8)
            np.testing.assert_allclose(report['anchors'][name], expected)
