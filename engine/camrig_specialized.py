"""Specialized camera topology solvers & verification metrics (v2.1.0 Hardened)."""
from __future__ import annotations

import math
from typing import Any
import bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view
from .camrig_targets import get_evaluated_world_points


def measure_vertical_tilt_deg(
    scene: bpy.types.Scene,
    cam_eval: bpy.types.Object,
    datum: Vector,
) -> float:
    """Measure screen-space deviation (degrees) of a world-vertical segment from pure vertical."""
    p0 = world_to_camera_view(scene, cam_eval, datum)
    p1 = world_to_camera_view(scene, cam_eval, datum + Vector((0.0, 0.0, 1.0)))
    du = (p1.x - p0.x) * scene.render.resolution_x
    dv = (p1.y - p0.y) * scene.render.resolution_y
    if abs(dv) < 1e-6:
        return 90.0
    return round(abs(math.degrees(math.atan2(du, dv))), 3)


def measure_zenith_up_step_deg(
    scene: bpy.types.Scene,
    depsgraph: bpy.types.Depsgraph,
    rig: dict[str, bpy.types.Object],
    datum: Vector,
    dist: float,
    elevations_deg: list[float],
    orbit_deg: float = 45.0,
) -> float:
    """Measure max excess up-vector roll deviation across zenith sweep + yaw orbit."""
    cam_obj = rig["camera"]
    orig_pivot = rig["pivot"].location.copy()
    orig_root_rot = rig["root"].rotation_euler.copy()
    max_excess = 0.0
    try:
        prev_up: Vector | None = None
        prev_el: float | None = None
        for el_deg in elevations_deg:
            el = math.radians(el_deg)
            rig["pivot"].location = Vector((0.0, -math.cos(el) * dist, math.sin(el) * dist))
            depsgraph.update()
            cam_eval = cam_obj.evaluated_get(depsgraph)
            cur_up = (cam_eval.matrix_world.to_3x3() @ Vector((0.0, 1.0, 0.0))).normalized()
            if prev_up is not None and prev_el is not None:
                dot = max(-1.0, min(1.0, prev_up.dot(cur_up)))
                raw_step = math.degrees(math.acos(dot))
                expected_pitch = abs(el_deg - prev_el)
                max_excess = max(max_excess, abs(raw_step - expected_pitch))
            prev_up = cur_up
            prev_el = el_deg

        rig["pivot"].location = Vector((0.0, 0.0, dist))
        prev_up = None
        steps = 6
        for i in range(steps + 1):
            frac = i / steps
            rig["root"].rotation_euler.z = orig_root_rot.z + math.radians(orbit_deg * frac)
            depsgraph.update()
            cam_eval = cam_obj.evaluated_get(depsgraph)
            cur_up = (cam_eval.matrix_world.to_3x3() @ Vector((0.0, 1.0, 0.0))).normalized()
            if prev_up is not None:
                dot = max(-1.0, min(1.0, prev_up.dot(cur_up)))
                raw_step = math.degrees(math.acos(dot))
                expected = abs(orbit_deg) / steps
                max_excess = max(max_excess, abs(raw_step - expected))
            prev_up = cur_up
    finally:
        rig["pivot"].location = orig_pivot
        rig["root"].rotation_euler = orig_root_rot
        depsgraph.update()

    return round(max_excess, 3)


