bl_info = {
    "name": "Material Translator",
    "author": "Rafael Colpani",
    "version": (0, 1, 0),
    "blender": (5, 2, 0),
    "location": "View3D > Sidebar (N) > Material",
    "description": "Extract selected Blender materials and export Unreal configuration as JSON.",
    "category": "Material",
}

import bpy
import json
import math
import os
from datetime import datetime
from bpy.props import StringProperty, BoolProperty


# --------------------------------------------------
# Defaults and shared helpers
# --------------------------------------------------


def get_download_directory():
    """Return the current user's Downloads directory."""
    return os.path.join(os.path.expanduser("~"), "Downloads")


def clean_json_value(value):
    """Convert Blender socket values into JSON-safe numbers or lists."""
    if isinstance(value, (int, float)):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Material contains a non-finite numeric value.")
        return number

    try:
        return [clean_json_value(component) for component in value]
    except TypeError:
        raise TypeError("Unsupported material socket value: " + str(type(value)))


def add_warning(warnings, material_name, message):
    """Append a material-specific warning to the export report."""
    warnings.append({
        "material": material_name,
        "message": message,
    })


# --------------------------------------------------
# Selected object and material collection
# --------------------------------------------------


def get_selected_material_assignments(context):
    """Collect unique materials assigned to selected objects and their slots."""
    assignments = {}
    selected_names = []

    for obj in context.selected_objects:
        selected_names.append(obj.name)

        for slot_index, slot in enumerate(obj.material_slots):
            material = slot.material
            if material is None:
                continue

            material_key = material.as_pointer()
            if material_key not in assignments:
                assignments[material_key] = {
                    "material": material,
                    "objects": [],
                }

            assignments[material_key]["objects"].append({
                "object": obj.name,
                "slot_index": slot_index,
            })

    return selected_names, list(assignments.values())


# --------------------------------------------------
# Principled BSDF extraction
# --------------------------------------------------


def find_active_principled(material):
    """Find a Principled BSDF connected directly to the active Material Output."""
    if material.node_tree is None:
        return None, "Material does not use nodes."

    node_tree = material.node_tree
    output_nodes = [
        node for node in node_tree.nodes
        if node.type == 'OUTPUT_MATERIAL'
    ]

    if not output_nodes:
        return None, "Material has no Material Output node."

    output_node = next(
        (node for node in output_nodes if getattr(node, "is_active_output", False)),
        output_nodes[0],
    )
    surface_socket = output_node.inputs.get("Surface")

    if surface_socket is None or not surface_socket.is_linked:
        return None, "Active Material Output has no Surface connection."

    for link in node_tree.links:
        if link.to_node == output_node and link.to_socket == surface_socket:
            if link.from_node.type == 'BSDF_PRINCIPLED':
                return link.from_node, None
            return None, "Active Material Output is not connected directly to a Principled BSDF."

    return None, "Could not resolve the active Material Output Surface connection."


def extract_socket(socket, property_label, material_name, warnings):
    """Read a socket constant; linked inputs are recorded but not evaluated."""
    if socket is None:
        add_warning(warnings, material_name, property_label + " socket was not found.")
        return None

    default_value = clean_json_value(socket.default_value)
    is_linked = bool(socket.is_linked)

    if is_linked:
        add_warning(
            warnings,
            material_name,
            property_label + " is connected to another node. The node graph is not evaluated in v0.1.",
        )
        return {
            "value": None,
            "is_linked": True,
            "socket_default_value": default_value,
            "evaluation": "not_evaluated",
        }

    return {
        "value": default_value,
        "is_linked": False,
        "evaluation": "constant",
    }


