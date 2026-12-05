"""Deterministic Semantic Colorizer, Workbench Sanitizer, and Blender 5.3 32-bit EXR Aux Pass."""
from __future__ import annotations

import hashlib
import os
import bpy
from .camrig_state import SceneTransaction

SEMANTIC_PALETTE: list[tuple[float, float, float, float]] = [
    (0.32, 0.45, 0.58, 1.0),
    (0.58, 0.42, 0.34, 1.0),
    (0.38, 0.54, 0.42, 1.0),
    (0.54, 0.48, 0.34, 1.0),
    (0.46, 0.38, 0.54, 1.0),
    (0.35, 0.52, 0.52, 1.0),
    (0.56, 0.38, 0.44, 1.0),
    (0.48, 0.50, 0.44, 1.0),
]


def apply_semantic_object_colors(
    scene: bpy.types.Scene,
    tx: SceneTransaction | None = None,
) -> int:
    """Assign deterministic low-saturation matte obj.color to default-white meshes."""
    updated = 0
    for obj in scene.objects:
        if obj.type != "MESH" or obj.hide_render:
            continue
        c = tuple(obj.color)
        if all(abs(ch - 1.0) < 1e-3 for ch in c[:3]):
            if tx is not None:
                tx.track_obj_color(obj)
            digest = hashlib.md5(obj.name.encode("utf-8")).digest()
            obj.color = SEMANTIC_PALETTE[digest[0] % len(SEMANTIC_PALETTE)]
            updated += 1
    return updated


def sanitize_scene_for_workbench_previs(
    scene: bpy.types.Scene,
    res_x: int = 1280,
    res_y: int = 720,
    shading_mode: str = "FLAT_OBJECT_COLOR",
    bg_rgb: tuple[float, float, float] = (0.85, 0.85, 0.85),
    tx: SceneTransaction | None = None,
) -> None:
    """Configure clean overlay-free BLENDER_WORKBENCH previs."""
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = res_x
    scene.render.resolution_y = res_y
    scene.render.resolution_percentage = 100
    scene.render.use_sequencer = False
    scene.render.use_compositing = False
    scene.render.use_border = False
    scene.render.film_transparent = False
    scene.render.use_motion_blur = False

    if scene.view_layers:
        scene.view_layers[0].use = True

    sh = scene.display.shading
    if shading_mode == "STUDIO_CAVITY":
        sh.light = "STUDIO"
        sh.color_type = "OBJECT"
        sh.show_cavity = True
    else:
        sh.light = "FLAT"
        sh.color_type = "OBJECT"
        sh.show_cavity = False

    sh.show_object_outline = False
    sh.show_specular_highlight = False
    sh.show_shadows = False
    sh.background_type = "VIEWPORT"
    sh.background_color = bg_rgb
    scene.display.render_aa = "FXAA"

    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0

    apply_semantic_object_colors(scene, tx=tx)


def configure_eevee_aux_passes_53(
    scene: bpy.types.Scene,
    out_dir: str,
    prefix: str = "aux_",
    tx: SceneTransaction | None = None,
) -> bpy.types.NodeTree:
    """Configure 1-sample BLENDER_EEVEE Depth + Normal 32-bit float Multi-Layer EXR."""
    os.makedirs(out_dir, exist_ok=True)
    scene.render.engine = "BLENDER_EEVEE"
    if hasattr(scene, "eevee"):
        scene.eevee.taa_render_samples = 1

    vl = scene.view_layers[0]
    vl.use = True
    vl.use_pass_z = True
    vl.use_pass_normal = True

    scene.render.use_compositing = True

    tree_name = "COMP_PREVIS_AUX_PASSES"
    old_tree = bpy.data.node_groups.get(tree_name)
    if old_tree is not None:
        bpy.data.node_groups.remove(old_tree)

    tree = bpy.data.node_groups.new(tree_name, "CompositorNodeTree")
    if tx is not None:
        tx.track_created_node_group(tree.name)

    if hasattr(scene, "compositor_effects"):
        # Non-destructive inside SceneTransaction (Fix #10): never delete pre-existing effects
        aux_eff_name = "CAMRIG_AUX_PASSES_TX" if tx is not None else "CAMRIG_AUX_PASSES"
        if tx is None:
            existing_aux = scene.compositor_effects.get(aux_eff_name)
            if existing_aux is not None:
                scene.compositor_effects.remove(existing_aux)
        for eff in scene.compositor_effects:
            if hasattr(eff, "enable_for_render"):
                eff.enable_for_render = False
        aux_eff = scene.compositor_effects.new(aux_eff_name)
        aux_eff.node_group = tree
        if hasattr(aux_eff, "enable_for_render"):
            aux_eff.enable_for_render = True
        scene.compositor_effects.active = aux_eff
    else:
        scene.compositing_node_group = tree

    rl = tree.nodes.new("CompositorNodeRLayers")
    rl.location = (-300, 0)

    tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    grp_out = tree.nodes.new("NodeGroupOutput")
    grp_out.location = (300, 150)
    tree.links.new(rl.outputs["Image"], grp_out.inputs["Image"])

    f_out = tree.nodes.new("CompositorNodeOutputFile")
    f_out.location = (300, -120)
    f_out.directory = out_dir
    f_out.file_name = prefix if "#" in prefix else f"{prefix}####"
    if hasattr(f_out.format, "media_type"):
        f_out.format.media_type = "MULTI_LAYER_IMAGE"
    f_out.format.file_format = "OPEN_EXR_MULTILAYER"
    f_out.format.color_depth = "32"

    f_out.file_output_items.clear()
    f_out.file_output_items.new("FLOAT", "Depth")
    f_out.file_output_items.new("VECTOR", "Normal")

    tree.links.new(rl.outputs["Depth"], f_out.inputs["Depth"])
    tree.links.new(rl.outputs["Normal"], f_out.inputs["Normal"])
    return tree
