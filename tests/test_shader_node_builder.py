import unittest

import bpy

from grille_cdae.common import *
from grille_cdae.enums import *
from grille_cdae.blender.shader_node_builder import NodeTreeBuilder, NodeSignature, BundleType



INNER = NodeSignature(
    ("Color", SocketType.Color),
    ("Alpha", SocketType.Float),
)
OUTER = NodeSignature(
    ("Value", SocketType.Float),
    ("Inner", INNER),
)



class ShaderNodeBuilderTest(unittest.TestCase):

    def setUp(self):
        self.tree = cast(bpy.types.ShaderNodeTree, bpy.data.node_groups.new("builder_test", "ShaderNodeTree"))
        self.ntb = NodeTreeBuilder(self.tree)


    def tearDown(self):
        bpy.data.node_groups.remove(self.tree)


    def value(self):
        return self.ntb.nc.node(bpy.types.ShaderNodeValue)


    def test_true_division(self):
        value = self.value()
        for result, linked, constant in ((value / 2, 0, 1), (2 / value, 1, 0)):
            node = cast(bpy.types.ShaderNodeMath, cast(Any, result).node)
            self.assertEqual(node.operation, "DIVIDE")
            self.assertTrue(node.inputs[linked].is_linked)
            self.assertEqual(node.inputs[constant].default_value, 2)


    def test_mix_bundle(self):
        nc = self.ntb.nc
        a = nc.combine_bundle(OUTER)
        b = nc.combine_bundle(OUTER)
        result = nc.mix_bundle(OUTER, 0.5, a[0], b[0])

        combine = cast(Any, result).node
        self.assertEqual(combine.bl_idname, "NodeCombineBundle")
        self.assertEqual(result.get_output(), combine.outputs[0])
        for name in ("Value", "Inner", SocketName.TypeId): self.assertTrue(combine.inputs[name].is_linked, name)

        inner = combine.inputs["Inner"].links[0].from_node
        self.assertEqual(inner.bl_idname, "NodeCombineBundle")
        for name in ("Color", "Alpha", SocketName.TypeId): self.assertTrue(inner.inputs[name].is_linked, name)


    def test_bundle_type_id(self):
        nc = self.ntb.nc
        combine = cast(Any, nc.combine_bundle(INNER)).node
        self.assertEqual([item.name for item in combine.bundle_items], ["Color", "Alpha", SocketName.TypeId])
        self.assertEqual(combine.inputs[SocketName.TypeId].default_value, BundleType.ANY)

        value = self.value()
        combine = cast(Any, nc.combine_bundle(INNER, type_id=value)).node
        self.assertTrue(combine.inputs[SocketName.TypeId].is_linked)


    def test_bundle_helpers(self):
        bundle = self.ntb.nc.seperate_bundle(INNER)
        self.assertIs(bundle.enabled, bundle.enabled)  # created once
        enabled = cast(Any, bundle.enabled).node
        self.assertEqual(enabled.operation, "GREATER_THAN")
        self.assertEqual(enabled.inputs[0].links[0].from_socket, bundle.node.outputs[SocketName.TypeId])
        accepts = cast(Any, bundle.accepts(BundleType.FIRST)).node
        self.assertEqual(accepts.operation, "MAXIMUM")