def extract_material(material, assignments, export_options, warnings):
    """Extract supported Principled BSDF values from one material."""
    principled, error = find_active_principled(material)
    if principled is None:
        return None, error

    source_properties = {}
    target_properties = {}
    linked_properties = []

    def read_property(option_name, socket_name, label):
        socket = principled.inputs.get(socket_name)
        value = extract_socket(socket, label, material.name, warnings)
        if value is not None:
            source_properties[option_name] = value
            if value["is_linked"]:
                linked_properties.append(option_name)
        return value

    # Base color, metallic, roughness and alpha are exported independently.
    base_color = None
    metallic = None
    roughness = None
    alpha = None

    if export_options["base_color"]:
        base_color = read_property("base_color", "Base Color", "Base Color")
        if base_color and base_color["value"] is not None:
            rgba = base_color["value"]
            target_properties["base_color"] = rgba[:3]
        else:
            target_properties["base_color"] = None

    if export_options["metallic"]:
        metallic = read_property("metallic", "Metallic", "Metallic")
        target_properties["metallic"] = (
            metallic["value"] if metallic and metallic["value"] is not None else None
        )

    if export_options["roughness"]:
        roughness = read_property("roughness", "Roughness", "Roughness")
        target_properties["roughness"] = (
            roughness["value"] if roughness and roughness["value"] is not None else None
        )

    if export_options["alpha"]:
        alpha = read_property("alpha", "Alpha", "Alpha")
        opacity = alpha["value"] if alpha and alpha["value"] is not None else None
        target_properties["opacity"] = opacity

        if opacity is None:
            target_properties["recommended_blend_mode"] = "REVIEW_REQUIRED"
            add_warning(
                warnings,
                material.name,
                "Opacity is not a constant value. Set the Unreal blend mode manually.",
            )
        elif opacity < 1.0:
            target_properties["recommended_blend_mode"] = "TRANSLUCENT"
            add_warning(
                warnings,
                material.name,
                "Opacity is below 1.0. Unreal requires a compatible blend mode, typically Translucent, to use the Opacity input.",
            )
        else:
            target_properties["recommended_blend_mode"] = "OPAQUE"

    if export_options["emission"]:
        emission_color = read_property(
            "emission_color", "Emission Color", "Emission Color"
        )
        emission_strength = read_property(
            "emission_strength", "Emission Strength", "Emission Strength"
        )

        color_value = (
            emission_color["value"]
            if emission_color and emission_color["value"] is not None
            else None
        )
        strength_value = (
            emission_strength["value"]
            if emission_strength and emission_strength["value"] is not None
            else None
        )

        if color_value is not None and strength_value is not None:
            # Blender's emission color is multiplied by its strength for the target value.
            target_properties["emissive_color"] = [
                color_value[index] * strength_value
                for index in range(3)
            ]
        else:
            target_properties["emissive_color"] = None

    material_data = {
        "name": material.name,
        "source_node": "Principled BSDF",
        "assignments": assignments,
        "source_properties": source_properties,
        "target_properties": target_properties,
        "linked_properties": linked_properties,
    }

    return material_data, None


# --------------------------------------------------
# JSON generation and export
# --------------------------------------------------


def build_export_data(context, assignments):
    """Build the complete Unreal Engine material configuration document."""
    scene = context.scene
    export_options = {
        "base_color": scene.mt_include_base_color,
        "metallic": scene.mt_include_metallic,
        "roughness": scene.mt_include_roughness,
        "alpha": scene.mt_include_alpha,
        "emission": scene.mt_include_emission,
    }

    if not any(export_options.values()):
        raise ValueError("Enable at least one material property to export.")

    materials = []
    skipped_materials = []
    warnings = []

    for assignment in assignments:
        material = assignment["material"]
        material_data, error = extract_material(
            material,
            assignment["objects"],
            export_options,
            warnings,
        )

        if material_data is None:
            skipped_materials.append({
                "name": material.name,
                "reason": error,
            })
            continue

        materials.append(material_data)

    if not materials:
        raise ValueError(
            "No supported materials found. Materials need a Principled BSDF connected directly to the active Material Output."
        )

    return {
        "schema_version": "1.0.0",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": {
            "application": "Blender",
            "version": bpy.app.version_string,
            "selected_objects": [obj.name for obj in context.selected_objects],
            "color_values": "Linear",
        },
        "target": {
            "engine": "Unreal Engine",
            "material_system": "Material Editor",
            "material_domain": "Surface",
            "shading_model": "Default Lit",
        },
        "export_options": export_options,
        "materials": materials,
        "skipped_materials": skipped_materials,
        "warnings": warnings,
    }


def get_export_filepath(scene):
    """Validate the export name and directory, then return an absolute JSON path."""
    file_name = scene.mt_export_name.strip()
    if not file_name:
        raise ValueError("Enter a name for the JSON file.")

    if file_name.lower().endswith(".json"):
        file_name = file_name[:-5]

    file_name = bpy.path.clean_name(file_name)
    if not file_name:
        raise ValueError("The export name does not contain a valid filename.")

    directory = scene.mt_export_directory.strip()
    if not directory:
        raise ValueError("Choose an output directory.")

    directory = os.path.abspath(
        os.path.expanduser(bpy.path.abspath(directory))
    )
    if not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)

    return os.path.join(directory, file_name + ".json")


