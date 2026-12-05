"""Asymmetric-aware iterative framing solver with relative azimuth & floor-safe optics."""
from __future__ import annotations

import math
import bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view


def _compute_aspect(scene: bpy.types.Scene) -> float:
    return (
        (scene.render.resolution_x * scene.render.pixel_aspect_x)
        / max(scene.render.resolution_y * scene.render.pixel_aspect_y, 1e-6)
    )


def _compute_ray_from_target_basis(
    target_forward: Vector,
    azimuth_deg: float,
    elevation_deg: float,
) -> tuple[Vector, Vector]:
    """
    Build unit ray from datum toward camera relative to target_forward
    (azimuth=0 looks straight at the subject's front face).
    Also returns the local horizontal forward vector for UP_POLE placement.
    """
    fwd = Vector((target_forward.x, target_forward.y, 0.0))
    if fwd.length < 1e-5:
        fwd = Vector((0.0, -1.0, 0.0))
    else:
        fwd.normalize()
    up = Vector((0.0, 0.0, 1.0))
    right = fwd.cross(up).normalized()

    az = math.radians(azimuth_deg)
    el = math.radians(elevation_deg)
    horiz_to_cam = (fwd * math.cos(az) + right * math.sin(az)).normalized()
    ray_dir = (horiz_to_cam * math.cos(el) + up * math.sin(el)).normalized()
    look_horiz = (-horiz_to_cam).normalized()
    return ray_dir, look_horiz


def _apply_pose_and_eval(
    scene: bpy.types.Scene,
    depsgraph: bpy.types.Depsgraph,
    rig: dict[str, bpy.types.Object],
    datum: Vector,
    ray_dir: Vector,
    dist: float,
    floor_z: float | None,
    floor_clearance_m: float,
    apply_2pt_shift: bool,
    aspect: float,
) -> tuple[bpy.types.Object, bool]:
    """Apply pivot offset (with floor clamp), optional 2pt shift, and return fresh cam_eval."""
    cam_obj = rig["camera"]
    cam_data = cam_obj.data
    local_offset = ray_dir * dist
    floor_constrained = False

    if floor_z is not None:
        min_local_z = (floor_z + floor_clearance_m) - datum.z
        if local_offset.z < min_local_z:
            local_offset.z = min_local_z
            floor_constrained = True

    rig["pivot"].location = local_offset

    if apply_2pt_shift:
        cam_data.shift_y = 0.0
        flat_fwd = Vector((-local_offset.x, -local_offset.y, 0.0))
        yaw = math.atan2(-flat_fwd.x, flat_fwd.y) if flat_fwd.length > 1e-5 else 0.0
        rig["aim_carrier"].rotation_euler = (math.radians(90.0), 0.0, yaw)

    depsgraph.update()
    cam_eval = cam_obj.evaluated_get(depsgraph)

    if apply_2pt_shift:
        ndc_datum = world_to_camera_view(scene, cam_eval, datum)
        sy = ndc_datum.y - 0.5
        if cam_data.sensor_fit == "HORIZONTAL" or (
            cam_data.sensor_fit == "AUTO" and aspect > 1.0
        ):
            sy /= aspect
        cam_data.shift_y = max(-0.45, min(0.45, sy))
        depsgraph.update()
        cam_eval = cam_obj.evaluated_get(depsgraph)

    return cam_eval, floor_constrained