def solve_relational_ots(
    scene: bpy.types.Scene,
    depsgraph: bpy.types.Depsgraph,
    rig: dict[str, bpy.types.Object],
    fg_meshes: list[bpy.types.Object],
    bg_meshes: list[bpy.types.Object],
    lens_mm: float = 50.0,
    ots_side: int = 1,
    azimuth_nudge_deg: float = 0.0,
) -> dict[str, Any]:
    """
    Toric two-target Over-the-Shoulder solver with strict 180-degree hemisphere lock.
    RIG_ROOT is anchored at aim_pt so DOLLY_IN always moves toward the dialogue subject (Fix #7).
    """
    side = 1.0 if ots_side >= 0 else -1.0
    _, a_center, _, a_min, a_max = get_evaluated_world_points(fg_meshes, depsgraph)
    _, b_center, _, b_min, b_max = get_evaluated_world_points(bg_meshes, depsgraph)

    h_a = max(a_max.z - a_min.z, 1e-4)
    h_b = max(b_max.z - b_min.z, 1e-4)
    a_shoulder = Vector((a_center.x, a_center.y, a_min.z + 0.80 * h_a))
    b_eye = Vector((b_center.x, b_center.y, b_min.z + 0.90 * h_b))

    line = Vector((b_center.x - a_center.x, b_center.y - a_center.y, 0.0))
    spacing = max(line.length, 0.5)
    line_dir = line.normalized() if line.length > 1e-5 else Vector((0.0, 1.0, 0.0))
    hemi_normal = Vector((line_dir.y, -line_dir.x, 0.0)).normalized() * side

    d_back = max(0.90, min(1.25, spacing * 0.45))
    d_lat = max(0.48, min(0.80, spacing * 0.28))
    if abs(azimuth_nudge_deg) > 1e-3:
        d_lat += math.tan(math.radians(abs(azimuth_nudge_deg))) * 0.35

    cam_z = a_min.z + 0.88 * h_a
    cam_pos = Vector((a_center.x, a_center.y, cam_z)) - line_dir * d_back + hemi_normal * d_lat
    aim_pt = b_eye.lerp(a_shoulder, 0.22)

    cam_obj = rig["camera"]
    cam_data = cam_obj.data
    cam_data.lens = float(lens_mm)
    cam_data.sensor_fit = "AUTO"
    cam_data.shift_x = 0.0
    cam_data.shift_y = 0.0

    rig["root"].location = aim_pt
    rig["pivot"].location = cam_pos - aim_pt
    rig["aim_target"].location = aim_pt
    depsgraph.update()

    cam_eval = cam_obj.evaluated_get(depsgraph)
    ndc_a = world_to_camera_view(scene, cam_eval, a_shoulder)
    ndc_b = world_to_camera_view(scene, cam_eval, b_eye)

    bg_pts, _, _, _, _ = get_evaluated_world_points(
        bg_meshes, depsgraph, z_slice=(0.65, 1.03), use_vertex_filter=True
    )
    bg_ndcs = [world_to_camera_view(scene, cam_eval, p) for p in bg_pts]
    us = [v.x for v in bg_ndcs]
    vs = [v.y for v in bg_ndcs]
    zs = [v.z for v in bg_ndcs]

    screen_sep = abs(ndc_b.x - ndc_a.x)
    depth_ratio = ndc_b.z / max(ndc_a.z, 1e-4)
    cam_world = cam_eval.matrix_world.translation
    to_cam = (cam_world - aim_pt).normalized()
    actual_el = math.degrees(math.asin(max(-1.0, min(1.0, to_cam.z))))

    cam_rel = cam_world - a_center
    signed_side = 1 if cam_rel.dot(Vector((line_dir.y, -line_dir.x, 0.0))) >= 0 else -1

    return {
        "distance_m": round((cam_world - b_eye).length, 4),
        "camera_z_m": round(cam_world.z, 4),
        "lens_mm": round(cam_data.lens, 2),
        "actual_elevation_deg": round(actual_el, 2),
        "floor_constrained": False,
        "u_min": round(min(us), 4),
        "u_max": round(max(us), 4),
        "v_min": round(min(vs), 4),
        "v_max": round(max(vs), 4),
        "width_cov": round(max(us) - min(us), 4),
        "height_cov": round(max(vs) - min(vs), 4),
        "min_depth_z": round(min(zs), 4),
        "edge_clipped": bool(min(us) < 0.02 or max(us) > 0.98 or min(vs) < 0.02 or max(vs) > 0.98),
        "fg_depth_z": round(ndc_a.z, 4),
        "bg_depth_z": round(ndc_b.z, 4),
        "fg_bg_depth_ratio": round(depth_ratio, 3),
        "screen_separation": round(screen_sep, 4),
        "ots_eye_uv": [round(ndc_b.x, 4), round(ndc_b.y, 4)],
        "ots_signed_side": signed_side,
        "eye_point": b_eye,
    }


