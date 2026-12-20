import io
import unittest

import bpy
import numpy as np

from grille_cdae.common import *
from grille_cdae.beamng.cdae.io import DaeReader
from grille_cdae.beamng.cdae.parser import CdaeParser
from grille_cdae.beamng.cdae.v31 import CdaeV31


POSITIONS = [(1.0, 0.0, 0.0), (0.0, 2.0, 0.0), (0.0, 0.0, 3.0)]
UVS0 = [(0.1, 0.2), (0.3, 0.4), (0.5, 0.6)]
UVS1 = [(0.7, 0.1), (0.8, 0.3), (0.9, 0.2)]



def make_source(id: str, rows: Sequence[Sequence[float]]):
    stride = len(rows[0])
    values = " ".join(str(value) for row in rows for value in row)
    return f"""<source id="{id}"><float_array id="{id}_a" count="{len(rows) * stride}">{values}</float_array>
      <technique_common><accessor source="#{id}_a" count="{len(rows)}" stride="{stride}"/></technique_common></source>"""


def make_dae(colors: Sequence[Sequence[float]] | None = None, has_material: bool = True, has_binding: bool = True) -> str:
    """One triangle, laid out like in BeamNG's files."""
    color_source = make_source("col", colors) if colors else ""
    color_input = '<input semantic="COLOR" source="#col" offset="0"/>' if colors else ""
    material = 'material="mat"' if has_material else ""
    binding = """<bind_material><technique_common><instance_material symbol="mat" target="#mat"/></technique_common></bind_material>""" if has_binding else ""
    return f"""<?xml version="1.0"?>
<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
  <asset><unit name="meter" meter="1"/><up_axis>Z_UP</up_axis></asset>
  <library_materials><material id="mat" name="some_material"/></library_materials>
  <library_geometries><geometry id="geo" name="geo"><mesh>
    {make_source("pos", POSITIONS)}{make_source("nor", [(0.0, 0.0, 1.0)] * 3)}{make_source("uv0", UVS0)}{make_source("uv1", UVS1)}{color_source}
    <vertices id="vtx"><input semantic="POSITION" source="#pos"/></vertices>
    <triangles {material} count="1">
      <input semantic="VERTEX" source="#vtx" offset="0"/><input semantic="NORMAL" source="#nor" offset="0"/>
      <input semantic="TEXCOORD" source="#uv0" offset="0" set="0"/><input semantic="TEXCOORD" source="#uv1" offset="0" set="1"/>{color_input}
      <p>0 1 2</p></triangles>
  </mesh></geometry></library_geometries>
  <library_visual_scenes><visual_scene id="Scene" name="Scene"><node id="box" name="box">
    <instance_geometry url="#geo">{binding}</instance_geometry>
  </node></visual_scene></library_visual_scenes>
</COLLADA>"""


def read_dae(text: str) -> CdaeV31:
    return DaeReader.read_from_stream(io.BytesIO(text.encode())) # pyright: ignore[reportArgumentType]


def import_mesh(cdae: CdaeV31) -> bpy.types.Mesh:
    CdaeParser().parse(cdae)
    objects = [obj for obj in bpy.data.objects if obj.type == 'MESH']
    assert len(objects) == 1
    return cast(bpy.types.Mesh, objects[0].data)


def uvs_by_position(mesh: bpy.types.Mesh, layer: str) -> list[tuple[float, float]]:
    """UVs in the order of POSITIONS"""
    uvs = cast(bpy.types.MeshUVLoopLayer, mesh.uv_layers[layer]).uv
    result = {tuple(mesh.vertices[loop.vertex_index].co): tuple(uvs[loop.index].vector) for loop in mesh.loops}
    return [result[position] for position in POSITIONS]



class MeshDataTest(unittest.TestCase):

    def setUp(self): bpy.ops.wm.read_factory_settings(use_empty=True)


    def test_dae_uvs(self):
        cdae = read_dae(make_dae())
        # BeamNG flips V when it converts dae to cdae
        np.testing.assert_allclose(cdae.meshes[0].tverts0.to_array().reshape(-1, 2), [(u, 1 - v) for u, v in UVS0], atol=1e-6)
        np.testing.assert_allclose(cdae.meshes[0].tverts1.to_array().reshape(-1, 2), [(u, 1 - v) for u, v in UVS1], atol=1e-6)
        # dae and Blender both have V pointing up
        np.testing.assert_allclose(uvs_by_position(import_mesh(cdae), "UV0"), UVS0, atol=1e-6)


    def test_second_uv_layer(self):
        mesh = import_mesh(read_dae(make_dae()))
        np.testing.assert_allclose(uvs_by_position(mesh, "UV1"), UVS1, atol=1e-6)


    def test_dae_colors_without_alpha(self):
        rgb = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
        for colors in (rgb, [(*color, 0.0) for color in rgb]):
            with self.subTest(channels=len(colors[0])):
                cdae = read_dae(make_dae(colors))
                expected = [(*color, 1.0)[:4] if len(color) == 3 else color for color in colors]
                np.testing.assert_allclose(cdae.meshes[0].get_vec4f_colors().reshape(-1, 4), expected, atol=1e-2)


    def test_dae_without_material(self):
        NO_MATERIAL = CdaeV31.Mesh.DrawRegion.InfoMask.NO_MATERIAL
        for has_material, has_binding in ((True, True), (True, False), (False, False)):
            with self.subTest(has_material=has_material, has_binding=has_binding):
                self.setUp()
                cdae = read_dae(make_dae(has_material=has_material, has_binding=has_binding))
                region = cdae.meshes[0].unpack_regions()[0]
                self.assertEqual(bool(region.raw_info & NO_MATERIAL), not has_material)

                mesh = import_mesh(cdae)
                material = mesh.materials[mesh.polygons[0].material_index]
                self.assertEqual(material.name if material else None, "some_material" if has_material else None)
