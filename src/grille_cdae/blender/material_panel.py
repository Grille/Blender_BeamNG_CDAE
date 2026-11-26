from grille_cdae.common import *

from .material_properties import *
from .material_operators import *



class MaterialPanel(basetypes.Panel):

    bl_label = "BeamNG CDAE"
    bl_idname = "MATERIAL_PT_beamng_cdae_matpanel"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "material"


    @classmethod
    def poll(cls, context: bpy.types.Context):
        return context.material is not None


    def draw(self, context: bpy.types.Context):
        assert self.layout is not None

        layout = self.layout

        layout.use_property_split = True
        layout.use_property_decorate = True

        mat = context.material
        assert mat is not None

        if is_v0_10_material(mat):
            box = layout.box()
            box.alert = True
            box.label(text="Made with addon version 0.10", icon="ERROR")
            row = box.row()
            args: Any = row.operator(OT_UpgradeV010Material.bl_idname, text="Upgrade")
            args.material = mat.name
            others = sum(1 for _ in iter_v0_10_materials())
            if others > 1:
                args = row.operator(OT_UpgradeV010Material.bl_idname, text=f"Upgrade All ({others})")
                args.all = True

        gts = MaterialProperties.groundtype_select[mat]
        layout.prop(mat, MaterialProperties.groundtype_select.key)
        if gts == GROUNDMODEL_CUSTOM:
            layout.prop(mat, MaterialProperties.groundtype_custom.key)
            layout.separator()

        row = layout.row()
        args = row.operator(OT_CreateBeamNgMaterial.bl_idname, text="Setup V1.0")
        args.version = 1.0
        args = row.operator(OT_CreateBeamNgMaterial.bl_idname, text="Setup V1.5")
        args.version = 1.5