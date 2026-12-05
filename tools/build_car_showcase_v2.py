"""
Build Production-Grade 3D Sports Coupe & 5-Scene Camera Rig Showcase (v2.1.0).

Fixes all audit findings from the initial car showcase:
  - 100% compliant with CONSTRAINTS.md: every camera goes through apply_and_audit_shot()
  - Zero BMesh memory leaks; adds red brake calipers, EEVEE transmissive glass, and
    real front-wheel steering (-22 deg) synchronized to the 90-deg corner
  - Complete curved track: curved center lane stripes + inner & outer apex curbs
  - 5 switchable scenes covering Universal + Specialized topologies:
      01_Car_Hero_3Q_Orbit      (UNI_HERO_THREE_QUARTER + subtle roll_deg)
      02_Car_Low_Hero_Push      (UNI_LOW_HERO floor-hugging push)
      03_Car_Chase_And_POV_120f (SPEC_TRACK_DYNAMIC + moving SPEC_ATTACHED_POV auto-cut)
      04_Car_Showroom_Arch2PT   (SPEC_ARCH_2PT showroom architecture, < 0.5 deg vertical tilt)
      05_Car_Montage_192f       (UNI_HIGH_OVERVIEW -> SPEC_ATTACHED_POV -> SPEC_ARC_PENDULUM)
  - Optional --export-previs flag emitting both FIRST_LAST_BRIDGE PNG+EXR and
    CONTINUOUS_VIDEO_REF 24fps MP4 via export_previs.py (Blender 5.3 VIDEO API).

Run:
  blender --background --factory-startup --python-exit-code 1 \
    --python tools/build_car_showcase_v2.py -- --out-dir ./car_showcase_v2 --export-previs
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bmesh
import bpy
from bpy_extras import anim_utils
from mathutils import Matrix, Vector

from engine import assert_blender_runtime
from engine.camrig_mcp_entry import apply_and_audit_shot, inspect_scene_targets
from export_previs import export_previs_from_spec


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="./car_showcase_v2")
    parser.add_argument("--export-previs", action="store_true")
    return parser.parse_args(argv)


def _make_material(
    name: str,
    base_color: tuple[float, float, float, float],
    metallic: float = 0.0,
    roughness: float = 0.4,
    alpha: float = 1.0,
    transmission: float = 0.0,
    emission_color: tuple[float, float, float, float] | None = None,
    emission_strength: float = 0.0,
) -> bpy.types.Material:
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name=name)
    if getattr(mat, "node_tree", None) is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = base_color
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Alpha"].default_value = alpha
    if "Transmission Weight" in bsdf.inputs and transmission > 0.0:
        bsdf.inputs["Transmission Weight"].default_value = transmission
    if "Coat Weight" in bsdf.inputs and metallic > 0.4:
        bsdf.inputs["Coat Weight"].default_value = 0.65
        bsdf.inputs["Coat Roughness"].default_value = 0.08
    if emission_color is not None and emission_strength > 0.0:
        bsdf.inputs["Emission Color"].default_value = emission_color
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def _finish_mesh_obj(
    scene: bpy.types.Scene,
    name: str,
    bm: bmesh.types.BMesh,
    mat: bpy.types.Material | list[bpy.types.Material],
    obj_color: tuple[float, float, float, float],
    parent: bpy.types.Object | None = None,
    location: tuple[float, float, float] = (0.0, 0.0, 0.0),
    smooth: bool = True,
    split_angle_deg: float = 38.0,
    transparent_ignore: bool = False,
    camrig_tag: str | None = None,
) -> bpy.types.Object:
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm.to_mesh(mesh)
    bm.free()

    if smooth:
        for poly in mesh.polygons:
            poly.use_smooth = True

    mats = mat if isinstance(mat, list) else [mat]
    for m in mats:
        mesh.materials.append(m)

    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector(location)
    obj.color = obj_color
    if parent is not None:
        obj.parent = parent
    if transparent_ignore:
        obj["transparent_occluder_ignore"] = True
    if camrig_tag is not None:
        obj["camrig_tag"] = camrig_tag
    scene.collection.objects.link(obj)

    if smooth and split_angle_deg > 0.0:
        mod = obj.modifiers.new("EdgeSplit", "EDGE_SPLIT")
        mod.split_angle = math.radians(split_angle_deg)
    return obj


def _make_box_bm(
    size: tuple[float, float, float],
    center: tuple[float, float, float] = (0.0, 0.0, 0.0),
    bevel_w: float = 0.0,
) -> bmesh.types.BMesh:
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    if bevel_w > 0.0:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel_w, segments=2, affect="EDGES")
    bmesh.ops.translate(bm, vec=Vector(center), verts=bm.verts)
    return bm


def _append_box_to_bm(
    target_bm: bmesh.types.BMesh,
    size: tuple[float, float, float],
    center: tuple[float, float, float],
    bevel_w: float = 0.0,
    rot_z: float = 0.0,
) -> None:
    bm_sub = _make_box_bm(size, (0.0, 0.0, 0.0), bevel_w=bevel_w)
    if abs(rot_z) > 1e-6:
        bmesh.ops.rotate(bm_sub, cent=Vector((0.0, 0.0, 0.0)), matrix=Matrix.Rotation(rot_z, 3, "Z"), verts=bm_sub.verts)
    bmesh.ops.translate(bm_sub, vec=Vector(center), verts=bm_sub.verts)
    tmp_m = bpy.data.meshes.new("_tmp_sub")
    bm_sub.to_mesh(tmp_m)
    bm_sub.free()
    target_bm.from_mesh(tmp_m)
    bpy.data.meshes.remove(tmp_m)


def _add_loft_ring(
    bm: bmesh.types.BMesh,
    y: float,
    x_inner: float,
    z_floor: float,
    x_sill: float,
    z_sill: float,
    x_fender: float,
    z_fender: float,
    x_belt: float,
    z_belt: float,
    x_crown: float,
    z_crown: float,
) -> list[bmesh.types.BMVert]:
    pts = [
        (0.0, y, z_floor), (x_inner, y, z_floor), (x_sill, y, z_sill),
        (x_fender, y, z_fender), (x_belt, y, z_belt), (x_crown, y, z_crown),
        (0.0, y, z_crown + 0.025), (-x_crown, y, z_crown), (-x_belt, y, z_belt),
        (-x_fender, y, z_fender), (-x_sill, y, z_sill), (-x_inner, y, z_floor),
    ]
    return [bm.verts.new(Vector(p)) for p in pts]


def _bridge_rings(bm: bmesh.types.BMesh, rings: list[list[bmesh.types.BMVert]]) -> None:
    for r0, r1 in zip(rings[:-1], rings[1:]):
        n = len(r0)
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
    bm.faces.new(reversed(rings[0]))
    bm.faces.new(rings[-1])


def build_sports_car(scene: bpy.types.Scene, prefix: str = "Car") -> tuple[bpy.types.Object, dict[str, list[bpy.types.Object]]]:
    mat_paint = _make_material(f"{prefix}_Paint", (0.04, 0.24, 0.62, 1.0), metallic=0.82, roughness=0.18)
    mat_carbon = _make_material(f"{prefix}_Carbon", (0.04, 0.04, 0.05, 1.0), metallic=0.15, roughness=0.35)
    mat_glass = _make_material(
        f"{prefix}_Glass", (0.08, 0.14, 0.18, 1.0),
        metallic=0.05, roughness=0.04, alpha=0.25, transmission=0.85,
    )
    mat_rubber = _make_material(f"{prefix}_Tire", (0.03, 0.03, 0.035, 1.0), metallic=0.0, roughness=0.78)
    mat_alloy = _make_material(f"{prefix}_Alloy", (0.76, 0.78, 0.82, 1.0), metallic=0.92, roughness=0.20)
    mat_caliper = _make_material(f"{prefix}_Caliper", (0.82, 0.06, 0.04, 1.0), metallic=0.45, roughness=0.22)
    mat_headlight = _make_material(
        f"{prefix}_Headlight", (0.95, 0.98, 1.0, 1.0), roughness=0.1,
        emission_color=(0.92, 0.96, 1.0, 1.0), emission_strength=14.0,
    )
    mat_taillight = _make_material(
        f"{prefix}_Taillight", (0.85, 0.03, 0.02, 1.0), roughness=0.15,
        emission_color=(1.0, 0.06, 0.03, 1.0), emission_strength=12.0,
    )
    mat_interior = _make_material(f"{prefix}_Interior", (0.08, 0.08, 0.09, 1.0), metallic=0.05, roughness=0.65)

    root = bpy.data.objects.new(f"{prefix}_Hero", None)
    root.empty_display_type = "PLAIN_AXES"
    root.empty_display_size = 0.5
    scene.collection.objects.link(root)

    stations = [
        (-2.24, 0.45, 0.16, 0.72, 0.19, 0.78, 0.34, 0.72, 0.46, 0.50, 0.49),
        (-2.05, 0.54, 0.16, 0.82, 0.18, 0.90, 0.40, 0.83, 0.58, 0.58, 0.61),
        (-1.76, 0.58, 0.16, 0.86, 0.22, 0.95, 0.46, 0.87, 0.70, 0.62, 0.72),
        (-1.58, 0.56, 0.18, 0.76, 0.58, 0.96, 0.64, 0.88, 0.75, 0.64, 0.76),
        (-1.38, 0.56, 0.18, 0.74, 0.69, 0.96, 0.72, 0.88, 0.78, 0.65, 0.78),
        (-1.14, 0.56, 0.18, 0.76, 0.56, 0.95, 0.63, 0.87, 0.79, 0.66, 0.80),
        (-0.92, 0.62, 0.16, 0.88, 0.17, 0.92, 0.46, 0.86, 0.80, 0.68, 0.81),
        (-0.20, 0.64, 0.16, 0.88, 0.16, 0.90, 0.46, 0.85, 0.81, 0.66, 0.72),
        (0.55,  0.64, 0.16, 0.89, 0.16, 0.92, 0.48, 0.87, 0.84, 0.66, 0.78),
        (0.96,  0.62, 0.16, 0.88, 0.19, 0.96, 0.50, 0.90, 0.88, 0.66, 0.88),
        (1.16,  0.56, 0.18, 0.76, 0.58, 0.98, 0.66, 0.91, 0.90, 0.65, 0.90),
        (1.38,  0.56, 0.18, 0.74, 0.70, 0.98, 0.74, 0.91, 0.91, 0.64, 0.91),
        (1.62,  0.56, 0.18, 0.76, 0.56, 0.96, 0.64, 0.89, 0.90, 0.62, 0.91),
        (1.96,  0.56, 0.18, 0.86, 0.24, 0.92, 0.52, 0.86, 0.88, 0.58, 0.90),
        (2.22,  0.48, 0.24, 0.76, 0.28, 0.82, 0.52, 0.78, 0.84, 0.54, 0.87),
    ]
    bm_body = bmesh.new()
    _bridge_rings(bm_body, [_add_loft_ring(bm_body, *st) for st in stations])
    _finish_mesh_obj(
        scene, f"{prefix}_Body_Lower", bm_body, mat_paint,
        obj_color=(0.18, 0.42, 0.74, 1.0), parent=root,
    )

    roof_stations = [
        (-0.36, 0.44, 1.22, 0.58, 1.22, 0.58, 1.23, 0.55, 1.25, 0.36, 1.26),
        (0.15,  0.46, 1.24, 0.60, 1.24, 0.60, 1.25, 0.57, 1.27, 0.38, 1.28),
        (0.85,  0.44, 1.18, 0.58, 1.18, 0.58, 1.19, 0.54, 1.21, 0.36, 1.22),
        (1.58,  0.42, 0.90, 0.64, 0.90, 0.65, 0.92, 0.60, 0.94, 0.42, 0.96),
    ]
    bm_roof = bmesh.new()
    _bridge_rings(bm_roof, [_add_loft_ring(bm_roof, *st) for st in roof_stations])
    _finish_mesh_obj(
        scene, f"{prefix}_Roof", bm_roof, mat_paint,
        obj_color=(0.18, 0.42, 0.74, 1.0), parent=root, split_angle_deg=35.0,
    )

    bm_pil = bmesh.new()
    for p0, p1, rad in [
        (Vector((0.76, -0.92, 0.79)), Vector((0.57, -0.35, 1.23)), 0.045),
        (Vector((-0.76, -0.92, 0.79)), Vector((-0.57, -0.35, 1.23)), 0.045),
        (Vector((0.80, 0.24, 0.82)), Vector((0.59, 0.22, 1.25)), 0.042),
        (Vector((-0.80, 0.24, 0.82)), Vector((-0.59, 0.22, 1.25)), 0.042),
        (Vector((0.80, 1.16, 0.89)), Vector((0.56, 0.85, 1.20)), 0.055),
        (Vector((-0.80, 1.16, 0.89)), Vector((-0.56, 0.85, 1.20)), 0.055),
    ]:
        mid = (p0 + p1) * 0.5
        vec = p1 - p0
        rot = Vector((0.0, 0.0, 1.0)).rotation_difference(vec.normalized()).to_matrix().to_4x4()
        ret_c = bmesh.ops.create_cube(bm_pil, size=1.0)
        bmesh.ops.scale(bm_pil, vec=Vector((rad, rad * 1.4, vec.length)), verts=ret_c["verts"])
        bmesh.ops.transform(bm_pil, matrix=Matrix.Translation(mid) @ rot, verts=ret_c["verts"])
    _finish_mesh_obj(
        scene, f"{prefix}_Pillars", bm_pil, mat_carbon,
        obj_color=(0.12, 0.14, 0.18, 1.0), parent=root, smooth=False, split_angle_deg=0.0,
    )

    bm_glass = bmesh.new()
    w_bl = bm_glass.verts.new(Vector((-0.72, -0.92, 0.80)))
    w_bc = bm_glass.verts.new(Vector((0.0, -0.96, 0.82)))
    w_br = bm_glass.verts.new(Vector((0.72, -0.92, 0.80)))
    w_tl = bm_glass.verts.new(Vector((-0.55, -0.36, 1.23)))
    w_tc = bm_glass.verts.new(Vector((0.0, -0.38, 1.25)))
    w_tr = bm_glass.verts.new(Vector((0.55, -0.36, 1.23)))
    bm_glass.faces.new((w_bl, w_bc, w_tc, w_tl))
    bm_glass.faces.new((w_bc, w_br, w_tr, w_tc))
    r_tl = bm_glass.verts.new(Vector((-0.52, 0.86, 1.19)))
    r_tr = bm_glass.verts.new(Vector((0.52, 0.86, 1.19)))
    r_bl = bm_glass.verts.new(Vector((-0.58, 1.56, 0.94)))
    r_br = bm_glass.verts.new(Vector((0.58, 1.56, 0.94)))
    bm_glass.faces.new((r_tl, r_tr, r_br, r_bl))
    bmesh.ops.solidify(bm_glass, geom=list(bm_glass.faces), thickness=0.012)
    _finish_mesh_obj(
        scene, f"{prefix}_Cabin_Glass", bm_glass, mat_glass,
        obj_color=(0.35, 0.52, 0.56, 1.0), parent=root, transparent_ignore=True,
    )

    _finish_mesh_obj(
        scene, f"{prefix}_Front_Splitter",
        _make_box_bm((1.84, 0.38, 0.045), (0.0, -2.13, 0.13), bevel_w=0.01),
        mat_carbon, obj_color=(0.15, 0.16, 0.18, 1.0), parent=root,
    )
    for side_lbl, sx in (("L", -0.88), ("R", 0.88)):
        _finish_mesh_obj(
            scene, f"{prefix}_Side_Skirt_{side_lbl}",
            _make_box_bm((0.11, 1.88, 0.055), (sx, -0.02, 0.15), bevel_w=0.008),
            mat_carbon, obj_color=(0.15, 0.16, 0.18, 1.0), parent=root,
        )
        _finish_mesh_obj(
            scene, f"{prefix}_Mirror_{side_lbl}",
            _make_box_bm((0.18, 0.12, 0.075), (sx * 1.11, -0.60, 0.87), bevel_w=0.018),
            mat_carbon, obj_color=(0.16, 0.18, 0.22, 1.0), parent=root,
        )

    bm_wing = bmesh.new()
    for sz, ctr in [
        ((1.72, 0.28, 0.035), (0.0, 2.04, 1.08)),
        ((0.025, 0.34, 0.10), (-0.86, 2.04, 1.09)),
        ((0.025, 0.34, 0.10), (0.86, 2.04, 1.09)),
        ((0.04, 0.16, 0.20), (-0.36, 1.98, 0.98)),
        ((0.04, 0.16, 0.20), (0.36, 1.98, 0.98)),
        ((1.56, 0.22, 0.12), (0.0, 2.16, 0.22)),
    ]:
        _append_box_to_bm(bm_wing, sz, ctr, bevel_w=0.006)
    _finish_mesh_obj(
        scene, f"{prefix}_Rear_Aero", bm_wing, mat_carbon,
        obj_color=(0.14, 0.15, 0.18, 1.0), parent=root,
    )

    _finish_mesh_obj(
        scene, f"{prefix}_Front_Grille",
        _make_box_bm((1.02, 0.08, 0.13), (0.0, -2.22, 0.30), bevel_w=0.012),
        mat_carbon, obj_color=(0.10, 0.10, 0.12, 1.0), parent=root,
    )

    for side_lbl, sx in (("L", -0.66), ("R", 0.66)):
        _finish_mesh_obj(
            scene, f"{prefix}_Headlight_{side_lbl}",
            _make_box_bm((0.30, 0.14, 0.065), (sx, -2.14, 0.54), bevel_w=0.012),
            mat_headlight, obj_color=(0.90, 0.92, 0.96, 1.0), parent=root,
        )
    _finish_mesh_obj(
        scene, f"{prefix}_Taillight_Bar",
        _make_box_bm((1.52, 0.08, 0.055), (0.0, 2.20, 0.76), bevel_w=0.01),
        mat_taillight, obj_color=(0.76, 0.18, 0.18, 1.0), parent=root,
    )

    _finish_mesh_obj(
        scene, f"{prefix}_Dashboard",
        _make_box_bm((1.36, 0.42, 0.30), (0.0, -0.72, 0.68), bevel_w=0.03),
        mat_interior, obj_color=(0.24, 0.24, 0.26, 1.0), parent=root,
    )
    _finish_mesh_obj(
        scene, f"{prefix}_Driver_Seat",
        _make_box_bm((0.48, 0.48, 0.68), (-0.36, 0.08, 0.56), bevel_w=0.04),
        mat_interior, obj_color=(0.28, 0.22, 0.22, 1.0), parent=root,
    )

    bm_sw = bmesh.new()
    sw_r, sw_tube, n_seg, n_ring = 0.165, 0.022, 24, 10
    tilt = Matrix.Rotation(math.radians(72.0), 4, "X")
    sw_rings = []
    for i in range(n_seg):
        ang = 2.0 * math.pi * i / n_seg
        ring_v = []
        for j in range(n_ring):
            phi = 2.0 * math.pi * j / n_ring
            lx = (sw_r + math.cos(phi) * sw_tube) * math.cos(ang)
            lz = (sw_r + math.cos(phi) * sw_tube) * math.sin(ang)
            ly = math.sin(phi) * sw_tube
            ring_v.append(bm_sw.verts.new(tilt @ Vector((lx, ly, lz))))
        sw_rings.append(ring_v)
    for i in range(n_seg):
        r0, r1 = sw_rings[i], sw_rings[(i + 1) % n_seg]
        for j in range(n_ring):
            jn = (j + 1) % n_ring
            bm_sw.faces.new((r0[j], r0[jn], r1[jn], r1[j]))
    bmesh.ops.create_cone(
        bm_sw, cap_ends=True, cap_tris=False, segments=16,
        radius1=0.045, radius2=0.04, depth=0.06, matrix=tilt,
    )
    _finish_mesh_obj(
        scene, f"{prefix}_Steering_Wheel", bm_sw, mat_carbon,
        obj_color=(0.35, 0.35, 0.38, 1.0), parent=root, location=(-0.36, -0.45, 0.80),
    )

    front_hubs: list[bpy.types.Object] = []
    wheel_objs: list[bpy.types.Object] = []
    wheel_positions = [
        ("FL", (-0.86, -1.38, 0.34), -1.0, True),
        ("FR", (0.86, -1.38, 0.34), 1.0, True),
        ("RL", (-0.88, 1.38, 0.34), -1.0, False),
        ("RR", (0.88, 1.38, 0.34), 1.0, False),
    ]
    for w_lbl, w_pos, side_sign, is_front in wheel_positions:
        hub = bpy.data.objects.new(f"{prefix}_Hub_{w_lbl}", None)
        hub.location = Vector(w_pos)
        hub.parent = root
        scene.collection.objects.link(hub)
        if is_front:
            front_hubs.append(hub)

        _finish_mesh_obj(
            scene, f"{prefix}_Caliper_{w_lbl}",
            _make_box_bm((0.06, 0.11, 0.16), (side_sign * 0.04, 0.14, 0.03), bevel_w=0.01),
            mat_caliper, obj_color=(0.80, 0.14, 0.12, 1.0), parent=hub,
        )

        bm_w = bmesh.new()
        rot_y90 = Matrix.Rotation(math.radians(90.0), 4, "Y")
        bmesh.ops.create_cone(
            bm_w, cap_ends=True, cap_tris=False, segments=32,
            radius1=0.34, radius2=0.34, depth=0.25, matrix=rot_y90,
        )
        tire_edges = [e for e in bm_w.edges if all(abs(abs(v.co.x) - 0.125) < 1e-3 for v in e.verts)]
        if tire_edges:
            bmesh.ops.bevel(bm_w, geom=tire_edges, offset=0.032, segments=2, affect="EDGES")
        bmesh.ops.create_cone(
            bm_w, cap_ends=True, cap_tris=False, segments=24,
            radius1=0.18, radius2=0.18, depth=0.14, matrix=rot_y90,
        )
        for f in bm_w.faces:
            f.material_index = 0

        prev_fc = len(bm_w.faces)
        bmesh.ops.create_cone(
            bm_w, cap_ends=False, cap_tris=False, segments=24,
            radius1=0.225, radius2=0.225, depth=0.264, matrix=rot_y90,
        )
        bmesh.ops.create_cone(
            bm_w, cap_ends=True, cap_tris=False, segments=16,
            radius1=0.068, radius2=0.062, depth=0.04,
            matrix=Matrix.Translation(Vector((side_sign * 0.122, 0.0, 0.0))) @ rot_y90,
        )
        for sp in range(5):
            ang = 2.0 * math.pi * sp / 5.0
            sp_mat = (
                Matrix.Translation(Vector((side_sign * 0.124, math.sin(ang) * 0.115, math.cos(ang) * 0.115)))
                @ Matrix.Rotation(ang, 4, "X")
            )
            ret_sp = bmesh.ops.create_cube(bm_w, size=1.0)
            bmesh.ops.scale(bm_w, vec=Vector((0.026, 0.036, 0.20)), verts=ret_sp["verts"])
            bmesh.ops.transform(bm_w, matrix=sp_mat, verts=ret_sp["verts"])

        bm_w.faces.ensure_lookup_table()
        for f in bm_w.faces[prev_fc:]:
            f.material_index = 1

        w_obj = _finish_mesh_obj(
            scene, f"{prefix}_Wheel_{w_lbl}", bm_w, [mat_rubber, mat_alloy],
            obj_color=(0.14, 0.14, 0.16, 1.0), parent=hub, location=(0.0, 0.0, 0.0),
            split_angle_deg=42.0,
        )
        wheel_objs.append(w_obj)

    return root, {"front_hubs": front_hubs, "wheels": wheel_objs}


def _setup_lighting(scene: bpy.types.Scene) -> None:
    world = bpy.data.worlds.new(f"World_{scene.name}")
    scene.world = world
    if getattr(world, "node_tree", None) is None:
        world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.bl_idname == "ShaderNodeBackground")
    bg.inputs["Color"].default_value = (0.16, 0.19, 0.24, 1.0)
    bg.inputs["Strength"].default_value = 0.85

    for l_name, l_type, energy, loc, rot, col in [
        ("Key", "AREA", 1800.0, (-6.0, -7.0, 7.5), (48.0, 0.0, -38.0), (1.0, 0.98, 0.94)),
        ("Rim", "AREA", 1100.0, (6.5, 6.5, 5.5), (52.0, 0.0, 135.0), (0.72, 0.86, 1.0)),
        ("Sun", "SUN", 1.8, (0.0, 0.0, 10.0), (38.0, 15.0, -30.0), (1.0, 0.96, 0.90)),
    ]:
        ld = bpy.data.lights.new(f"{scene.name}_{l_name}", type=l_type)
        ld.energy = energy
        ld.color = col
        if l_type == "AREA":
            ld.size = 8.0
        lo = bpy.data.objects.new(f"{scene.name}_{l_name}", ld)
        lo.location = Vector(loc)
        lo.rotation_euler = tuple(math.radians(a) for a in rot)
        scene.collection.objects.link(lo)


def _add_track_environment(
    scene: bpy.types.Scene,
    prefix: str,
    add_corner_geometry: bool = False,
) -> None:
    mat_asphalt = _make_material(f"{prefix}_Asphalt", (0.07, 0.075, 0.085, 1.0), roughness=0.84)
    mat_stripe = _make_material(f"{prefix}_Stripe", (0.88, 0.88, 0.86, 1.0), roughness=0.5)
    mat_curb_r = _make_material(f"{prefix}_CurbR", (0.75, 0.08, 0.06, 1.0), roughness=0.6)
    mat_curb_w = _make_material(f"{prefix}_CurbW", (0.85, 0.85, 0.84, 1.0), roughness=0.6)

    road_sz = (80.0, 80.0) if add_corner_geometry else (60.0, 60.0)
    road_ctr = (6.0, -10.0) if add_corner_geometry else (0.0, 0.0)
    _finish_mesh_obj(
        scene, f"{prefix}_Road",
        _make_box_bm((road_sz[0], road_sz[1], 0.06), (road_ctr[0], road_ctr[1], -0.03)),
        mat_asphalt, obj_color=(0.30, 0.31, 0.34, 1.0), smooth=False,
    )

    bm_st = bmesh.new()
    y_min = -8.0 if add_corner_geometry else -20.0
    y_cur = y_min
    while y_cur < 12.0:
        _append_box_to_bm(bm_st, (0.14, 1.4, 0.004), (0.0, y_cur, 0.002))
        y_cur += 3.2

    if add_corner_geometry:
        turn_r, straight_len = 10.0, 8.0
        for ci in range(6):
            th = (ci + 0.5) * (0.5 * math.pi / 6.0)
            px = turn_r - turn_r * math.cos(th)
            py = -straight_len - turn_r * math.sin(th)
            _append_box_to_bm(bm_st, (0.14, 1.4, 0.004), (px, py, 0.002), rot_z=-th)
        for dx in (11.5, 14.7, 17.9):
            _append_box_to_bm(bm_st, (1.4, 0.14, 0.004), (dx, -(straight_len + turn_r), 0.002))

        for ci in range(10):
            th = (ci + 0.5) * (0.5 * math.pi / 10.0)
            is_red = (ci % 2 == 0)
            mat_c = mat_curb_r if is_red else mat_curb_w
            col_c = (0.72, 0.24, 0.22, 1.0) if is_red else (0.82, 0.82, 0.80, 1.0)
            for tag_s, rad_c, seg_l in (("Out", turn_r + 4.4, 1.9), ("In", turn_r - 4.4, 0.85)):
                px = turn_r - rad_c * math.cos(th)
                py = -straight_len - rad_c * math.sin(th)
                bm_cb = _make_box_bm((0.45, seg_l, 0.05), (0.0, 0.0, 0.025))
                bmesh.ops.rotate(bm_cb, cent=Vector((0.0, 0.0, 0.0)), matrix=Matrix.Rotation(-th, 3, "Z"), verts=bm_cb.verts)
                _finish_mesh_obj(
                    scene, f"{prefix}_TurnCurb_{tag_s}_{ci}", bm_cb,
                    mat_c, obj_color=col_c, location=(px, py, 0.0), smooth=False,
                )

    _finish_mesh_obj(
        scene, f"{prefix}_LaneStripes", bm_st, mat_stripe,
        obj_color=(0.82, 0.82, 0.80, 1.0), smooth=False,
    )


def _animate_car_with_steering(
    car_root: bpy.types.Object,
    rig_parts: dict[str, list[bpy.types.Object]],
    frame_start: int,
    frame_end: int,
    sample_count: int = 25,
) -> None:
    act = bpy.data.actions.new(name=f"ACT_CAR_DRIVE_{car_root.name}")
    slot_car = act.slots.new(id_type="OBJECT", name=car_root.name)
    ad_car = car_root.animation_data_create()
    ad_car.action = act
    ad_car.action_slot = slot_car
    cb_car = anim_utils.action_ensure_channelbag_for_slot(act, slot_car)

    frames = sorted(
        set(
            int(round(frame_start + (frame_end - frame_start) * i / max(sample_count - 1, 1)))
            for i in range(sample_count)
        )
    )
    turn_r, straight_len = 10.0, 8.0
    turn_arc = 0.5 * math.pi * turn_r
    total_arc = straight_len + turn_arc + 6.0

    positions, yaws, steers, spins = [], [], [], []
    for idx, _ in enumerate(frames):
        t = idx / max(len(frames) - 1, 1)
        s = total_arc * t
        if s <= straight_len:
            pos = Vector((0.0, -s, 0.0))
            yaw, steer = 0.0, 0.0
        elif s <= straight_len + turn_arc:
            theta = (s - straight_len) / turn_r
            pos = Vector((turn_r - turn_r * math.cos(theta), -straight_len - turn_r * math.sin(theta), 0.0))
            yaw = -theta
            steer = math.radians(-22.0)
        else:
            ds = s - (straight_len + turn_arc)
            pos = Vector((turn_r + ds, -(straight_len + turn_r), 0.0))
            yaw, steer = -0.5 * math.pi, 0.0

        positions.append(pos)
        yaws.append(yaw)
        steers.append(steer)
        spins.append(-s / 0.34)

    for axis_idx in range(3):
        fc = cb_car.fcurves.ensure("location", index=axis_idx)
        for f, p in zip(frames, positions):
            kp = fc.keyframe_points.insert(frame=float(f), value=float(p[axis_idx]))
            kp.interpolation = "LINEAR"
        fc.update()

    fc_yaw = cb_car.fcurves.ensure("rotation_euler", index=2)
    for f, yaw in zip(frames, yaws):
        kp = fc_yaw.keyframe_points.insert(frame=float(f), value=float(yaw))
        kp.interpolation = "LINEAR"
    fc_yaw.update()

    for hub in rig_parts["front_hubs"]:
        slot_h = act.slots.new(id_type="OBJECT", name=hub.name)
        ad_h = hub.animation_data_create()
        ad_h.action = act
        ad_h.action_slot = slot_h
        cb_h = anim_utils.action_ensure_channelbag_for_slot(act, slot_h)
        fc_hz = cb_h.fcurves.ensure("rotation_euler", index=2)
        for f, st in zip(frames, steers):
            kp = fc_hz.keyframe_points.insert(frame=float(f), value=float(st))
            kp.interpolation = "LINEAR"
        fc_hz.update()

    for w_obj in rig_parts["wheels"]:
        slot_w = act.slots.new(id_type="OBJECT", name=w_obj.name)
        ad_w = w_obj.animation_data_create()
        ad_w.action = act
        ad_w.action_slot = slot_w
        cb_w = anim_utils.action_ensure_channelbag_for_slot(act, slot_w)
        fc_wx = cb_w.fcurves.ensure("rotation_euler", index=0)
        for f, ang in zip(frames, spins):
            kp = fc_wx.keyframe_points.insert(frame=float(f), value=float(ang))
            kp.interpolation = "LINEAR"
        fc_wx.update()


def _configure_scene(scene: bpy.types.Scene, f_end: int) -> None:
    scene.frame_start = 1
    scene.frame_end = f_end
    scene.frame_current = 1
    scene.render.fps = 24
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.render.engine = "BLENDER_EEVEE"
    if hasattr(scene, "eevee"):
        scene.eevee.taa_render_samples = 16
    scene.view_settings.view_transform = "AgX"


def _isolate_scene_rigs(scene: bpy.types.Scene) -> None:
    coll_name = f"CameraRigs_{scene.name}"
    sc_coll = bpy.data.collections.get(coll_name) or bpy.data.collections.new(coll_name)
    if sc_coll.name not in scene.collection.children:
        scene.collection.children.link(sc_coll)
    shared = bpy.data.collections.get("CameraRigs")
    if shared is not None:
        for obj in list(shared.objects):
            if obj.name not in sc_coll.objects:
                sc_coll.objects.link(obj)
            shared.objects.unlink(obj)


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    runtime = assert_blender_runtime()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    report: dict[str, Any] = {"runtime": runtime, "scenes": {}}

    s1 = bpy.context.scene
    s1.name = "01_Car_Hero_3Q_Orbit"
    _configure_scene(s1, 72)
    _setup_lighting(s1)
    _add_track_environment(s1, "S1_Env")
    car1, _ = build_sports_car(s1, "Car1")
    s1_spec = {
        "shot_id": "CAR_V2_HERO",
        "preset_id": "UNI_HERO_THREE_QUARTER",
        "framing_scale": "FS",
        "targets": [car1.name],
        "roll_deg": 3.0,
        "floor_z": 0.0,
        "frame_start": 1,
        "frame_end": 72,
        "motion": {"move_type": "ORBIT_ARC", "orbit_deg": 45.0, "dolly_scale": 0.86, "interpolation": "BEZIER"},
        "video_target": "FIRST_LAST_BRIDGE",
    }
    res1 = apply_and_audit_shot(s1, s1_spec)
    assert res1["status"] == "PASSED", f"Scene 1 failed: {res1}"
    _isolate_scene_rigs(s1)
    report["scenes"][s1.name] = {"introspection": inspect_scene_targets(s1, [car1.name]), "shot": res1}

    s2 = bpy.data.scenes.new("02_Car_Low_Hero_Push")
    bpy.context.window.scene = s2
    _configure_scene(s2, 72)
    _setup_lighting(s2)
    _add_track_environment(s2, "S2_Env")
    car2, _ = build_sports_car(s2, "Car2")
    res2 = apply_and_audit_shot(s2, {
        "shot_id": "CAR_V2_LOW",
        "preset_id": "UNI_LOW_HERO",
        "framing_scale": "FS",
        "targets": [car2.name],
        "floor_z": 0.0,
        "frame_start": 1,
        "frame_end": 72,
        "motion": {"move_type": "DOLLY_IN", "orbit_deg": -20.0, "dolly_scale": 0.92},
    })
    assert res2["status"] == "PASSED", f"Scene 2 failed: {res2}"
    _isolate_scene_rigs(s2)
    report["scenes"][s2.name] = {"shot": res2}

    s3 = bpy.data.scenes.new("03_Car_Chase_And_POV_120f")
    bpy.context.window.scene = s3
    _configure_scene(s3, 120)
    _setup_lighting(s3)
    _add_track_environment(s3, "S3_Env", add_corner_geometry=True)
    car3, parts3 = build_sports_car(s3, "Car3")
    _animate_car_with_steering(car3, parts3, 1, 120)

    s3_chase_spec = {
        "shot_id": "CAR_V2_CHASE",
        "preset_id": "SPEC_TRACK_DYNAMIC",
        "framing_scale": "FS",
        "targets": [car3.name],
        "elevation_deg": 15.0,
        "azimuth_deg": 32.0,
        "floor_z": 0.0,
        "frame_start": 1,
        "frame_end": 120,
        "motion": {"move_type": "CHASE"},
        "video_target": "CONTINUOUS_VIDEO_REF",
        "resolution": [640, 360],
    }
    res3_chase = apply_and_audit_shot(s3, s3_chase_spec)
    assert res3_chase["status"] == "PASSED", f"Scene 3 chase failed: {res3_chase}"

    res3_pov = apply_and_audit_shot(s3, {
        "shot_id": "CAR_V2_MOVING_POV",
        "preset_id": "SPEC_ATTACHED_POV",
        "framing_scale": "WS",
        "targets": [car3.name],
        "cabin_mode": True,
        "pov_socket_local": [-0.36, -0.02, 1.03],
        "pov_anchor": "Car3_Steering_Wheel",
        "lens_mm": 24.0,
        "motion": {"move_type": "FOLLOW_SOCKET"},
        "frame_start": 1,
        "frame_end": 120,
    })
    assert res3_pov["status"] == "PASSED" and res3_pov["framing"]["cam_up_world_z"] > 0.9, res3_pov

    for lbl, f_num, cname in (
        ("CUT_1_CHASE", 1, res3_chase["camera_name"]),
        ("CUT_2_MOVING_POV", 55, res3_pov["camera_name"]),
        ("CUT_3_CHASE_EXIT", 95, res3_chase["camera_name"]),
    ):
        mk = s3.timeline_markers.new(lbl, frame=f_num)
        mk.camera = bpy.data.objects[cname]
    s3.camera = bpy.data.objects[res3_chase["camera_name"]]
    _isolate_scene_rigs(s3)
    report["scenes"][s3.name] = {"chase": res3_chase, "moving_pov": res3_pov}

    s4 = bpy.data.scenes.new("04_Car_Showroom_Arch2PT")
    bpy.context.window.scene = s4
    _configure_scene(s4, 72)
    _setup_lighting(s4)
    mat_wall = _make_material("Showroom_Wall", (0.24, 0.25, 0.28, 1.0), roughness=0.7)
    _finish_mesh_obj(
        s4, "Showroom_Floor", _make_box_bm((16.0, 14.0, 0.1), (0.0, 0.0, -0.05)),
        mat_wall, obj_color=(0.32, 0.33, 0.36, 1.0), smooth=False,
    )
    backdrop = _finish_mesh_obj(
        s4, "Showroom_Facade", _make_box_bm((14.0, 0.4, 6.5), (0.0, 4.5, 3.25)),
        mat_wall, obj_color=(0.45, 0.47, 0.50, 1.0), smooth=False, camrig_tag="architecture_enclosure",
    )
    car4, _ = build_sports_car(s4, "Car4")
    res4 = apply_and_audit_shot(s4, {
        "shot_id": "CAR_V2_ARCH2PT",
        "preset_id": "SPEC_ARCH_2PT",
        "framing_scale": "WS",
        "targets": [backdrop.name, car4.name],
        "indoor": True,
        "floor_z": 0.0,
        "frame_start": 1,
        "frame_end": 72,
        "motion": {"move_type": "LEVEL_DOLLY", "dolly_scale": 0.90},
    })
    assert res4["status"] == "PASSED" and res4["framing"]["vertical_tilt_deg"] < 0.5, res4
    _isolate_scene_rigs(s4)
    report["scenes"][s4.name] = {"arch_2pt": res4}

    s5 = bpy.data.scenes.new("05_Car_Montage_192f")
    bpy.context.window.scene = s5
    _configure_scene(s5, 192)
    _setup_lighting(s5)
    _add_track_environment(s5, "S5_Env")
    car5, _ = build_sports_car(s5, "Car5")

    sh_over = apply_and_audit_shot(s5, {
        "shot_id": "CAR_V2_M_OVER", "preset_id": "UNI_HIGH_OVERVIEW", "framing_scale": "WS",
        "targets": [car5.name], "floor_z": 0.0, "frame_start": 1, "frame_end": 64,
        "motion": {"move_type": "CRANE_DOWN", "orbit_deg": 35.0, "dolly_scale": 0.85},
    })
    sh_pov = apply_and_audit_shot(s5, {
        "shot_id": "CAR_V2_M_POV", "preset_id": "SPEC_ATTACHED_POV", "framing_scale": "WS",
        "targets": [car5.name], "cabin_mode": True, "pov_socket_local": [-0.36, -0.02, 1.03],
        "pov_anchor": "Car5_Steering_Wheel", "lens_mm": 24.0,
        "motion": {"move_type": "FOLLOW_SOCKET", "lens_end_mm": 28.0},
        "frame_start": 65, "frame_end": 128,
    })
    sh_arc = apply_and_audit_shot(s5, {
        "shot_id": "CAR_V2_M_ARC", "preset_id": "SPEC_ARC_PENDULUM", "framing_scale": "WS",
        "targets": [car5.name], "elevation_deg": 35.0, "floor_z": 0.0,
        "frame_start": 129, "frame_end": 192,
        "motion": {"move_type": "SWING_ARC", "orbit_deg": 45.0},
    })
    assert sh_over["status"] == "PASSED" and sh_pov["status"] == "PASSED" and sh_arc["status"] == "PASSED"

    for lbl, f_num, cname in (
        ("CUT_1_OVERVIEW", 1, sh_over["camera_name"]),
        ("CUT_2_COCKPIT_POV", 65, sh_pov["camera_name"]),
        ("CUT_3_ZENITH_ARC", 129, sh_arc["camera_name"]),
    ):
        mk = s5.timeline_markers.new(lbl, frame=f_num)
        mk.camera = bpy.data.objects[cname]
    s5.camera = bpy.data.objects[sh_over["camera_name"]]
    _isolate_scene_rigs(s5)
    report["scenes"][s5.name] = {"overview": sh_over, "pov": sh_pov, "zenith_arc": sh_arc}

    if args.export_previs:
        bpy.context.window.scene = s1
        exp_fl = export_previs_from_spec(
            s1, dict(s1_spec, resolution=[640, 360]), out_dir / "previs_first_last", include_aux_exr=True
        )
        bpy.context.window.scene = s3
        exp_mp4 = export_previs_from_spec(
            s3, dict(s3_chase_spec, frame_end=48), out_dir / "previs_continuous_mp4", include_aux_exr=False
        )
        report["exports"] = {"first_last_bridge": exp_fl, "continuous_mp4": exp_mp4}

    bpy.context.window.scene = s1
    blend_path = out_dir / "car_camrig_showcase_v2.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    report_path = out_dir / "car_showcase_v2_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("[CAR_SHOWCASE_V2] ALL 5 SCENES PASSED:", json.dumps({"blend": str(blend_path), "report": str(report_path)}))


if __name__ == "__main__":
    main()
