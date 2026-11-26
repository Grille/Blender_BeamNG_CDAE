"""
Upgrade of node trees made with the released 0.10 addon (tag v10b5.1).

0.10 node ids live on with different interfaces, and some 0.10 nodes are gone, so these trees can't be updated node by
node. Instead the tree is read the way the 0.10 export did, which gives exactly the materials.json 0.10 wrote, and that
is imported with the current nodes. Port of 0.10's material_builder.py / material_builder_nw.py, keep it faithful (also
its quirks), tests/data/v0_10.materials.json holds what 0.10 exported for tests/data/v0_10.blend.
"""

from __future__ import annotations

import json

from grille_cdae.common import *
from grille_cdae.enums import *

from ...blender.material_properties import GROUNDMODELS, GROUNDMODEL_CUSTOM
from ...blender.node_walker import NodeWalker
from ...blender.shader_nodes import NODE_GROUP_VERSION_MAYOR_KEY, SHADER_NODE_PREFIX
from .material import Material
from .material_parser import MaterialParser



class V010Node(StrEnum):
    """0.10 shader nodes, by bl_idname without the prefix."""
    FACTOR_COLOR = "FactorColor"
    FACTOR_FLOAT = "FactorFloat"
    DETAIL_UV_SCALE = "DetailUVSCale"
    DETAIL_COLOR = "DetailColor"
    DETAIL_NORMAL = "DetailNormal"
    BSDF_COLLISION = "BSDFCollision"
    BSDF10 = "BSDF10Basic"
    BSDF15 = "BSDF"
    STAGE_MIX = "StageMix"
    MATERIAL = "Material"


# removed nodes load as NodeUndefined without their idname, their sockets are kept
_REMOVED_NODE_SOCKETS: dict[V010Node, tuple[tuple[str, ...], tuple[str, ...]]] = {
    V010Node.DETAIL_COLOR: (("Strength", "Base", "Detail"), ("Color",)),
    V010Node.DETAIL_UV_SCALE: (("UV", "Scale U", "Scale V"), ("UV",)),
}

_UNDEFINED_NODE = "NodeUndefined"
_GROUND_TYPE_SELECT_KEY = f"{PropertyInfo.PREFIX}groundtype_select"  # enum index, same items as now, unset was ASPHALT
_GROUND_TYPE_CUSTOM_KEY = f"{PropertyInfo.PREFIX}groundtype"  # renamed to groundtype_custom
_UV1_HINT = "1"  # the 0.10 export's fixed hint, a uv map with "1" in its name is uv 1

# 0.10 BNG Material sockets
_CLIP = "Alpha Clip"
_CLIP_T = "Alpha Clip Threshold"
_BLEND = "Alpha Blend"
_DOUBLE_SIDED = "Double Sided"
_INVERT_BACKFACE_NORMALS = "Invert Backface Normals"
_SHADOWS = "Cast Shadows"



def v0_10_node_kind(node: bpy.types.Node) -> V010Node | None:
    """The 0.10 node this is, None for current and Blender nodes."""
    if node.bl_idname == _UNDEFINED_NODE:
        sockets = (tuple(s.name for s in node.inputs), tuple(s.name for s in node.outputs))
        return next((kind for kind, names in _REMOVED_NODE_SOCKETS.items() if names == sockets), None)
    if not node.bl_idname.startswith(SHADER_NODE_PREFIX): return None
    # 0.10 groups have no version, current ones always do
    tree = getattr(node, "node_tree", None)
    if not isinstance(tree, bpy.types.NodeTree) or NODE_GROUP_VERSION_MAYOR_KEY in tree: return None
    name = node.bl_idname[len(SHADER_NODE_PREFIX):]
    return V010Node(name) if name in V010Node else None


def _iter_nodes(tree: bpy.types.NodeTree, seen: set[int]) -> Iterator[bpy.types.Node]:
    """Nodes of the tree and of the node groups in it, the 0.10 export followed links into groups."""
    if tree.as_pointer() in seen: return
    seen.add(tree.as_pointer())
    for node in tree.nodes:
        yield node
        if isinstance(node, bpy.types.ShaderNodeGroup) and node.node_tree is not None:
            yield from _iter_nodes(node.node_tree, seen)


