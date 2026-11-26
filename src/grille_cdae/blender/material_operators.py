from grille_cdae.common import *

from ..beamng.material.material_parser import MaterialParser, MaterialVersion
from ..beamng.material.material_v0_10 import upgrade_v0_10_material, is_v0_10_material, iter_v0_10_materials
from .shader_nodes import UPGRADE_V0_10_OPERATOR



class OT_CreateBeamNgMaterial(basetypes.Operator):
    bl_idname = "grille.create_beamng_material"
    bl_label = "Create BeamNG Material"
    bl_description = "Save current settings as a preset"

    version: float

    def execute(self, context):
        parser = MaterialParser(MaterialVersion(self.version))
        parser.force_alpha_clip = True
        assert context.material is not None
        parser.convert_bmat(context.material)

        for issue in parser.issues: print(f"Material: {issue}")
        if parser.issues:
            self.report({'WARNING'}, f"{len(parser.issues)} material issue(s), see system console.")

        return {'FINISHED'}

annotate_properties(OT_CreateBeamNgMaterial,
    version = bpy.props.FloatProperty(name="version", default=1.0)
)



def _context_material(context: bpy.types.Context) -> bpy.types.Material | None:
    bmat = getattr(context, "material", None)
    if isinstance(bmat, bpy.types.Material): return bmat
    space_id = getattr(context.space_data, "id", None)
    return space_id if isinstance(space_id, bpy.types.Material) else None



class OT_UpgradeV010Material(basetypes.Operator):
    bl_idname = UPGRADE_V0_10_OPERATOR
    bl_label = "Upgrade 0.10 Material"
    bl_description = "Rebuild the material with the current nodes from what addon version 0.10 exported for it, the node layout and nodes 0.10 didn't export are lost"
    bl_options = {'REGISTER', 'UNDO'}

    material: str
    all: bool


    @classmethod
    def description(cls, context, properties) -> str:
        if getattr(properties, "all", False): return "Upgrade every material made with addon version 0.10 in this file. " + cls.bl_description
        return cls.bl_description


    def _targets(self, context: bpy.types.Context) -> list[bpy.types.Material]:
        if self.all: return list(iter_v0_10_materials())
        bmat = bpy.data.materials.get(self.material) if self.material else _context_material(context)
        return [bmat] if bmat is not None and bmat.library is None and is_v0_10_material(bmat) else []


    def execute(self, context):
        targets = self._targets(context)
        if not targets:
            self.report({'INFO'}, "No 0.10 material to upgrade.")
            return {'CANCELLED'}

        issues: list[str] = []
        failed: list[str] = []
        for bmat in targets:
            try:
                issues.extend(upgrade_v0_10_material(bmat))
            except Exception as e:
                failed.append(bmat.name)
                issues.append(f"[{bmat.name}] Not upgraded: {e}")

        for issue in issues: print(f"Material upgrade: {issue}")
        upgraded = len(targets) - len(failed)
        if failed:
            self.report({'WARNING'}, f"Upgraded {upgraded} of {len(targets)} material(s), failed: {', '.join(failed)}. See system console.")
        elif issues:
            self.report({'WARNING'}, f"Upgraded {upgraded} material(s), {len(issues)} issue(s), see system console.")
        else:
            self.report({'INFO'}, f"Upgraded {upgraded} material(s).")
        return {'FINISHED'}

annotate_properties(OT_UpgradeV010Material,
    material = bpy.props.StringProperty(name="Material", description="Empty for the context material", options={'SKIP_SAVE'}),
    all = bpy.props.BoolProperty(name="All", description="Every 0.10 material in the file", options={'SKIP_SAVE'}),
)



class MaterialOperators:

  @staticmethod
  def register():
      bpy.utils.register_class(OT_CreateBeamNgMaterial)
      bpy.utils.register_class(OT_UpgradeV010Material)


  @staticmethod
  def unregister():
      bpy.utils.unregister_class(OT_UpgradeV010Material)
      bpy.utils.unregister_class(OT_CreateBeamNgMaterial)
