"""
Writes the 0.10 upgrade fixtures with the released 0.10 addon (tag v10b5.1):
  v0_10.blend           materials built from 0.10 nodes, the way 0.10 users built them, and billboard objects
  v0_10.materials.json  what 0.10 exported for each of them (material name -> json)

Run from the repo root, the factory startup keeps the installed addon out:
  & $blender -b --factory-startup --python tests/data/make_v0_10.py
"""

import bpy, importlib, json, os, subprocess, sys, tempfile, types, zipfile

TAG = "v10b5.1"
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(REPO, "tests", "data")
P = "ShaderNodeCustom.grille_beamng_cdae_"


def load_v010():
    temp = tempfile.mkdtemp()
    archive = os.path.join(temp, "v010.zip")
    subprocess.check_call(["git", "-C", REPO, "archive", "--format=zip", "-o", archive, TAG])
    with zipfile.ZipFile(archive) as zf: zf.extractall(os.path.join(temp, "v010"))
    sys.path[:0] = [temp, os.path.join(REPO, "modules")]
    # 0.10 pip installs missing packages on import, only the cdae io needs them
    for name in ("msgpack", "zstandard"):
        try: importlib.import_module(name)
        except ImportError: sys.modules[name] = types.ModuleType(name)
    addon = importlib.import_module("v010")
    addon.register()
    return importlib.import_module("v010.src.beamng.material.material_builder").MaterialBuilder


class Tree:
    def __init__(self, name: str):
        self.mat = bpy.data.materials.new(name)
        self.nodes = self.mat.node_tree.nodes
        self.links = self.mat.node_tree.links
        self.nodes.clear()
        self.output = self.nodes.new("ShaderNodeOutputMaterial")

    def new(self, idname: str, **inputs):
        node = self.nodes.new(idname if idname.startswith(("ShaderNode", "Node")) else P + idname)
        for key, value in inputs.items(): node.inputs[key.replace("_", " ")].default_value = value
        return node

    def link(self, a, a_socket, b, b_socket):
        self.links.new(a.outputs[a_socket], b.inputs[b_socket])

    def image(self, name: str, uv_map: str | None = None, scale: tuple[float, float] | None = None):
        tex = self.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.get(name) or bpy.data.images.new(name, 4, 4)
        if scale is not None:
            uv = self.new("DetailUVSCale", Scale_U=scale[0], Scale_V=scale[1])
            self.link(uv, 0, tex, "Vector")
            if uv_map is not None:
                uvmap = self.new("ShaderNodeUVMap")
                uvmap.uv_map = uv_map
                self.link(uvmap, 0, uv, "UV")
        elif uv_map is not None:
            uvmap = self.new("ShaderNodeUVMap")
            uvmap.uv_map = uv_map
            self.link(uvmap, 0, tex, "Vector")
        return tex

    def material(self, shader, **inputs):
        node = self.new("Material", **inputs)
        self.link(shader, 0, node, "Shader")
        self.link(shader, 1, node, "Alpha")
        self.link(node, 0, self.output, "Surface")
        return node