def is_v0_10_material(bmat: bpy.types.Material) -> bool:
    if bmat.node_tree is None: return False
    return any(v0_10_node_kind(node) is not None for node in _iter_nodes(bmat.node_tree, set()))


def iter_v0_10_materials() -> Iterator[bpy.types.Material]:
    """Upgradable materials, linked ones can't be changed."""
    for bmat in bpy.data.materials:
        if bmat.library is None and not bmat.is_grease_pencil and is_v0_10_material(bmat): yield bmat


def _legacy_ground_type(bmat: bpy.types.Material) -> str:
    # registered properties are system properties since Blender 5.0, custom properties before
    get_system = getattr(bmat, "bl_system_properties_get", None)
    props: Any = get_system() if get_system is not None else bmat
    def get(key: str, default: object) -> Any: return default if props is None else props.get(key, default)
    index = get(_GROUND_TYPE_SELECT_KEY, 0)
    value = GROUNDMODELS[index] if isinstance(index, int) and 0 <= index < len(GROUNDMODELS) else GROUNDMODELS[0]
    return str(get(_GROUND_TYPE_CUSTOM_KEY, "")) if value == GROUNDMODEL_CUSTOM else value



# 0.10 material.py: flat json keys, prefix + key, None removes

class _Keys:
    def __init__(self, data: SDict, prefix: str = ""):
        self.data = data
        self.prefix = prefix

    def get(self, key: str) -> Any:
        return self.data.get(f"{self.prefix}{key}")

    def set(self, key: str, value: object):
        if value is None: self.data.pop(f"{self.prefix}{key}", None)
        else: self.data[f"{self.prefix}{key}"] = value



class _Socket(_Keys):
    @property
    def factor(self) -> Any: return self.get("Factor")
    @factor.setter
    def factor(self, value: object): self.set("Factor", value)
    @property
    def map(self) -> Any: return self.get("Map")
    @map.setter
    def map(self, value: object): self.set("Map", value)
    @property
    def strength(self) -> Any: return self.get("MapStrength")
    @strength.setter
    def strength(self, value: object): self.set("MapStrength", value)
    @property
    def use_uv(self) -> Any: return self.get("MapUseUV")
    @use_uv.setter
    def use_uv(self, value: object): self.set("MapUseUV", value)
    @property
    def scale(self) -> Any: return self.get("Scale")
    @scale.setter
    def scale(self, value: object): self.set("Scale", value)



class _Stage(_Keys):
    def __init__(self, data: SDict):
        super().__init__(data)
        self.color = _Socket(data, "baseColor")
        self.detail = _Socket(data, "detail")
        self.metallic = _Socket(data, "metallic")
        self.normal = _Socket(data, "normal")
        self.detail_normal = _Socket(data, "detailNormal")
        self.roughness = _Socket(data, "roughness")
        self.opacity = _Socket(data, "opacity")
        self.ambient_occlusion = _Socket(data, "ambientOcclusion")
        self.palette = _Socket(data, "colorPalette")
        self.emissive = _Socket(data, "emissive")
        self.clear_coat = _Socket(data, "clearCoat")
        self.clear_coat_roughness = _Socket(data, "clearCoatRoughness")

    def move(self, src: str, dst: str):
        value = self.data.pop(src, None)
        if value is not None: self.data[dst] = value



@dataclass
class _SocketInfo:
    exists: bool = False
    connected: bool = False
    image: bpy.types.Image | None = None
    layer: str | None = None
    color: Color4F | None = None
    enabled_vc: bool = False
    enabled_ic: bool = False
    factor: float | None = None
    strength: float | None = None
    scale: tuple[float, float] | None = None
    child: _SocketInfo | None = None



@dataclass
class _Settings:
    color_enabled: bool
    factor_enabled: bool
    map_enabled: bool = True
    color_is_vec3: bool = False

_COLOR4 = _Settings(True, False)
_COLOR3 = _Settings(True, False, color_is_vec3=True)
_FLOAT = _Settings(False, True)
_MAP_ONLY = _Settings(False, False)



