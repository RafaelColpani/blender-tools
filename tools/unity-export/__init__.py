bl_info = {
    "name": "Unity Export",
    "author": "Rafael Colpani",
    "version": (1, 2, 0),
    "blender": (5, 2, 0),
    "location": "View3D > Sidebar (N) > Unity",
    "description": "Prepare and export selected mesh objects or collections to Unity as FBX.",
    "category": "Import-Export",
}

import bpy
import os
from mathutils import Vector
from bpy.props import StringProperty, EnumProperty, PointerProperty


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------


def get_download_directory():
    """Return the user's Downloads directory."""
    return os.path.join(os.path.expanduser("~"), "Downloads")


def get_export_objects(context):
    """Return unique mesh objects from the selected source."""
    scene = context.scene

    if scene.unity_export_source == 'COLLECTION':
        collection = scene.unity_export_collection
        source_objects = collection.all_objects if collection else []
    else:
        source_objects = context.selected_objects

    objects = []
    seen = set()

    for obj in source_objects:
        if obj.type == 'MESH' and obj.as_pointer() not in seen:
            objects.append(obj)
            seen.add(obj.as_pointer())

    return objects


def get_mesh_world_vertices(objects, depsgraph):
    """Return evaluated mesh vertices in world space."""
    world_vertices = []

    for obj in objects:
        evaluated_obj = obj.evaluated_get(depsgraph)
        evaluated_mesh = evaluated_obj.to_mesh()

        try:
            matrix_world = evaluated_obj.matrix_world
            world_vertices.extend(
                matrix_world @ vertex.co
                for vertex in evaluated_mesh.vertices
            )
        finally:
            evaluated_obj.to_mesh_clear()

    return world_vertices


def calculate_group_center(objects, pivot_mode, depsgraph):
    """Calculate the center of the complete asset in world space."""
    vertices = get_mesh_world_vertices(objects, depsgraph)

    if not vertices:
        raise RuntimeError("The selected mesh objects contain no vertices.")

    if pivot_mode == 'MEDIAN':
        center = Vector((0.0, 0.0, 0.0))
        for vertex in vertices:
            center += vertex
        return center / len(vertices)

    min_corner = Vector((
        min(vertex.x for vertex in vertices),
        min(vertex.y for vertex in vertices),
        min(vertex.z for vertex in vertices),
    ))
    max_corner = Vector((
        max(vertex.x for vertex in vertices),
        max(vertex.y for vertex in vertices),
        max(vertex.z for vertex in vertices),
    ))

    return (min_corner + max_corner) * 0.5


def validate_scene_objects(objects, context):
    """Validate objects before applying destructive scene changes."""
    if not objects:
        raise RuntimeError("No mesh objects found. Select objects or choose a collection.")

    for obj in objects:
        if context.view_layer.objects.get(obj.name) is None:
            raise RuntimeError(
                f"'{obj.name}' is not available in the active View Layer. "
                "Use FBX export instead of Center & Fix Pivots for this collection."
            )
        if obj.parent is not None:
            raise RuntimeError(
                f"'{obj.name}' has a parent. Unparent it first to safely change its transforms."
            )
        if len(obj.constraints) > 0:
            raise RuntimeError(
                f"'{obj.name}' has constraints. Remove or disable them before centering."
            )
        if obj.library is not None or obj.data.library is not None:
            raise RuntimeError(
                f"'{obj.name}' is linked from a library. Make it local before centering."
            )


def get_fbx_filepath(scene):
    """Build the final FBX path from the separate Name and Output fields."""
    output_directory = bpy.path.abspath(scene.unity_export_directory).strip()
    file_name = scene.unity_export_name.strip()

    if not output_directory:
        raise RuntimeError("Choose an output directory.")
    if not file_name:
        raise RuntimeError("Enter a file name.")

    if file_name.lower().endswith(".fbx"):
        file_name = file_name[:-4]

    file_name = bpy.path.clean_name(file_name)
    if not file_name:
        raise RuntimeError("Enter a valid file name.")

    os.makedirs(output_directory, exist_ok=True)
    return os.path.join(output_directory, file_name + ".fbx")


def restore_selection(context, selected_objects, active_object, original_mode):
    """Restore the user's selection, active object and mode."""
    try:
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
    except RuntimeError:
        pass

    bpy.ops.object.select_all(action='DESELECT')

    for obj in selected_objects:
        if obj.name in bpy.data.objects and context.view_layer.objects.get(obj.name):
            obj.select_set(True)

    if active_object and active_object.name in bpy.data.objects:
        if context.view_layer.objects.get(active_object.name):
            context.view_layer.objects.active = active_object

            if original_mode != 'OBJECT':
                try:
                    bpy.ops.object.mode_set(mode=original_mode)
                except RuntimeError:
                    pass


# -----------------------------------------------------------------------------
# Scene preparation
# -----------------------------------------------------------------------------


