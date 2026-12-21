import math
import os
import tempfile
import unittest

import bpy
from mathutils import Vector

from grille_cdae.common import *
from grille_cdae.enums import *
from grille_cdae.blender.shader_nodes import ShaderNodeRegistry, BaseShaderNode, BeamRGBAMath, BeamImageTex, BeamBSDF15, BeamBSDFCollision, BeamDetailNormal, BeamUVAnimation, BeamUVData, ImageType, BeamBDSF10Basic, BeamImageTexConverter, BeamPaint, PaintTarget, PaintType, BeamObjectPaint, ObjectPaintAttribute
from grille_cdae.blender.shader_nodes import NODE_GROUP_VERSION_MAYOR_KEY, NODE_GROUP_VERSION_MINOR_KEY, update_node_groups, apply_deferred_updates

import grille_cdae.addon as addon


def setUpModule(): addon.register()
def tearDownModule(): addon.unregister()



class ShaderNodesTest(unittest.TestCase):
    """Builds the node group of every custom node (and its variants) from scratch."""

    def setUp(self):
        self.bmat = bpy.data.materials.new("nodes")
        self.tree = not_none(self.bmat.node_tree)


    def tearDown(self):
        bpy.data.materials.remove(self.bmat)
        for group in list(bpy.data.node_groups): bpy.data.node_groups.remove(group)
        for image in list(bpy.data.images): bpy.data.images.remove(image)


    def new(self, cls: type[BaseShaderNode]):
        return cast(BaseShaderNode, self.tree.nodes.new(cls.bl_idname))


    def build(self, node: BaseShaderNode):
        # Blender only prints exceptions raised in init / update callbacks, rebuild directly so they surface
        name = node.get_node_group_name()
        if name in bpy.data.node_groups: bpy.data.node_groups.remove(bpy.data.node_groups[name])
        node.init(bpy.context)

        tree = not_none(node.node_tree)
        self.assertEqual(tree.name, name)
        self.assertFalse(node.is_node_group_outdated)


    def test_build_all_nodes(self):
        for cls in ShaderNodeRegistry.nodes:
            with self.subTest(cls.__name__):
                self.build(self.new(cls))


    def test_shared_group(self):
        for cls in ShaderNodeRegistry.nodes:
            with self.subTest(cls.__name__):
                self.assertEqual(self.new(cls).node_tree, self.new(cls).node_tree)


    def test_menu_defaults(self):
        # menu items come from the linked Menu Switch, a default set before linking would be lost
        for cls in ShaderNodeRegistry.nodes:
            node = self.new(cls)
            for socket in node.inputs:
                if socket.type == "MENU":
                    with self.subTest(f"{cls.__name__}.{socket.name}"):
                        self.assertNotEqual(cast(bpy.types.NodeSocketMenu, socket).default_value, "")


    def test_minor_update_keeps_links_and_values(self):
        node = self.new(BeamBSDFCollision)
        not_none(node.node_tree)[NODE_GROUP_VERSION_MINOR_KEY] = -1
        rgb = self.tree.nodes.new("ShaderNodeRGB")
        self.tree.links.new(rgb.outputs[0], node.inputs["Color"])
        display = node.inputs["Display"]
        cast(bpy.types.NodeSocketBool, display).default_value = False
        display.display_shape = "CIRCLE"
        display.hide = True

        update_node_groups()

        self.assertFalse(node.is_node_group_outdated)
        self.assertEqual(not_none(node.node_tree).name, node.get_node_group_name())
        self.assertEqual([link.from_node for link in node.inputs["Color"].links], [rgb])
        display = node.inputs["Display"]
        self.assertFalse(cast(bpy.types.NodeSocketBool, display).default_value)
        self.assertEqual(display.display_shape, "CIRCLE_DOT")
        self.assertTrue(display.hide)


    def test_minor_update_nested_groups(self):
        # outer and nested groups all stale, removing an outer group removes the nodes nested in it
        node = self.new(BeamBSDF15)
        for group in bpy.data.node_groups: group[NODE_GROUP_VERSION_MINOR_KEY] = -1

        update_node_groups()

        self.assertFalse(node.is_node_group_outdated)
        self.assertFalse([group.name for group in bpy.data.node_groups if group.name.endswith("_outdated")])
        for tree in [self.tree, *bpy.data.node_groups]:
            for inner in tree.nodes:
                if isinstance(inner, BaseShaderNode):
                    with self.subTest(f"{tree.name}/{inner.name}"):
                        self.assertFalse(inner.is_node_group_outdated)


    def fake_old_mayor(self, node: BaseShaderNode, old_names: dict[str, str]):
        """Turns the node's group into one from the previous major version, with sockets renamed back."""
        group = not_none(node.node_tree)
        group.name = f"{group.name}_old"
        group[NODE_GROUP_VERSION_MAYOR_KEY] = node.ng_version_mayor - 1
        for item in not_none(group.interface).items_tree:
            if item.name in old_names: item.name = old_names[item.name]
        group.interface_update(bpy.context)
        self.assertTrue(node.is_node_group_mayor_outdated)


    def update_with_renames(self, node: BaseShaderNode, renames: dict[str, str]) -> list[str]:
        """Runs the major update as if the node declared the renames, nodes stay at version 0 until the rework is released."""
        cls = type(node)
        cls.get_socket_renames = lambda self, saved: renames # pyright: ignore[reportAttributeAccessIssue]
        try: return node.update_node_group_mayor()
        finally: del cls.get_socket_renames # pyright: ignore[reportAttributeAccessIssue]


    def test_mayor_update_follows_renames(self):
        LS = BeamUVAnimation.Sockets
        renames = {"Scroll Speed": str(LS.MOTION_SPEED), "Scroll Factor": str(LS.MOTION_DIRECTION)}
        node = self.new(BeamUVAnimation)
        self.fake_old_mayor(node, {new: old for old, new in renames.items()})
        cast(bpy.types.NodeSocketMenu, node.inputs[LS.MOTION]).default_value = BeamUVAnimation.Motion.SCROLL
        cast(bpy.types.NodeSocketFloat, node.inputs["Scroll Speed"]).default_value = 2.5
        direction = self.tree.nodes.new("ShaderNodeCombineXYZ")
        self.tree.links.new(direction.outputs[0], node.inputs["Scroll Factor"])
        uv_data = self.tree.nodes.new(BeamUVData.bl_idname)
        self.tree.links.new(node.outputs[LS.ANIMATION], uv_data.inputs[BeamUVData.Sockets.ANIMATION])

        self.assertEqual(self.update_with_renames(node, renames), [])

        self.assertFalse(node.is_node_group_outdated)
        self.assertEqual(cast(bpy.types.NodeSocketMenu, node.inputs[LS.MOTION]).default_value, BeamUVAnimation.Motion.SCROLL)
        self.assertAlmostEqual(cast(bpy.types.NodeSocketFloat, node.inputs[LS.MOTION_SPEED]).default_value, 2.5)
        self.assertEqual([link.from_node for link in node.inputs[LS.MOTION_DIRECTION].links], [direction])
        self.assertEqual([link.to_node for link in node.outputs[LS.ANIMATION].links], [uv_data])


    def test_mayor_update_operator(self):
        node = self.new(BeamBSDFCollision)
        self.fake_old_mayor(node, {"Color": "Tint"})
        cast(bpy.types.NodeSocketColor, node.inputs["Tint"]).default_value = (1, 0, 0, 1)

        with bpy.context.temp_override(node=node):
            self.assertEqual(bpy.ops.grille.update_beamng_node(), {'FINISHED'})

        # the identifier survives on the new socket, it must start at the group default, not the old value
        self.assertFalse(node.is_node_group_outdated)
        self.assertEqual(tuple(cast(bpy.types.NodeSocketColor, node.inputs["Color"]).default_value), (1, 0, 1, 1))


    def test_mayor_update_reports_lost(self):
        # removed with a changed value is reported, unchanged isn't
        node = self.new(BeamBSDFCollision)
        self.fake_old_mayor(node, {"Color": "Tint", "Display": "Show"})
        cast(bpy.types.NodeSocketColor, node.inputs["Tint"]).default_value = (1, 0, 0, 1)
        self.assertEqual(node.update_node_group_mayor(), ["Input 'Tint' removed"])
        self.assertTrue(cast(bpy.types.NodeSocketBool, node.inputs["Display"]).default_value)


    def test_mayor_update_renamed_outputs(self):
        # outputs follow renames too, post_init runs after restoring so the type picks the visible ones
        LS = BeamImageTex.Sockets
        renames = {"Old RGBA": str(LS.COLOR_RGBA), "Old RGB": str(LS.COLOR_RGB)}
        node = cast(BeamImageTex, self.new(BeamImageTex))
        node.image_type = ImageType.NORMAL
        self.fake_old_mayor(node, {new: old for old, new in renames.items()})
        bsdf = self.new(BeamBDSF10Basic)
        self.tree.links.new(node.outputs["Old RGBA"], bsdf.inputs[BeamBDSF10Basic.Sockets.COLOR_MAP])

        self.assertEqual(self.update_with_renames(node, renames), [])

        self.assertTrue(node.outputs[LS.COLOR_RGBA].is_linked)
        self.assertEqual([s.name for s in node.outputs if not s.hide], [LS.COLOR_RGBA, LS.NORMAL])


    def test_image_tex_group_found_by_image(self):
        # group names don't identify the image, images get renamed and Blender 4.5 cuts names at 63 bytes
        image = bpy.data.images.new("tex_a", 4, 4)
        first = cast(BeamImageTex, self.new(BeamImageTex))
        first.image = image
        group = not_none(first.node_tree)
        image.name = "tex_renamed"
        group.name = f"{BaseShaderNode.get_node_group_name(first)}_tex_"

        second = cast(BeamImageTex, self.new(BeamImageTex))
        second.image = image
        third = cast(BeamImageTex, self.new(BeamImageTex))
        third.image = bpy.data.images.new("tex_b", 4, 4)

        self.assertEqual(second.node_tree, group)
        self.assertNotEqual(third.node_tree, group)


    def test_image_output_follows_link(self):
        LS = BeamImageTex.Sockets
        for node_type in (BeamImageTex, BeamImageTexConverter):
            with self.subTest(node_type.bl_label):
                node = cast(BeamImageTex, self.new(node_type))
                bsdf = self.tree.nodes.new("ShaderNodeBsdfPrincipled")
                cases = (("Roughness", LS.DATA), ("Normal", LS.NORMAL), ("Base Color", LS.COLOR_RGB))
                for target, expected in cases:
                    dragged = LS.COLOR_RGB if expected != LS.COLOR_RGB else LS.DATA
                    self.tree.links.new(node.outputs[dragged], bsdf.inputs[target])
                    # links only move after the tree update, the editor's link operator is still running inside it
                    self.assertTrue(node.outputs[dragged].is_linked)
                    apply_deferred_updates()
                    self.assertEqual(node.image_type, expected)
                    self.assertTrue(node.outputs[expected].is_linked)
                # every link sits on the output its target expects, unlinked other outputs are hidden
                self.assertEqual([s.name for s in node.outputs if not s.hide], [LS.COLOR_RGB, LS.NORMAL, LS.DATA])
                self.assertEqual(sum(len(not_none(s.links)) for s in node.outputs), 3)
                # unlinked outputs hide again
                for link in list(not_none(node.outputs[LS.NORMAL].links)): self.tree.links.remove(link)
                apply_deferred_updates()
                self.assertTrue(node.outputs[LS.NORMAL].hide)


    def test_image_output_none_keeps_links(self):
        LS = BeamImageTex.Sockets
        node = cast(BeamImageTex, self.new(BeamImageTex))
        node.image_type = ImageType.NONE
        bsdf = self.tree.nodes.new("ShaderNodeBsdfPrincipled")
        self.tree.links.new(node.outputs[LS.COLOR_RGB], bsdf.inputs["Roughness"])
        apply_deferred_updates()
        self.assertTrue(node.outputs[LS.COLOR_RGB].is_linked)
        self.assertEqual(node.image_type, ImageType.NONE)


    def test_paint_target_hides_fields(self):
        node = cast(BeamPaint, self.new(BeamPaint))
        def hidden(target: PaintTarget):
            node.paint_target = target
            return {name for name in (SocketName.Color, SocketName.Alpha, SocketName.Metallic, SocketName.ClearCoatRoughness)
                    if node.inputs[BeamPaint.input_name(3, name)].hide}
        self.assertEqual(hidden(PaintTarget.V10), {SocketName.Metallic, SocketName.ClearCoatRoughness})
        self.assertEqual(hidden(PaintTarget.V15), {SocketName.Alpha})
        self.assertEqual(hidden(PaintTarget.NONE), set())


    def test_paint_target_type_id(self):
        # the group is shared, every layer's type id comes from the node's hidden input
        node = cast(BeamPaint, self.new(BeamPaint))
        type_input = node.inputs[SocketName.TypeId]
        self.assertTrue(type_input.hide)
        for target, type_id in ((PaintTarget.NONE, PaintType.ANY), (PaintTarget.V10, PaintType.V10), (PaintTarget.V15, PaintType.V15)):
            node.paint_target = target
            self.assertEqual(type_input.default_value, type_id)  # pyright: ignore[reportAttributeAccessIssue]

        group = not_none(node.node_tree)
        group_input = next(n for n in group.nodes if isinstance(n, bpy.types.NodeGroupInput))
        links = not_none(group_input.outputs[SocketName.TypeId].links)
        self.assertEqual(len(links), BeamPaint.layer_count)
        for link in links:
            to_node = not_none(link.to_node)
            self.assertIsInstance(to_node, bpy.types.NodeCombineBundle)
            self.assertEqual(not_none(link.to_socket).name, SocketName.TypeId)
            self.assertIn(SocketName.Metallic, to_node.inputs)  # a paint layer, not the PAINT3 bundle


    def test_object_paint_attributes(self):
        # the attribute names are what users and future object properties set, keep them stable
        group = not_none(self.new(BeamObjectPaint).node_tree)
        names = {node.attribute_name for node in group.nodes if isinstance(node, bpy.types.ShaderNodeAttribute) and node.attribute_type == 'OBJECT'}
        expected = {attr.attribute_name(layer) for layer in (1, 2, 3) for attr in ObjectPaintAttribute}
        self.assertEqual(names, expected)
        self.assertIn("grille_beamng_cdae_paint1_color", names)


    def test_rgba_math_operations(self):
        # Internal node, only the operations the node groups use, others are allowed to throw
        node = cast(BeamRGBAMath, self.new(BeamRGBAMath))
        for operation in (Operation.MULTIPLY, Operation.HARD_LIGHT, Operation.OVERLAY):
            with self.subTest(operation):
                node.operation = operation.value
                self.build(node)


    def test_image_tex_with_image(self):
        node = cast(BeamImageTex, self.new(BeamImageTex))
        node.image = bpy.data.images.new("tex.png", 4, 4)
        self.build(node)
        self.assertIn("tex.png", not_none(node.node_tree).name)


    def test_bsdf15_validates_image_colorspace(self):
        node = self.new(BeamBSDF15)
        image_node = cast(bpy.types.ShaderNodeTexImage, self.tree.nodes.new("ShaderNodeTexImage"))
        image_node.image = image = bpy.data.images.new("albedo.png", 4, 4)
        self.tree.links.new(image_node.outputs["Color"], node.inputs[BeamBSDF15.Sockets.BASE_COLOR_MAP])

        not_none(image.colorspace_settings).name = "sRGB"
        node.update()
        self.assertEqual(node.runtime.messages, [f"- {BeamBSDF15.Sockets.BASE_COLOR_MAP.value}:", "Non-Color Expected"])

        not_none(image.colorspace_settings).name = "Non-Color"
        node.update()
        self.assertEqual(node.runtime.messages, [])