def build():
    # 1.5, factor nodes, normal map, material settings, ground type from the list
    t = Tree("v15_basic")
    bsdf = t.new("BSDF", Roughness=0.3, Alpha=0.9)
    color = t.new("FactorColor", Factor=(0.8, 0.5, 0.2, 1.0))
    t.link(t.image("base.png"), 0, color, "Texture Map")
    t.link(t.new("ShaderNodeVertexColor"), 0, color, "Vertex Color")
    t.link(color, 0, bsdf, "Base Color")
    metal = t.new("FactorFloat", Factor=0.7)
    t.link(t.image("metal.png"), 0, metal, "Texture Map")
    t.link(metal, 0, bsdf, "Metallic")
    normal = t.new("ShaderNodeNormalMap", Strength=0.8)
    t.link(t.image("normal.png"), 0, normal, "Color")
    t.link(normal, 0, bsdf, "Normal")
    t.material(bsdf, Alpha_Clip=True, Alpha_Clip_Threshold=0.4, Double_Sided=True, Invert_Backface_Normals=False, Cast_Shadows=False)
    t.mat.grille_beamng_cdae_groundtype_select = "METAL"

    # two stages, palette, emissive, clear coat, uv 1, alpha blend, custom ground type
    t = Tree("v15_stages")
    base = t.new("BSDF", Emissive=(0.2, 0.4, 0.6, 1.0), Clear_Coat=0.5, Clear_Coat_Roughness=0.2)
    t.link(t.image("palette.png"), 0, base, "Palette")
    overlay = t.new("BSDF", Metallic=1.0)
    t.link(t.image("ao.png", uv_map="UVMap1"), 0, overlay, "Ambient Occlusion")
    t.link(t.image("overlay.png"), 1, overlay, "Alpha")
    mix = t.new("StageMix")
    t.link(base, 0, mix, "Base")
    t.link(base, 1, mix, "Base.Alpha")
    t.link(overlay, 0, mix, "Overlay")
    t.link(overlay, 1, mix, "Overlay.Alpha")
    t.material(mix, Alpha_Blend=True)
    t.mat.grille_beamng_cdae_groundtype_select = "<Custom>"
    t.mat.grille_beamng_cdae_groundtype = "my_ground"

    # detail color and normal, detail uv scale on uv 1
    t = Tree("v15_detail")
    bsdf = t.new("BSDF")
    detail = t.new("DetailColor", Strength=0.6)
    t.link(t.image("base2.png"), 0, detail, "Base")
    t.link(t.image("detail.png", uv_map="UVMap1", scale=(4.0, 8.0)), 0, detail, "Detail")
    color = t.new("FactorColor", Factor=(1.0, 1.0, 1.0, 1.0))
    t.link(detail, 0, color, "Texture Map")
    t.link(color, 0, bsdf, "Base Color")
    dnormal = t.new("DetailNormal")
    base_n = t.new("ShaderNodeNormalMap", Strength=1.0)
    t.link(t.image("normal2.png"), 0, base_n, "Color")
    detail_n = t.new("ShaderNodeNormalMap", Strength=0.5)
    t.link(t.image("detail_normal.png", scale=(4.0, 8.0)), 0, detail_n, "Color")
    t.link(base_n, 0, dnormal, "Base")
    t.link(detail_n, 0, dnormal, "Detail")
    t.link(dnormal, 0, bsdf, "Normal")
    t.material(bsdf)

    # plain Blender nodes the 0.10 export understood: mix rgb, math, vector math uv scale
    t = Tree("v15_blender_nodes")
    bsdf = t.new("BSDF")
    mix = t.new("ShaderNodeMix")
    mix.data_type = 'RGBA'
    mix.blend_type = 'MULTIPLY'
    mix.inputs[7].default_value = (0.5, 0.6, 0.7, 1.0)
    tex = t.image("base3.png")
    scale = t.new("ShaderNodeVectorMath")
    scale.operation = 'MULTIPLY'
    scale.inputs[1].default_value = (2.0, 3.0, 1.0)
    t.link(t.new("ShaderNodeUVMap"), 0, scale, 0)
    t.link(scale, 0, tex, "Vector")
    t.links.new(tex.outputs[0], mix.inputs[6])
    t.links.new(mix.outputs[2], bsdf.inputs["Base Color"])
    math = t.new("ShaderNodeMath")
    math.operation = 'MULTIPLY'
    math.inputs[1].default_value = 0.25
    t.link(t.image("rough.png"), 0, math, 0)
    t.link(math, 0, bsdf, "Roughness")
    t.material(bsdf)

    # 1.0, instance color, base alpha, reflection
    t = Tree("v10_basic")
    bsdf = t.new("BSDF10Basic", Base_Alpha=0.5, Reflection_Enabled=True)
    color = t.new("FactorColor", Factor=(0.3, 0.6, 0.9, 1.0))
    t.link(t.image("diffuse.png"), 0, color, "Texture Map")
    t.link(t.new("ShaderNodeObjectInfo"), "Color", color, "Instance Color")
    t.link(color, 0, bsdf, "Base Color")
    t.material(bsdf)

    t = Tree("collision")
    t.link(t.new("BSDFCollision"), 0, t.output, "Surface")

    # not a 0.10 tree, the upgrade leaves it alone
    t = Tree("principled")
    t.link(t.new("ShaderNodeBsdfPrincipled"), 0, t.output, "Surface")


def build_objects():
    # billboard object properties, read back by the current addon
    def obj(name: str, role: str, mesh: bool, **props):
        o = bpy.data.objects.new(name, bpy.data.meshes.new(name) if mesh else None)
        bpy.context.scene.collection.objects.link(o)
        setattr(o, "grille_beamng_cdae_role", role)
        for key, value in props.items(): setattr(o, "grille_beamng_cdae_" + key, value)
    obj("billboard", "Billboard", True, lod_size=32, bb_flag0=True)
    obj("autobillboard", "AutoBillboard", False, lod_size=128, bb_dimension=256, bb_equator_steps=8)


def main():
    MaterialBuilder = load_v010()
    for o in list(bpy.data.objects): bpy.data.objects.remove(o)
    for m in list(bpy.data.materials): bpy.data.materials.remove(m)
    build()
    build_objects()

    exported = {}
    for bmat in bpy.data.materials:
        bmat.use_fake_user = True
        if bmat.name != "principled": exported[bmat.name] = MaterialBuilder().build_from_bmat(bmat).dict

    with open(os.path.join(OUT_DIR, "v0_10.materials.json"), "w", encoding="utf-8") as f:
        json.dump(exported, f, indent=2, sort_keys=True)
        f.write("\n")
    blend = os.path.join(OUT_DIR, "v0_10.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend, compress=True)
    if os.path.exists(blend + "1"): os.remove(blend + "1")  # blender's backup of the old fixture


main()
