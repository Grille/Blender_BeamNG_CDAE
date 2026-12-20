from grille_cdae.common import *

from .v31 import CdaeV31



class CdaeParser:

    class Scene:

        @dataclass
        class Node:
            info: CdaeV31.Node
            object: bpy.types.Object


        @dataclass
        class Object:
            info: CdaeV31.Object
            object: bpy.types.Object


        @dataclass
        class Mesh:
            info: CdaeV31.Mesh
            object: bpy.types.Object
            mesh: bpy.types.Mesh


        @dataclass
        class Material:
            info: CdaeV31.Material
            material: bpy.types.Material


        def __init__(self):
            self.nodes: list[CdaeParser.Scene.Node] = []
            self.objects: list[CdaeParser.Scene.Object] = []
            self.meshes: list[CdaeParser.Scene.Mesh] = []
            self.materials: list[CdaeParser.Scene.Material] = []


        def build_scene(self, cdae: CdaeV31):

            collection = bpy.context.collection
            assert collection is not None
            
            for cdae_node in cdae.unpack_nodes():
                name = cdae.names[cdae_node.nameIndex]
                obj = bpy.data.objects.new(f"node:{name}", None)
                collection.objects.link(obj)
                self.nodes.append(CdaeParser.Scene.Node(cdae_node, obj))

            for cdae_obj in cdae.unpack_objects():
                name = cdae.names[cdae_obj.nameIndex]
                obj = bpy.data.objects.new(f"obj:{name}", None)
                collection.objects.link(obj)
                self.objects.append(CdaeParser.Scene.Object(cdae_obj, obj))

            for cdae_mesh in cdae.meshes:
                mesh = bpy.data.meshes.new("mesh")
                obj = bpy.data.objects.new("mesh", mesh)
                collection.objects.link(obj)
                self.meshes.append(CdaeParser.Scene.Mesh(cdae_mesh, obj, mesh))

            for node_info in self.nodes:
                if node_info.info.parentIndex >= 0:
                    node_info.object.parent = self.nodes[node_info.info.parentIndex].object

                if (node_info.info.firstObject >= 0):
                    obj_info = self.objects[node_info.info.firstObject]
                    obj_info.object.parent = node_info.object

            for obj_info in self.objects:
                for i in range(obj_info.info.numMeshes):
                    mesh_info = self.meshes[i + obj_info.info.startMeshIndex]
                    mesh_info.object.parent = obj_info.object

            for cdae_mat in cdae.materials:
                mat = bpy.data.materials.get(cdae_mat.name)
                if mat is None:
                    mat = bpy.data.materials.new(name=cdae_mat.name)
                self.materials.append(CdaeParser.Scene.Material(cdae_mat, mat))
            


    def __init__(self):
        self.validate = True
        self.debug = False


    def parse(self, cdae: CdaeV31):
        scene = CdaeParser.Scene()
        scene.build_scene(cdae)

        translations = cdae.defaultTranslations.unpack_list()
        rotations = cdae.defaultRotations.unpack_list()
        aligned_scales = cdae.defaultAlignedScales.unpack_list()

        for index, node_info in enumerate(scene.nodes):
            obj = node_info.object
            obj.location = translations[index]
            obj.rotation_mode = 'QUATERNION'
            obj.rotation_quaternion = rotations[index].to_blender_quaternion()
            if len(aligned_scales) > 0: obj.scale = aligned_scales[index]

        for mesh_info in scene.meshes:
            self.build_mesh(mesh_info.info, mesh_info.mesh, len(scene.materials))
            self.add_materials(mesh_info.info, mesh_info.mesh, scene)


    def add_materials(self, info: CdaeV31.Mesh, mesh: bpy.types.Mesh, scene: Scene):
        
        for mat_info in scene.materials:
            mesh.materials.append(mat_info.material)

        # empty slot for regions without material
        if any(region.info_obj().has_no_mat for region in info.unpack_regions()):
            mesh.materials.append(None)


    def get_clean_data(self, info: CdaeV31.Mesh, no_material_index: int = 0):

        all_indices = info.indices.to_array().reshape(-1, 3)
        positions = info.verts.to_array().reshape(-1, 3)

        # Collect filtered triangles and material mapping
        region_triangles: list[np.ndarray] = []
        region_materials: list[int] = []

        for region in info.unpack_regions():
            tris = all_indices[region.get_triangle_range()]

            # Filter out triangles where any two vertices share the same position
            p0 = positions[tris[:, 0]]
            p1 = positions[tris[:, 1]]
            p2 = positions[tris[:, 2]]
            mask = ~((np.all(p0 == p1, axis=1)) | (np.all(p1 == p2, axis=1)) | (np.all(p0 == p2, axis=1)))
            tris = tris[mask]

            region_triangles.append(tris)
            material = no_material_index if region.info_obj().has_no_mat else region.material
            region_materials.extend([material] * len(tris))

        indices = np.vstack(region_triangles).ravel()
        return (positions, indices, np.array(region_materials, dtype=np.int32))
    

    def build_mesh(self, info: CdaeV31.Mesh, mesh: bpy.types.Mesh, no_material_index: int = 0):

        if (info.type != CdaeV31.MeshType.STANDARD):
            return
        
        positions, indices, mat_indices = self.get_clean_data(info, no_material_index)

        loop_count = len(indices)
        face_count = loop_count // 3

        loop_positions = positions[indices]
        vert_positions, vert_indices = np.unique(loop_positions, axis=0, return_inverse=True)
        vert_count = vert_positions.shape[0]

        vert_indices = vert_indices.reshape(-1, 3)[:, [2, 1, 0]]

        loop_start = np.arange(face_count, dtype=np.int32) * 3
        loop_total = np.full(face_count, 3, dtype=np.int32)

        mesh.vertices.add(vert_count)
        mesh.loops.add(loop_count)
        mesh.polygons.add(face_count)

        butils.np_set(mesh.vertices, "co", vert_positions)
        butils.np_set(mesh.loops, "vertex_index", vert_indices)
        butils.np_set(mesh.polygons, "loop_start", loop_start)
        butils.np_set(mesh.polygons, "loop_total", loop_total)
        mesh.update(calc_edges=True)

        butils.np_set(mesh.polygons, "material_index", mat_indices)

        def shape_loop_data(array: np.typing.NDArray[np.float32], vec_size: int):
            return array.reshape(-1, vec_size)[indices].reshape(-1, 3, vec_size)[:, [2, 1, 0], :].reshape(-1, vec_size)

        def shape_loop_uvs(tverts: np.typing.NDArray[np.float32]):
            uvs = shape_loop_data(tverts, 2)
            uvs[:, 1] = 1.0 - uvs[:, 1] # cdae has V pointing down
            return uvs

        if info.tverts0.element_count:
            layer = mesh.uv_layers.new(name="UV0")
            loop_tverts = shape_loop_uvs(info.tverts0.to_array())
            butils.np_set(layer.data, "uv", loop_tverts)

        if info.tverts1.element_count:
            layer = mesh.uv_layers.new(name="UV1")
            loop_tverts = shape_loop_uvs(info.tverts1.to_array())
            butils.np_set(layer.data, "uv", loop_tverts)

        if info.colors.element_count:
            layer = cast(bpy.types.MeshLoopColorLayer, mesh.color_attributes.new(name="Color", domain='CORNER', type='FLOAT_COLOR'))
            loop_colors = shape_loop_data(info.colors.to_array().astype(np.float32) / np.float32(255), 4)
            butils.np_set(layer.data, "color", loop_colors)

        if info.norms.element_count:
            loop_normals = shape_loop_data(info.norms.to_array(), 3)
            mesh.normals_split_custom_set(loop_normals) # pyright: ignore[reportArgumentType]

        if self.validate:
            mesh.validate(verbose=self.debug)

        mesh.update()