def solve_attached_pov(
    scene: bpy.types.Scene,
    depsgraph: bpy.types.Depsgraph,
    rig: dict[str, bpy.types.Object],
    host_root: bpy.types.Object,
    host_meshes: list[bpy.types.Object],
    target_forward: Vector,
    lens_mm: float = 24.0,
    socket_local: tuple[float, float, float] | None = None,
    pov_anchor_name: str | None = None,
    forward_axis: str = "AUTO",
) -> dict[str, Any]:
    """
    Socket-mounted POV solver dynamically bound to host_root via COPY_TRANSFORMS
    so FOLLOW_SOCKET tracks moving vehicles/characters without upside-down flips (Fix #1).
    """
    _, center, _, b_min, b_max = get_evaluated_world_points(host_meshes, depsgraph)
    host_eval = host_root.evaluated_get(depsgraph)

    if socket_local is not None:
        local_sock = Vector(socket_local)
    else:
        h = max(b_max.z - b_min.z, 1e-4)
        world_sock = Vector((center.x, center.y, b_min.z + 0.72 * h))
        mw = host_eval.matrix_world
        local_sock = (mw.inverted() @ world_sock) if abs(mw.determinant()) > 1e-8 else world_sock

    axis_map = {
        "AUTO": Vector((0.0, -1.0, 0.0)),
        "-Y": Vector((0.0, -1.0, 0.0)),
        "+Y": Vector((0.0, 1.0, 0.0)),
        "+X": Vector((1.0, 0.0, 0.0)),
        "-X": Vector((-1.0, 0.0, 0.0)),
    }
    local_fwd = axis_map.get(forward_axis, Vector((0.0, -1.0, 0.0)))
    local_look = local_sock + local_fwd * 8.0 + Vector((0.0, 0.0, -0.35))

    cam_obj = rig["camera"]
    cam_data = cam_obj.data
    cam_data.lens = float(lens_mm)
    cam_data.sensor_fit = "AUTO"
    cam_data.shift_x = 0.0
    cam_data.shift_y = 0.0

    for c in list(rig["root"].constraints):
        rig["root"].constraints.remove(c)
    c_copy = rig["root"].constraints.new(type="COPY_TRANSFORMS")
    c_copy.target = host_root

    rig["aim_target"].parent = rig["root"]
    rig["pivot"].location = local_sock
    rig["aim_target"].location = local_look
    depsgraph.update()

    cam_eval = cam_obj.evaluated_get(depsgraph)
    cam_world = cam_eval.matrix_world.translation
    aim_world = rig["aim_target"].evaluated_get(depsgraph).matrix_world.translation

    anchor_visible = False
    anchor_cov = 0.0
    min_anchor_z = 0.0
    if pov_anchor_name:
        anchor_obj = bpy.data.objects.get(pov_anchor_name)
        if anchor_obj is not None:
            a_pts, _, _, _, _ = get_evaluated_world_points([anchor_obj], depsgraph)
            a_ndcs = [world_to_camera_view(scene, cam_eval, p) for p in a_pts]
            in_front = [v for v in a_ndcs if v.z > cam_data.clip_start * 1.1]
            if in_front:
                min_anchor_z = min(v.z for v in in_front)
                u_lo = max(0.0, min(v.x for v in in_front))
                u_hi = min(1.0, max(v.x for v in in_front))
                v_lo = max(0.0, min(v.y for v in in_front))
                v_hi = min(1.0, max(v.y for v in in_front))
                anchor_cov = max(0.0, (u_hi - u_lo)) * max(0.0, (v_hi - v_lo))
                anchor_visible = (u_hi > u_lo and v_hi > v_lo and anchor_cov >= 0.02)

    cam_up_z = (cam_eval.matrix_world.to_3x3() @ Vector((0.0, 1.0, 0.0))).normalized().z
    return {
        "distance_m": round((aim_world - cam_world).length, 4),
        "camera_z_m": round(cam_world.z, 4),
        "lens_mm": round(cam_data.lens, 2),
        "actual_elevation_deg": 0.0,
        "floor_constrained": False,
        "u_min": 0.0,
        "u_max": 1.0,
        "v_min": 0.0,
        "v_max": 1.0,
        "width_cov": 1.0,
        "height_cov": 1.0,
        "min_depth_z": round(min_anchor_z, 4),
        "edge_clipped": False,
        "pov_anchor_visible": anchor_visible,
        "pov_anchor_area_cov": round(anchor_cov, 4),
        "cam_up_world_z": round(cam_up_z, 4),
    }
