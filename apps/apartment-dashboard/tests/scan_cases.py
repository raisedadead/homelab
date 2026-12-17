"""Run separately with the optional scan group. Only synthetic stages are used."""

import unittest
from xml.etree import ElementTree

from pxr import Gf, Usd, UsdGeom

from scripts.scan import draw, project


def sample(up):
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(stage, up)
    UsdGeom.SetStageMetersPerUnit(stage, 0.01)
    parent = UsdGeom.Xform.Define(stage, '/Scan')
    parent.AddTranslateOp().Set(Gf.Vec3d(100, 200, 300))
    for name, depth in [('Floor0', 100), ('Wall0', 10)]:
        mesh = UsdGeom.Mesh.Define(stage, '/Scan/' + name)
        mesh.AddTranslateOp().Set(Gf.Vec3d(50, 0, 0))
        mesh.CreatePointsAttr([(x, 0, -y) if up == 'Y' else (x, y, 0)
                               for x, y in [(0, 0), (200, 0), (200, depth), (0, depth)]])
        mesh.CreateFaceVertexCountsAttr([3, 3])
        mesh.CreateFaceVertexIndicesAttr([0, 1, 2, 0, 2, 3])
    return stage


class ProjectionTests(unittest.TestCase):
    def test_parent_and_child_translations_before_unit_conversion(self):
        for up, y in [('Y', -3), ('Z', 2)]:
            with self.subTest(up=up):
                layers, _ = project(sample(up))
                self.assertEqual(layers['floor'].bounds, (1.5, y, 3.5, y + 1))
                self.assertAlmostEqual(layers['wall'].area, 0.2)
                tree = ElementTree.fromstring(draw(layers))
                self.assertEqual(len(tree.findall('{*}path')), 2)

    def test_no_fallback_for_unauthored_scale_or_axis(self):
        for key in ('metersPerUnit', 'upAxis'):
            stage = sample('Y')
            stage.ClearMetadata(key)
            with self.assertRaisesRegex(ValueError, 'Missing authored'):
                project(stage)

    def test_no_bounding_box_instead_of_missing_structure(self):
        stage = sample('Y')
        stage.RemovePrim('/Scan/Wall0')
        with self.assertRaisesRegex(ValueError, 'No named floor'):
            project(stage)