class MATERIALTRANSLATOR_OT_export_json(bpy.types.Operator):
    """Export selected objects' supported materials as an Unreal JSON document."""
    bl_idname = "material_translator.export_json"
    bl_label = "Export Material Configuration"
    bl_options = {'REGISTER'}

    def execute(self, context):
        selected_objects = list(context.selected_objects)
        if not selected_objects:
            self.report({'ERROR'}, "Select at least one object containing materials.")
            return {'CANCELLED'}

        try:
            filepath = get_export_filepath(context.scene)
            selected_names, assignments = get_selected_material_assignments(context)

            if not assignments:
                raise ValueError("The selected objects do not have any assigned materials.")

            export_data = build_export_data(context, assignments)

            with open(filepath, "w", encoding="utf-8") as json_file:
                json.dump(
                    export_data,
                    json_file,
                    indent=4,
                    ensure_ascii=False,
                    allow_nan=False,
                )
                json_file.write("\n")

        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, "Material export failed: " + str(exc))
            return {'CANCELLED'}

        exported_count = len(export_data["materials"])
        skipped_count = len(export_data["skipped_materials"])
        warning_count = len(export_data["warnings"])

        self.report(
            {'INFO'},
            f"Exported {exported_count} material(s) to {filepath}. "
            f"Skipped: {skipped_count}, warnings: {warning_count}.",
        )
        return {'FINISHED'}


# --------------------------------------------------
# Blender interface
# --------------------------------------------------


class VIEW3D_PT_material_translator(bpy.types.Panel):
    bl_label = "Material Translator"
    bl_idname = "VIEW3D_PT_material_translator"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Material"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        selected_names, assignments = get_selected_material_assignments(context)

        layout.label(text="Material Source", icon='MATERIAL')
        layout.label(text="Selected Objects")
        layout.label(
            text=f"{len(selected_names)} object(s) selected",
        )
        layout.label(
            text=f"{len(assignments)} unique material(s) found",
        )

        layout.separator()
        layout.label(text="Target Engine", icon='EXPORT')
        layout.label(text="Unreal Engine · Default Lit")

        layout.separator()
        layout.label(text="Material Properties", icon='MATERIAL')
        properties = layout.column(align=True)
        properties.prop(scene, "mt_include_base_color", text="Base Color")
        properties.prop(scene, "mt_include_metallic", text="Metallic")
        properties.prop(scene, "mt_include_roughness", text="Roughness")
        properties.prop(scene, "mt_include_alpha", text="Alpha / Opacity")
        properties.prop(scene, "mt_include_emission", text="Emission")

        layout.separator()
        layout.label(text="JSON Export", icon='FILE')
        layout.prop(scene, "mt_export_name", text="Name")
        layout.prop(scene, "mt_export_directory", text="Output")

        export_row = layout.row()
        export_row.enabled = bool(selected_names and assignments)
        export_row.operator(
            MATERIALTRANSLATOR_OT_export_json.bl_idname,
            text="Export Material Configuration",
            icon='EXPORT',
        )

        layout.separator()
        note = layout.column(align=True)
        note.label(text="Reads Principled BSDF constants.", icon='INFO')
        note.label(text="Linked node inputs are reported as warnings.")
        note.label(text="Textures and node graphs are not evaluated in v0.1.")


# --------------------------------------------------
# Registration
# --------------------------------------------------


classes = (
    MATERIALTRANSLATOR_OT_export_json,
    VIEW3D_PT_material_translator,
)

SCENE_PROPERTIES = (
    "mt_include_base_color",
    "mt_include_metallic",
    "mt_include_roughness",
    "mt_include_alpha",
    "mt_include_emission",
    "mt_export_name",
    "mt_export_directory",
)


def unregister():
    # Remove scene properties before unregistering the UI classes.
    for property_name in SCENE_PROPERTIES:
        if hasattr(bpy.types.Scene, property_name):
            delattr(bpy.types.Scene, property_name)

    for cls in reversed(classes):
        registered_class = getattr(bpy.types, cls.__name__, None)
        if registered_class is not None:
            try:
                bpy.utils.unregister_class(registered_class)
            except RuntimeError:
                pass


def register():
    # Allow the script to be re-run from Blender's Text Editor.
    unregister()

    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Scene.mt_include_base_color = BoolProperty(
        name="Base Color",
        description="Export the Principled BSDF Base Color",
        default=True,
    )
    bpy.types.Scene.mt_include_metallic = BoolProperty(
        name="Metallic",
        description="Export the Principled BSDF Metallic value",
        default=True,
    )
    bpy.types.Scene.mt_include_roughness = BoolProperty(
        name="Roughness",
        description="Export the Principled BSDF Roughness value",
        default=True,
    )
    bpy.types.Scene.mt_include_alpha = BoolProperty(
        name="Alpha",
        description="Export Alpha as Unreal Opacity and recommend a blend mode",
        default=True,
    )
    bpy.types.Scene.mt_include_emission = BoolProperty(
        name="Emission",
        description="Export Emission Color multiplied by Emission Strength",
        default=True,
    )
    bpy.types.Scene.mt_export_name = StringProperty(
        name="Name",
        description="JSON filename without the extension",
        default="MaterialConfig",
    )
    bpy.types.Scene.mt_export_directory = StringProperty(
        name="Output",
        description="Directory where the JSON file will be saved",
        subtype='DIR_PATH',
        default=get_download_directory(),
    )


if __name__ == "__main__":
    register()