class _Walker(NodeWalker):
    """0.10 material_builder_nw.py, on the current walker (which also passes reroutes and skips muted links)."""

    def __init__(self, node: bpy.types.Node | None = None, stack: list[bpy.types.ShaderNodeGroup] | None = None, issues: list[str] | None = None):
        super().__init__(node, stack)
        self.issues: list[str] = [] if issues is None else issues


    def fork(self, input_key: Any = None):
        walk = _Walker(self.current, self.group_stack, self.issues)
        if input_key is not None: walk.follow(input_key)
        return walk


    def is_kind(self, kind: V010Node | str) -> bool:
        node = not_none(self.current)
        if isinstance(kind, V010Node): return v0_10_node_kind(node) == kind
        return node.bl_idname == kind


    def _value(self, input_key: Any, idname: str) -> Any:
        # 0.10: a linked input only has a value through a Value / RGB node
        input = self.get_input(input_key, throw=False)
        if input is None: return None
        stack = list(self.group_stack) if input.is_linked else self.group_stack
        try:
            node = self.get_node(input, throw=False)
            if node is None:
                return self.last_socket_value if self.last_socket_value is not None else butils.get_default_value(input)
            return butils.get_default_value(node.outputs[0]) if node.bl_idname == idname else None
        finally:
            self.group_stack = stack


    def get_float_value(self, input_key: Any) -> float | None:
        try: return float(self._value(input_key, NodeName.Value))
        except Exception: return None


    def get_bool_value(self, input_key: Any) -> bool | None:
        try: return bool(self._value(input_key, NodeName.Value))
        except Exception: return None


    def get_color_value(self, input_key: Any) -> Color4F | None:
        try:
            # 0.10's Color4F filled missing components with 0
            values = [float(v) for v in self._value(input_key, NodeName.RGB)][:4]
            return Color4F(*(values + [0.0] * (4 - len(values))))
        except Exception: return None


    def parse_socket_tree(self, socket: _SocketInfo):
        # one pass in this order, each step continues from the node the previous one reached

        if self.is_kind(V010Node.FACTOR_FLOAT):
            socket.factor = self.get_float_value("Factor")
            self.follow("Texture Map")

        if self.is_kind(V010Node.FACTOR_COLOR):
            socket.enabled_vc = self.is_linked(SocketName.VertexColor)
            socket.enabled_ic = self.is_linked(SocketName.InstanceColor)
            socket.color = self.get_color_value("Factor")
            self.follow("Texture Map")

        if self.is_kind(NodeName.Mix):
            socket.color = self.get_color_value(7)
            self.follow(6)

        if self.is_kind(NodeName.VectorMath):
            socket.color = self.get_color_value(1)
            self.follow(0)

        if self.is_kind(NodeName.Math):
            socket.factor = self.get_float_value(1)
            self.follow(0)

        if self.is_kind(V010Node.DETAIL_COLOR):
            child = _SocketInfo()
            child.strength = self.get_float_value("Strength")
            self.get_socket("Detail", child)
            socket.child = child
            self.follow("Base")

        if self.is_kind(V010Node.DETAIL_NORMAL):
            child = _SocketInfo()
            self.get_socket("Detail", child)
            socket.child = child
            self.follow("Base")

        if self.is_kind(NodeName.NormalMap):
            socket.strength = self.get_float_value("Strength")
            self.follow("Color")

        if self.is_kind(NodeName.TexImage):
            socket.image = self.get_image()
            if not self.try_follow("Vector"): return

        if self.is_kind(V010Node.DETAIL_UV_SCALE):
            u, v = self.get_float_value("Scale U"), self.get_float_value("Scale V")
            # 0.10 wrote null for a linked scale
            if u is None or v is None: self.issues.append(f"[{not_none(self.current).name}] Linked UV scale, ignored.")
            else: socket.scale = (u, v)
            self.follow("UV")

        if self.is_kind(NodeName.VectorMath):
            scale = self.get_default_value(1)
            socket.scale = (scale[0], scale[1])
            self.follow(0)

        if self.is_kind(NodeName.UVMap):
            socket.layer = cast(bpy.types.ShaderNodeUVMap, self.current).uv_map


    def get_socket(self, input_key: str | int, socket: _SocketInfo | None = None) -> _SocketInfo:
        if socket is None: socket = _SocketInfo()
        try:
            input = self.get_input(input_key, False)
            if input is not None:
                socket.exists = True
                socket.color = self.get_color_value(input)
                socket.factor = self.get_float_value(input)
                ctx = self.fork()
                if ctx.try_follow(input_key):
                    socket.connected = True
                    ctx.parse_socket_tree(socket)
        # 0.10 printed these and kept what it had read so far
        except Exception as e:
            self.issues.append(f"[{not_none(self.current).name}] {input_key}: {e}")
        return socket


    def get_any_socket(self, keys: str | list[str]) -> _SocketInfo:
        if not isinstance(keys, list): return self.get_socket(keys)
        socket = _SocketInfo()
        for key in keys:
            socket = self.get_socket(key)
            if socket.exists: return socket
        return socket


    def version_hint(self) -> float:
        if self.is_kind(V010Node.BSDF10): return 1.0
        if self.is_kind(V010Node.BSDF15) or self.is_kind(V010Node.STAGE_MIX): return 1.5
        return 0.0


    def reflect_hint(self) -> bool | None:
        if self.is_kind(V010Node.BSDF10): return self.get_bool_value(SocketName.ReflectionEnabled)
        return self.is_kind(V010Node.BSDF15)


    def parse_stages(self, stages: list[_Walker] | None = None) -> list[_Walker]:
        if stages is None: stages = []
        if self.is_kind(V010Node.STAGE_MIX):
            context = self.fork("Overlay")
            self.follow("Base")
            self.parse_stages(stages)
            context.parse_stages(stages)
        else:
            stages.append(self)
        return stages


    def parse_settings(self, mat: _Keys):
        if not self.is_kind(V010Node.MATERIAL): return

        def flag(name: str): return not_none(self.get_float_value(name)) > 0.5
        alpha_blend = flag(_BLEND)
        double_sided = flag(_DOUBLE_SIDED)

        mat.set("alphaTest", flag(_CLIP))
        mat.set("alphaRef", int(not_none(self.get_float_value(_CLIP_T)) * 255))
        mat.set("translucent", alpha_blend)
        mat.set("translucentBlendOp", "PreMulAlpha" if alpha_blend else None)
        mat.set("doubleSided", double_sided)
        mat.set("invertBackFaceNormals", double_sided and flag(_INVERT_BACKFACE_NORMALS))
        mat.set("castShadows", flag(_SHADOWS))

        self.try_follow(SocketName.Shader)



