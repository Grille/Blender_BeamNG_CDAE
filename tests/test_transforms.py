import io
import math
import unittest
import xml.etree.ElementTree as ET

import bpy
import numpy as np
from mathutils import Matrix, Vector

from grille_cdae.common import *
from grille_cdae.beamng.cdae.builder import CdeaBuilder, MeshDataEvalMode
from grille_cdae.beamng.cdae.builder_tree import CdaeTreeBuildMode
from grille_cdae.beamng.cdae.io import CdaeReader, CdaeWriter, DaeReader, DaeWriter
from grille_cdae.beamng.cdae.parser import CdaeParser
from grille_cdae.beamng.cdae.v31 import CdaeV31


VERTS = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 2.0, 0.0), (0.0, 0.0, 3.0)]
FACES = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]

TRANSFORMS = {
    "identity": Matrix(),
    "moved": Matrix.Translation((10, 20, 30)),
    "rotated": Matrix.Rotation(math.pi / 2, 4, 'X'),
    "moved and rotated": Matrix.Translation((10, 20, 30)) @ Matrix.Rotation(0.7, 4, Vector((1, 2, 3))),
}

# one triangle, rotated by 90 degrees around Z and moved by (10, 20, 30), row-major like in BeamNG's files
DAE_ROTATED = """<?xml version="1.0"?>
<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
  <asset><unit name="meter" meter="1"/><up_axis>Z_UP</up_axis></asset>
  <library_materials><material id="mat" name="mat"/></library_materials>
  <library_geometries><geometry id="geo" name="geo"><mesh>
    <source id="pos"><float_array id="pos_a" count="9">1 0 0 0 2 0 0 0 3</float_array>
      <technique_common><accessor source="#pos_a" count="3" stride="3"/></technique_common></source>
    <source id="nor"><float_array id="nor_a" count="3">0.6 0.8 0</float_array>
      <technique_common><accessor source="#nor_a" count="1" stride="3"/></technique_common></source>
    <vertices id="vtx"><input semantic="POSITION" source="#pos"/></vertices>
    <triangles material="mat" count="1">
      <input semantic="VERTEX" source="#vtx" offset="0"/><input semantic="NORMAL" source="#nor" offset="1"/>
      <p>0 0 1 0 2 0</p></triangles>
  </mesh></geometry></library_geometries>
  <library_visual_scenes><visual_scene id="Scene" name="Scene"><node id="box" name="box">
    <matrix sid="transform">0 -1 0 10 1 0 0 20 0 0 1 30 0 0 0 1</matrix>
    <instance_geometry url="#geo"><bind_material><technique_common>
      <instance_material symbol="mat" target="#mat"/></technique_common></bind_material></instance_geometry>
  </node></visual_scene></library_visual_scenes>
</COLLADA>"""



def world_verts(obj: bpy.types.Object):
    mesh = cast(bpy.types.Mesh, obj.data)
    return np.array([obj.matrix_world @ vert.co for vert in mesh.vertices])


def sort_rows(array: np.ndarray):
    return array[np.lexsort(array.round(2).T)]