def solve_iterative_framing(
    scene: bpy.types.Scene,
    depsgraph: bpy.types.Depsgraph,
    rig: dict[str, bpy.types.Object],
    pts: list[Vector],
    datum: Vector,
    target_forward: Vector,
    azimuth_deg: float,
    elevation_deg: float,
    lens_mm: float,
    lens_min_mm: float = 18.0,
    target_fill: float = 0.70,
    edge_margin_min: float = 0.04,
    floor_z: float | None = 0.0,
    floor_clearance_m: float = 0.20,
    apply_2pt_shift: bool = False,
    iterations: int = 10,
) -> dict[str, float | bool]:
    """
    Iteratively solve exact camera distance using actual projected span (max-min)
    plus edge-margin enforcement, smooth floor-safe lens widening, and final pose sync.
    """
    cam_obj = rig["camera"]
    cam_data = cam_obj.data
    active_lens = float(lens_mm)
    cam_data.lens = active_lens
    cam_data.sensor_fit = "AUTO"
    cam_data.shift_x = 0.0
    cam_data.shift_y = 0.0

    ray_dir, look_horiz = _compute_ray_from_target_basis(target_forward, azimuth_deg, elevation_deg)
    aspect = _compute_aspect(scene)

    half_sensor = cam_data.sensor_width * 0.5
    if aspect >= 1.0:
        tan_half_min = (half_sensor / aspect) / max(active_lens, 1.0)
    else:
        tan_half_min = (half_sensor * aspect) / max(active_lens, 1.0)

    radius = max((p - datum).length for p in pts)
    dist = max(radius / max(target_fill * tan_half_min, 1e-3), cam_data.clip_start * 3.0)

    rig["root"].location = datum
    rig["aim_target"].location = datum
    rig["up_pole"].location = look_horiz * 100.0

    floor_constrained = False
    for _ in range(iterations):
        cam_eval, is_floor_clamped = _apply_pose_and_eval(
            scene, depsgraph, rig, datum, ray_dir, dist,
            floor_z, floor_clearance_m, apply_2pt_shift, aspect,
        )
        if is_floor_clamped:
            floor_constrained = True
            # Gently widen lens (max 15% per step) to pull camera closer and preserve low-angle pitch
            if ray_dir.z < -1e-4 and active_lens > lens_min_mm + 0.5:
                active_lens = max(lens_min_mm, active_lens * 0.85)
                cam_data.lens = active_lens
                depsgraph.update()
                cam_eval = cam_obj.evaluated_get(depsgraph)

        ndcs = [world_to_camera_view(scene, cam_eval, p) for p in pts]
        min_z = min(v.z for v in ndcs)
        if min_z <= cam_data.clip_start * 1.25:
            dist *= 1.6
            continue

        u_min = min(v.x for v in ndcs)
        u_max = max(v.x for v in ndcs)
        v_min = min(v.y for v in ndcs)
        v_max = max(v.y for v in ndcs)
        span_u = u_max - u_min
        span_v = v_max - v_min
        cur_fill = max(span_u, span_v)

        scale_factor = (cur_fill / target_fill) if cur_fill > 1e-4 else 1.0
        overflow = max(
            edge_margin_min - u_min,
            u_max - (1.0 - edge_margin_min),
            edge_margin_min - v_min,
            v_max - (1.0 - edge_margin_min),
            0.0,
        )
        if overflow > 0.0:
            scale_factor = max(scale_factor, 1.0 + overflow * 2.0)

        # Damped update prevents oscillation
        step_scale = max(0.55, min(1.8, scale_factor))
        if abs(step_scale - 1.0) < 0.005:
            break
        dist *= step_scale

    # Mandatory final pose sync so reported distance_m matches evaluated camera 100%
    cam_eval, final_floor_clamped = _apply_pose_and_eval(
        scene, depsgraph, rig, datum, ray_dir, dist,
        floor_z, floor_clearance_m, apply_2pt_shift, aspect,
    )
    floor_constrained = floor_constrained or final_floor_clamped

    final_ndcs = [world_to_camera_view(scene, cam_eval, p) for p in pts]
    us = [v.x for v in final_ndcs]
    vs = [v.y for v in final_ndcs]
    zs = [v.z for v in final_ndcs]

    cam_world = cam_eval.matrix_world.translation
    actual_dist = (cam_world - datum).length
    to_cam = (cam_world - datum).normalized()
    actual_el_deg = math.degrees(math.asin(max(-1.0, min(1.0, to_cam.z))))

    return {
        "distance_m": round(actual_dist, 4),
        "camera_z_m": round(cam_world.z, 4),
        "lens_mm": round(cam_data.lens, 2),
        "actual_elevation_deg": round(actual_el_deg, 2),
        "floor_constrained": floor_constrained,
        "u_min": round(min(us), 4),
        "u_max": round(max(us), 4),
        "v_min": round(min(vs), 4),
        "v_max": round(max(vs), 4),
        "width_cov": round(max(us) - min(us), 4),
        "height_cov": round(max(vs) - min(vs), 4),
        "min_depth_z": round(min(zs), 4),
        "edge_clipped": bool(
            min(us) < edge_margin_min * 0.5
            or max(us) > 1.0 - edge_margin_min * 0.5
            or min(vs) < edge_margin_min * 0.5
            or max(vs) > 1.0 - edge_margin_min * 0.5
        ),
    }