class V010MaterialReader:
    """0.10 material_builder.py: the materials.json entry 0.10 exported for a material."""

    def __init__(self):
        self.issues: list[str] = []


    def read(self, bmat: bpy.types.Material) -> SDict:
        data: SDict = {"Stages": [{}, {}, {}, {}]}
        mat = _Keys(data)
        mat.set("name", bmat.name)
        mat.set("mapTo", bmat.name)
        mat.set("class", "Material")
        mat.set("groundType", _legacy_ground_type(bmat))

        if bmat.node_tree is not None:
            walker = _Walker(issues=self.issues)
            if not walker.find_material_output(bmat.node_tree.nodes):
                raise V010UpgradeError("No active Material Output node.")
            if not walker.try_follow(SocketName.Surface):
                raise V010UpgradeError("Nothing linked to Material Output > Surface.")
            self._parse_tree(walker, mat)

        if not mat.get("version"): mat.set("version", 1.5)
        # 0.10 wrote this through json, tuples become lists
        return json.loads(json.dumps(data))


    def _parse_tree(self, ctx: _Walker, mat: _Keys):
        stages = [_Stage(stage) for stage in mat.data["Stages"]]

        if ctx.is_kind(V010Node.BSDF_COLLISION):
            mat.set("version", 1.0)
            stages[0].color.factor = [1, 0, 1, 0]
            mat.set("alphaTest", True)
            mat.set("alphaRef", 255)
            mat.set("castShadows", False)
            return

        ctx.parse_settings(mat)
        if ctx.current is None:
            raise V010UpgradeError("Nothing linked to BNG Material > Shader.")

        infos = ctx.parse_stages()
        if len(infos) > len(stages):
            raise V010UpgradeError(f"{len(infos)} stages, BeamNG supports at most {len(stages)}.")
        mat.set("activeLayers", len(infos))
        for stage, info in zip(stages, infos):
            self._parse_stage(stage, info, mat)


    def _parse_socket(self, socket: _Socket, src: _SocketInfo, settings: _Settings):
        if settings.color_enabled and src.color is not None:
            socket.factor = tuple(src.color.srgb[:3]) if settings.color_is_vec3 else tuple(src.color.srgb)
        if settings.factor_enabled and src.factor is not None:
            socket.factor = src.factor
        if src.strength is not None:
            socket.strength = src.strength
        if settings.map_enabled and src.image is not None:
            socket.map = src.image.name
        if socket.map is not None and socket.factor is None:
            socket.factor = 1.0
        if src.scale is not None:
            socket.scale = [src.scale[0], src.scale[1]]
        if src.layer is not None:
            socket.use_uv = 1 if _UV1_HINT.lower() in src.layer.lower() else 0


    def _parse_stage(self, stage: _Stage, ctx: _Walker, mat: _Keys):

        stage.set("useAnisotropic", True)
        mat.set("version", ctx.version_hint())
        mat.set("dynamicCubemap", ctx.reflect_hint())

        def parse(socket: _Socket, socket_name: str | list[str], settings: _Settings, detail: _Socket | None = None):
            info = ctx.get_any_socket(socket_name)
            self._parse_socket(socket, info, settings)
            if detail is not None and info.child is not None:
                self._parse_socket(detail, info.child, _MAP_ONLY)
            return info

        stage.color.factor = (1, 1, 1, 1)

        info = parse(stage.color, [SocketName.ColorHDR, SocketName.Color, SocketName.BaseColor], _COLOR4, stage.detail)
        stage.move("baseColorMapUseUV", "diffuseMapUseUV")
        stage.move("detailMapStrength", "detailBaseColorMapStrength")
        stage.set("vertColor", info.enabled_vc)
        stage.set("instanceDiffuse", info.enabled_ic)

        base_alpha = ctx.get_socket(SocketName.BaseAlpha)
        if base_alpha.factor is not None:
            stage.color.factor = tuple(stage.color.factor[:3]) + (base_alpha.factor,)

        parse(stage.metallic, SocketName.Metallic, _FLOAT)
        parse(stage.roughness, SocketName.Roughness, _FLOAT)
        parse(stage.normal, SocketName.Normal, _MAP_ONLY, stage.detail_normal)
        stage.move("detailNormalScale", "detailScale")
        stage.move("detailNormalMapUseUV", "normalDetailMapUseUV")
        parse(stage.opacity, SocketName.Alpha, _FLOAT)
        parse(stage.ambient_occlusion, SocketName.AmbientOcclusion, _FLOAT)
        parse(stage.palette, SocketName.Palette, _MAP_ONLY)
        info = parse(stage.emissive, SocketName.Emissive, _COLOR3)
        stage.set("vertColorEmissive", info.enabled_vc)
        stage.set("instanceEmissive", info.enabled_ic)
        parse(stage.clear_coat, SocketName.ClearCoat, _FLOAT)
        parse(stage.clear_coat_roughness, SocketName.ClearCoatRoughness, _FLOAT)



class V010UpgradeError(Exception):
    """The 0.10 tree can't be read, the material is left as it is."""



def upgrade_v0_10_material(bmat: bpy.types.Material, parser: MaterialParser | None = None) -> list[str]:
    """Rebuilds a 0.10 material with the current nodes, from what 0.10 exported for it. Returns the issues."""
    reader = V010MaterialReader()
    data = reader.read(bmat)
    parser = MaterialParser() if parser is None else parser
    parser.parse_to_bmat(Material(data), bmat)
    return [f"[{bmat.name}] {issue}" for issue in reader.issues] + parser.issues