def prepare_scene_objects(context, objects, pivot_mode):
    """Center real scene objects and normalize their rotation and scale."""
    validate_scene_objects(objects, context)

    for obj in objects:
        if obj.data.users > 1:
            obj.data = obj.data.copy()

    bpy.ops.object.select_all(action='DESELECT')
    for obj in objects:
        obj.select_set(True)

    context.view_layer.objects.active = objects[0]

    bpy.ops.object.transform_apply(
        location=False,
        rotation=True,
        scale=True,
    )

    bpy.ops.object.origin_set(
        type='ORIGIN_GEOMETRY',
        center=pivot_mode,
    )

    context.view_layer.update()
    group_center = calculate_group_center(
        objects,
        pivot_mode,
        context.evaluated_depsgraph_get(),
    )

    for obj in objects:
        obj.location -= group_center

    context.view_layer.update()


# -----------------------------------------------------------------------------
# Temporary export copies
# -----------------------------------------------------------------------------


def create_export_copies(context, source_objects, temp_collection):
    """Create temporary mesh copies and preserve evaluated world transforms."""
    depsgraph = context.evaluated_depsgraph_get()
    export_objects = []

    for source in source_objects:
        evaluated_source = source.evaluated_get(depsgraph)
        world_matrix = evaluated_source.matrix_world.copy()

        duplicate = source.copy()
        duplicate.data = source.data.copy()
        duplicate.parent = None
        duplicate.constraints.clear()
        duplicate.animation_data_clear()
        duplicate.matrix_world = world_matrix
        duplicate.hide_viewport = False
        duplicate.hide_render = False

        temp_collection.objects.link(duplicate)
        export_objects.append(duplicate)
        duplicate.hide_set(False)

    return export_objects


def prepare_export_copies(context, export_objects, pivot_mode):
    """Prepare temporary copies without modifying the original scene objects."""
    bpy.ops.object.select_all(action='DESELECT')

    for obj in export_objects:
        obj.select_set(True)

    context.view_layer.objects.active = export_objects[0]

    bpy.ops.object.transform_apply(
        location=False,
        rotation=True,
        scale=True,
    )

    bpy.ops.object.origin_set(
        type='ORIGIN_GEOMETRY',
        center=pivot_mode,
    )

    context.view_layer.update()
    group_center = calculate_group_center(
        export_objects,
        pivot_mode,
        context.evaluated_depsgraph_get(),
    )

    for obj in export_objects:
        obj.location -= group_center

    context.view_layer.update()


def remove_temporary_collection(temp_collection, temp_objects):
    """Remove temporary objects, mesh data and their collection."""
    for obj in temp_objects:
        mesh_data = obj.data if obj.type == 'MESH' else None
        bpy.data.objects.remove(obj, do_unlink=True)

        if mesh_data and mesh_data.users == 0:
            bpy.data.meshes.remove(mesh_data)

    if temp_collection and temp_collection.name in bpy.data.collections:
        bpy.data.collections.remove(temp_collection)


# -----------------------------------------------------------------------------
# Operators
# -----------------------------------------------------------------------------


class OBJECT_OT_unity_center_objects(bpy.types.Operator):
    """Center the selected objects or collection in the Blender world origin"""
    bl_idname = "object.unity_center_objects"
    bl_label = "Center & Fix Pivots"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        objects = get_export_objects(context)
        original_mode = context.mode
        original_selection = list(context.selected_objects)
        original_active = context.view_layer.objects.active

        try:
            if context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')

            prepare_scene_objects(
                context,
                objects,
                context.scene.unity_pivot_mode,
            )

        except Exception as exc:
            self.report({'ERROR'}, f"Could not prepare objects: {exc}")
            return {'CANCELLED'}

        finally:
            restore_selection(
                context,
                original_selection,
                original_active,
                original_mode,
            )

        self.report(
            {'INFO'},
            f"Centered {len(objects)} mesh object(s). Scene objects were modified.",
        )
        return {'FINISHED'}


class OBJECT_OT_unity_export_fbx(bpy.types.Operator):
    """Export selected mesh objects or a collection as a Unity-ready FBX"""
    bl_idname = "object.unity_export_fbx"
    bl_label = "Prepare & Export FBX"
    bl_options = {'REGISTER'}

    def execute(self, context):
        source_objects = get_export_objects(context)

        if not source_objects:
            self.report({'ERROR'}, "No mesh objects found. Check the export source.")
            return {'CANCELLED'}

        if not hasattr(bpy.ops.export_scene, "fbx"):
            self.report(
                {'ERROR'},
                "FBX exporter is unavailable. Enable the FBX Import-Export extension.",
            )
            return {'CANCELLED'}

        try:
            filepath = get_fbx_filepath(context.scene)
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}

        original_mode = context.mode
        original_selection = list(context.selected_objects)
        original_active = context.view_layer.objects.active
        temp_collection = None
        temp_objects = []

        try:
            if context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')

            temp_collection = bpy.data.collections.new("_UnityExport_Temporary")
            context.scene.collection.children.link(temp_collection)

            temp_objects = create_export_copies(
                context,
                source_objects,
                temp_collection,
            )

            prepare_export_copies(
                context,
                temp_objects,
                context.scene.unity_pivot_mode,
            )

            result = bpy.ops.export_scene.fbx(
                filepath=filepath,
                use_selection=True,
                object_types={'MESH'},
                apply_unit_scale=True,
                apply_scale_options='FBX_SCALE_UNITS',
                use_mesh_modifiers=True,
                mesh_smooth_type='FACE',
                axis_forward='-Z',
                axis_up='Y',
                add_leaf_bones=False,
                bake_anim=False,
                path_mode='AUTO',
            )

            if 'FINISHED' not in result:
                raise RuntimeError("The FBX exporter did not complete the export.")

        except Exception as exc:
            self.report({'ERROR'}, f"FBX export failed: {exc}")
            return {'CANCELLED'}

        finally:
            if temp_collection:
                remove_temporary_collection(temp_collection, temp_objects)

            restore_selection(
                context,
                original_selection,
                original_active,
                original_mode,
            )

        self.report({'INFO'}, f"FBX exported successfully: {filepath}")
        return {'FINISHED'}