class DetailNormalTest(unittest.TestCase):
    """Renders the normal that comes out of BeamDetailNormal, on a flat and on a tilted plane."""

    BASE = (-0.4, 0.1)
    DETAIL = (0.2, 0.3)


    def setUp(self):
        self.scene = bpy.data.scenes.new("detail_normal")
        self.scene.render.engine = "CYCLES"
        self.scene.cycles.device = "CPU"
        self.scene.cycles.samples = 1
        self.scene.cycles.use_denoising = False
        self.scene.render.resolution_x = self.scene.render.resolution_y = 4
        self.scene.render.image_settings.file_format = "OPEN_EXR"
        self.scene.render.image_settings.color_depth = "32"
        self.scene.render.image_settings.exr_codec = "ZIP"
        self.scene.view_settings.view_transform = "Raw"

        mesh = bpy.data.meshes.new("plane")
        mesh.from_pydata([(-5, -5, 0), (5, -5, 0), (5, 5, 0), (-5, 5, 0)], [], [(0, 1, 2, 3)])
        for loop, uv in zip(mesh.uv_layers.new().data, ((0, 0), (1, 0), (1, 1), (0, 1))): loop.uv = uv
        self.plane = bpy.data.objects.new("plane", mesh)

        camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
        camera.location = (0, 0, 10)
        self.scene.camera = camera
        for obj in (self.plane, camera): self.scene.collection.objects.link(obj)

        self.bmat = bpy.data.materials.new("detail_normal")
        self.tree = not_none(self.bmat.node_tree)
        self.tree.nodes.clear()  # the default output would be rendered instead of ours
        mesh.materials.append(self.bmat)


    def tearDown(self):
        bpy.data.scenes.remove(self.scene)
        bpy.data.batch_remove([self.plane.data, self.bmat, *bpy.data.objects, *bpy.data.cameras, *bpy.data.node_groups, *bpy.data.images])


    def normal_map(self, slope: tuple[float, float]):
        """One coloured normal map, tilted by slope."""
        length = math.hypot(*slope, 1)
        node = self.tree.nodes.new("ShaderNodeNormalMap")
        x, y, z = (c / length * 0.5 + 0.5 for c in (*slope, 1))
        cast(bpy.types.NodeSocketColor, node.inputs["Color"]).default_value = (x, y, z, 1)
        return node.outputs["Normal"]


    def render(self, normal: bpy.types.NodeSocket) -> Vector:
        links, nodes = self.tree.links, self.tree.nodes
        # 0.25 n + 0.5, emission can't be negative
        encode = cast(bpy.types.ShaderNodeVectorMath, nodes.new("ShaderNodeVectorMath"))
        encode.operation = "MULTIPLY_ADD"
        cast(bpy.types.NodeSocketVector, encode.inputs[1]).default_value = (0.25, 0.25, 0.25)
        cast(bpy.types.NodeSocketVector, encode.inputs[2]).default_value = (0.5, 0.5, 0.5)
        emission, output = nodes.new("ShaderNodeEmission"), nodes.new("ShaderNodeOutputMaterial")
        links.new(normal, encode.inputs[0])
        links.new(encode.outputs[0], emission.inputs[0])
        links.new(emission.outputs[0], output.inputs[0])

        with tempfile.TemporaryDirectory() as folder:
            self.scene.render.filepath = os.path.join(folder, "normal.exr")
            bpy.ops.render.render(write_still=True, scene=self.scene.name)
            image = bpy.data.images.load(self.scene.render.filepath)
            pixel = list(image.pixels)[:3] # pyright: ignore
            bpy.data.images.remove(image)
        nodes.clear()
        return Vector([(c - 0.5) * 4 for c in pixel])


    def mixed(self, base: tuple[float, float] | None, detail: tuple[float, float] | None):
        node = self.tree.nodes.new(BeamDetailNormal.bl_idname)
        if base is not None: self.tree.links.new(self.normal_map(base), node.inputs["Base"])
        if detail is not None: self.tree.links.new(self.normal_map(detail), node.inputs["Detail"])
        return self.render(node.outputs["Normal"])


    def assertNormal(self, actual: Vector, expected: Vector):
        self.assertLess((actual - expected).length, 1e-3, f"{actual} is not {expected}")


    def test_detail_adds_to_base(self):
        for angle in (0, 40):
            self.plane.rotation_euler = (math.radians(angle), 0, 0)
            surface = self.render(self.normal_map((0, 0)))
            base = self.render(self.normal_map(self.BASE))
            detail = self.render(self.normal_map(self.DETAIL))

            cases = {
                "nothing": (None, None, surface),
                "base": (self.BASE, None, base),
                "base, flat detail": (self.BASE, (0, 0), base),
                "detail": (None, self.DETAIL, detail),
                "flat base, detail": ((0, 0), self.DETAIL, detail),
                "both": (self.BASE, self.DETAIL, base + detail - surface),
            }
            for name, (base_slope, detail_slope, expected) in cases.items():
                with self.subTest(name, angle=angle): self.assertNormal(self.mixed(base_slope, detail_slope), expected)