class TransformTest(unittest.TestCase):
    """Checks transforms against the file formats, reading back what the addon wrote hides errors made by both sides."""

    def setUp(self): bpy.ops.wm.read_factory_settings(use_empty=True)


    def build(self, matrix: Matrix, animated: bool = False):
        mesh = bpy.data.meshes.new("box")
        mesh.from_pydata(VERTS, [], FACES)
        self.obj = bpy.data.objects.new("box", mesh)
        self.obj.matrix_world = matrix
        not_none(bpy.context.scene).collection.objects.link(self.obj)
        not_none(bpy.context.view_layer).update()

        builder = CdeaBuilder()
        builder.tree.build_mode = CdaeTreeBuildMode.BLENDER_HIERARCHY
        builder.mesh_builder.eval_mode = MeshDataEvalMode.Depsgraph
        builder.sampler.sample_keyframes_enabled = animated
        builder.tree.add_objects({self.obj})
        builder.build()
        return builder.cdae


    def write_dae(self, cdae: CdaeV31) -> str:
        stream = io.StringIO()
        DaeWriter.write_to_stream(cdae, stream) # pyright: ignore[reportArgumentType]
        return stream.getvalue()


    def read_dae(self, text: str) -> CdaeV31:
        return DaeReader.read_from_stream(io.BytesIO(text.encode())) # pyright: ignore[reportArgumentType]


    def test_dae_matrix_is_row_major(self):
        for name, matrix in TRANSFORMS.items():
            with self.subTest(name):
                self.setUp()
                root = ET.fromstring(self.write_dae(self.build(matrix)))
                text = not_none(not_none(root.find(".//{*}node/{*}matrix")).text)
                np.testing.assert_allclose(np.array(text.split(), float).reshape(4, 4), np.array(matrix), atol=1e-4)


    def test_dae_animation_is_row_major(self):
        matrix = TRANSFORMS["moved and rotated"]
        root = ET.fromstring(self.write_dae(self.build(matrix, animated=True)))
        arrays = root.findall(".//{*}library_animations//{*}float_array")
        output = next(array for array in arrays if not_none(array.get("id")).endswith("anim-output_array"))
        values = np.array(not_none(output.text).split(), float).reshape(-1, 4, 4)
        for value in values: np.testing.assert_allclose(value, np.array(matrix), atol=1e-4)


    def test_read_dae(self):
        cdae = self.read_dae(DAE_ROTATED)
        np.testing.assert_allclose(cdae.defaultTranslations.unpack_list()[0], (10, 20, 30), atol=1e-5)
        # BeamNG stores (x, y, z, -w)
        half = math.sqrt(0.5)
        np.testing.assert_allclose(cdae.defaultRotations.unpack_list()[0], (0, 0, half, -half), atol=1e-4)
        # BeamNG keeps positions and normals as they are
        mesh = cdae.meshes[0]
        np.testing.assert_allclose(mesh.verts.to_array().reshape(-1, 3), [(1, 0, 0), (0, 2, 0), (0, 0, 3)], atol=1e-6)
        np.testing.assert_allclose(mesh.norms.to_array().reshape(-1, 3), [(0.6, 0.8, 0)] * 3, atol=1e-6)


    def test_import_dae_into_blender(self):
        CdaeParser().parse(self.read_dae(DAE_ROTATED))
        not_none(bpy.context.view_layer).update()
        obj = next(obj for obj in bpy.data.objects if obj.type == 'MESH')
        expected = np.array([(10, 21, 30), (8, 20, 30), (10, 20, 33)], float)
        np.testing.assert_allclose(sort_rows(world_verts(obj)), sort_rows(expected), atol=1e-3)
        mesh = cast(bpy.types.Mesh, obj.data)
        for normal in mesh.corner_normals: np.testing.assert_allclose(normal.vector, (0.6, 0.8, 0), atol=1e-3)


    def test_export_import_keeps_world_positions(self):
        for name, matrix in TRANSFORMS.items():
            for format in ("dae", "cdae"):
                with self.subTest(name, format=format):
                    self.setUp()
                    cdae = self.build(matrix)
                    expected = sort_rows(world_verts(self.obj))
                    if format == "dae":
                        read = self.read_dae(self.write_dae(cdae))
                    else:
                        stream = io.BytesIO()
                        CdaeWriter.write_to_stream(cdae, stream, False) # pyright: ignore[reportArgumentType]
                        stream.seek(0)
                        read = CdaeReader.read_from_stream(stream) # pyright: ignore[reportArgumentType]

                    CdaeParser().parse(read)
                    not_none(bpy.context.view_layer).update()
                    imported = [obj for obj in bpy.data.objects if obj.type == 'MESH' and obj != self.obj]
                    self.assertEqual(len(imported), 1)
                    np.testing.assert_allclose(sort_rows(world_verts(imported[0])), expected, atol=1e-2)