# -----------------------------------------------------------------------------
# User interface
# -----------------------------------------------------------------------------


class VIEW3D_PT_unity_export(bpy.types.Panel):
    bl_label = "Unity Export"
    bl_idname = "VIEW3D_PT_unity_export"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Unity"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        objects = get_export_objects(context)

        layout.label(text="Export Source", icon='OUTLINER_COLLECTION')
        layout.prop(scene, "unity_export_source", text="Source")

        if scene.unity_export_source == 'COLLECTION':
            layout.prop(scene, "unity_export_collection", text="Collection")

        if scene.unity_export_source == 'COLLECTION' and scene.unity_export_collection is None:
            layout.label(text="Choose a collection", icon='INFO')
        else:
            layout.label(
                text=f"{len(objects)} mesh object(s) found",
                icon='MESH_DATA',
            )

        layout.prop(scene, "unity_pivot_mode", text="Pivot Center")

        prepare_row = layout.row()
        prepare_row.enabled = bool(objects)
        prepare_row.operator(
            OBJECT_OT_unity_center_objects.bl_idname,
            text="Center & Fix Pivots",
            icon='OBJECT_ORIGIN',
        )

        layout.separator()
        layout.label(text="FBX Export", icon='EXPORT')
        layout.prop(scene, "unity_export_name", text="Name")
        layout.prop(scene, "unity_export_directory", text="Output")

        export_row = layout.row()
        export_row.enabled = bool(objects)
        export_row.operator(
            OBJECT_OT_unity_export_fbx.bl_idname,
            text="Prepare & Export FBX",
            icon='EXPORT',
        )

        layout.separator()
        note = layout.column(align=True)
        note.label(text="Export uses temporary copies.", icon='INFO')
        note.label(text="Original objects remain unchanged.")
        note.label(text="Center & Fix Pivots modifies the scene.")


# -----------------------------------------------------------------------------
# Registration
# -----------------------------------------------------------------------------


classes = (
    OBJECT_OT_unity_center_objects,
    OBJECT_OT_unity_export_fbx,
    VIEW3D_PT_unity_export,
)


def register():
    unregister()

    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Scene.unity_export_source = EnumProperty(
        name="Export Source",
        description="Choose selected objects or a collection",
        items=[
            ('SELECTION', "Selected Objects", "Export mesh objects selected in the Viewport"),
            ('COLLECTION', "Collection", "Export mesh objects from a collection, including child collections"),
        ],
        default='SELECTION',
    )

    bpy.types.Scene.unity_export_collection = PointerProperty(
        name="Collection",
        description="Collection to export",
        type=bpy.types.Collection,
    )

    bpy.types.Scene.unity_export_name = StringProperty(
        name="Name",
        description="Name of the exported FBX file, without the extension",
        default="UnityExport",
    )

    bpy.types.Scene.unity_export_directory = StringProperty(
        name="Output",
        description="Directory where the FBX file will be saved",
        subtype='DIR_PATH',
        default=get_download_directory() + os.sep,
    )

    bpy.types.Scene.unity_pivot_mode = EnumProperty(
        name="Pivot Center",
        description="Choose how each object pivot and the complete asset center are calculated",
        items=[
            ('BOUNDS', "Bounding Box", "Use the center of the combined bounding box"),
            ('MEDIAN', "Median", "Use the average position of all mesh vertices"),
        ],
        default='BOUNDS',
    )


def unregister():
    properties = (
        "unity_export_source",
        "unity_export_collection",
        "unity_export_name",
        "unity_export_directory",
        "unity_pivot_mode",
    )

    for property_name in properties:
        if hasattr(bpy.types.Scene, property_name):
            delattr(bpy.types.Scene, property_name)

    for cls in reversed(classes):
        registered_class = getattr(bpy.types, cls.__name__, None)
        if registered_class is not None:
            try:
                bpy.utils.unregister_class(registered_class)
            except RuntimeError:
                pass


if __name__ == "__main__":
    register()
