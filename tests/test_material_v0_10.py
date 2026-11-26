import json
import os
import unittest

import bpy

from grille_cdae.common import *
from grille_cdae.enums import *
from grille_cdae.beamng.material.material import Material
from grille_cdae.beamng.material.material_builder import MaterialBuilder
from grille_cdae.beamng.material.material_parser import MaterialParser
from grille_cdae.beamng.material.material_v0_10 import V010MaterialReader, V010Node, v0_10_node_kind, is_v0_10_material, iter_v0_10_materials, upgrade_v0_10_material
from grille_cdae.blender.shader_nodes import BaseShaderNode, BeamMaterial, SHADER_NODE_PREFIX

import grille_cdae.addon as addon


DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
BLEND = os.path.join(DATA_DIR, "v0_10.blend")  # made by data/make_v0_10.py with the 0.10 addon

with open(os.path.join(DATA_DIR, "v0_10.materials.json"), encoding="utf-8") as f:
    EXPORTED: dict[str, SDict] = json.load(f)  # what 0.10 exported for each material


def setUpModule(): addon.register()
def tearDownModule(): addon.unregister()


def _clear():
    for collection in (bpy.data.materials, bpy.data.node_groups, bpy.data.images):
        for item in list(collection): collection.remove(item)  # pyright: ignore[reportArgumentType]



class V010UpgradeTest(unittest.TestCase):

    def setUp(self):
        # appended, so the names match the json and the session stays
        _clear()
        with bpy.data.libraries.load(BLEND, link=False) as (src, dst):
            dst.materials = list(src.materials)


    def tearDown(self):
        _clear()


    def mat(self, name: str):
        return bpy.data.materials[name]


    def test_reads_what_0_10_exported(self):
        for name, expected in EXPORTED.items():
            with self.subTest(name):
                self.assertEqual(V010MaterialReader().read(self.mat(name)), expected)


    def test_detects_0_10_materials(self):
        self.assertEqual({bmat.name for bmat in iter_v0_10_materials()}, set(EXPORTED))
        self.assertFalse(is_v0_10_material(self.mat("principled")))


    def test_removed_nodes_by_sockets(self):
        kinds = {v0_10_node_kind(node) for node in self.mat("v15_detail").node_tree.nodes}  # pyright: ignore[reportOptionalMemberAccess]
        self.assertTrue({V010Node.DETAIL_COLOR, V010Node.DETAIL_UV_SCALE, V010Node.DETAIL_NORMAL, V010Node.BSDF15} <= kinds)


    def test_0_10_nodes_offer_no_update(self):
        # the socket name update would wreck 0.10 nodes, they get the material upgrade instead
        nodes = [node for node in self.mat("v15_basic").node_tree.nodes if isinstance(node, BaseShaderNode)]  # pyright: ignore[reportOptionalMemberAccess]
        self.assertTrue(nodes)
        for node in nodes:
            self.assertTrue(node.is_node_group_v0_10)
            self.assertFalse(node.is_node_group_mayor_outdated)


    def test_upgrade(self):
        for name in EXPORTED:
            with self.subTest(name):
                bmat = self.mat(name)
                upgrade_v0_10_material(bmat)
                self.assertFalse(is_v0_10_material(bmat))

                # the current export of the upgraded tree equals importing 0.10's export
                reimported = bpy.data.materials.new(f"{name}_reimported")
                MaterialParser().parse_to_bmat(Material(json.loads(json.dumps(EXPORTED[name]))), reimported)
                def export(b: bpy.types.Material):
                    data = MaterialBuilder().build_from_bmat(b).value_dict
                    for key in ("name", "mapTo"): data.pop(key, None)
                    return data
                self.assertEqual(export(bmat), export(reimported))


    def test_upgraded_values(self):
        for name in EXPORTED: upgrade_v0_10_material(self.mat(name))
        def export(name: str): return MaterialBuilder().build_from_bmat(self.mat(name))

        basic = export("v15_basic")
        self.assertEqual(basic.ground_type, "METAL")
        self.assertEqual(basic.alpha_ref, 102)
        self.assertTrue(basic.alpha_test and basic.double_sided and not basic.cast_shadows)
        self.assertEqual(basic.stages[0].metallic.map, "metal.png")
        self.assertAlmostEqual(basic.stages[0].metallic.factor, 0.7, places=5)
        self.assertTrue(basic.stages[0].color.vertex_enabled)

        stages = export("v15_stages")
        self.assertEqual(stages.active_layers, 2)
        self.assertEqual(stages.ground_type, "my_ground")
        self.assertEqual(stages.translucent.blend_mode, AlphaBlendMode.PRE_MUL_ALPHA)
        self.assertEqual(stages.stages[1].ambient_occlusion.uv, 1)

        detail = export("v15_detail")
        self.assertEqual(detail.stages[0].detail.color.map, "detail.png")
        self.assertEqual(tuple(detail.stages[0].detail.scale), (4.0, 8.0))

        v10 = export("v10_basic")
        self.assertEqual(v10.version, 1.0)
        self.assertTrue(v10.stages[0].color.instance_enabled)

        self.assertTrue(export("collision").alpha_test)
        # the tree is made of current nodes
        nodes = self.mat("v15_basic").node_tree.nodes  # pyright: ignore[reportOptionalMemberAccess]
        self.assertTrue(any(isinstance(node, BeamMaterial) and not node.is_node_group_v0_10 for node in nodes))


    def test_operator_upgrades_all(self):
        result = bpy.ops.grille.upgrade_v0_10_material(all=True)  # pyright: ignore[reportAttributeAccessIssue]
        self.assertEqual(result, {'FINISHED'})
        self.assertEqual(list(iter_v0_10_materials()), [])
        self.assertFalse(any(node.bl_idname.startswith(SHADER_NODE_PREFIX) and isinstance(node, BaseShaderNode) and node.is_node_group_v0_10
                             for bmat in bpy.data.materials if bmat.node_tree for node in bmat.node_tree.nodes))
