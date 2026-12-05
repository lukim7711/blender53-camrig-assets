"""Dynamic multi-frame camera rigs (TOPO_TRACK_DYNAMIC, TOPO_ARC_PENDULUM) & swept audit."""
from __future__ import annotations

import math
from typing import Any
import bpy
from bpy_extras import anim_utils
from mathutils import Vector
from .camrig_audit import audit_camera_occlusion
from .camrig_state import SceneTransaction
from .camrig_targets import get_evaluated_world_points


def _bind_slot_fcurve(
    action: bpy.types.Action,
    slot_map: dict[tuple[str, str], bpy.types.ActionSlot],
    id_block: bpy.types.ID,
    id_type: str,
    data_path: str,
    index: int,
    keyframes: list[tuple[int, float]],
    interpolation: str = "LINEAR",
) -> None:
    key = (id_type, id_block.name)
    slot = slot_map.get(key)
    if slot is None:
        slot = action.slots.new(id_type=id_type, name=id_block.name)
        slot_map[key] = slot

    ad = id_block.animation_data_create()
    ad.action = action
    ad.action_slot = slot

    cb = anim_utils.action_ensure_channelbag_for_slot(action, slot)
    fc = cb.fcurves.ensure(data_path, index=index)
    for frame, val in keyframes:
        kp = fc.keyframe_points.insert(frame=float(frame), value=float(val))
        kp.interpolation = interpolation
    fc.update()


def solve_track_dynamic_animation(
    scene: bpy.types.Scene,
    shot_id: str,
    rig: dict[str, bpy.types.Object],
    mesh_targets: list[bpy.types.Object],
    frame_start: int,
    frame_end: int,
    distance_m: float = 4.5,
    elevation_deg: float = 18.0,
    azimuth_deg: float = 35.0,
    lead_distance_m: float = 0.6,
    sample_count: int = 13,
    tx: SceneTransaction | None = None,
) -> dict[str, Any]:
    """
    Sample moving target trajectory across [frame_start, frame_end], compute smoothed
    velocity lead-room on AIM_TARGET, and keyframe RIG_ROOT + AIM_TARGET + MOVE_PIVOT
    into a unified Blender 5.3 Slotted Action.
    """
    orig_frame = scene.frame_current
    frames = sorted(
        set(
            int(round(frame_start + (frame_end - frame_start) * i / max(sample_count - 1, 1)))
            for i in range(sample_count)
        )
    )

    centers: list[Vector] = []
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for f in frames:
        scene.frame_set(f)
        depsgraph.update()
        _, c, _, _, _ = get_evaluated_world_points(mesh_targets, depsgraph)
        centers.append(c.copy())

    aim_points: list[Vector] = []
    root_points: list[Vector] = []
    for i, c in enumerate(centers):
        if i == 0:
            vel = centers[min(1, len(centers) - 1)] - c
        elif i == len(centers) - 1:
            vel = c - centers[max(0, i - 1)]
        else:
            vel = (centers[i + 1] - centers[i - 1]) * 0.5
        vel.z = 0.0
        lead = vel.normalized() * lead_distance_m if vel.length > 1e-4 else Vector((0.0, 0.0, 0.0))
        root_points.append(c)
        aim_points.append(c + lead)

    action_name = f"ACT_CAMRIG_{shot_id}"
    old_act = bpy.data.actions.get(action_name)
    if old_act is not None:
        bpy.data.actions.remove(old_act)
    action = bpy.data.actions.new(name=action_name)
    if tx is not None:
        tx.track_created_action(action.name)

    slot_map: dict[tuple[str, str], bpy.types.ActionSlot] = {}
    for axis_idx in range(3):
        _bind_slot_fcurve(
            action, slot_map, rig["root"], "OBJECT", "location", axis_idx,
            [(f, p[axis_idx]) for f, p in zip(frames, root_points)],
            interpolation="LINEAR",
        )
        _bind_slot_fcurve(
            action, slot_map, rig["aim_target"], "OBJECT", "location", axis_idx,
            [(f, p[axis_idx]) for f, p in zip(frames, aim_points)],
            interpolation="LINEAR",
        )

    el = math.radians(elevation_deg)
    az = math.radians(azimuth_deg)
    offset = Vector((
        math.cos(el) * math.sin(az) * distance_m,
        -math.cos(el) * math.cos(az) * distance_m,
        math.sin(el) * distance_m,
    ))
    rig["pivot"].location = offset
    _bind_slot_fcurve(
        action, slot_map, rig["camera"].data, "CAMERA", "lens", 0,
        [(frame_start, rig["camera"].data.lens), (frame_end, rig["camera"].data.lens)],
        interpolation="LINEAR",
    )

    scene.frame_set(orig_frame)
    depsgraph.update()
    return {
        "sampled_frames": len(frames),
        "distance_m": round(distance_m, 4),
        "elevation_deg": elevation_deg,
        "lead_distance_m": lead_distance_m,
        "action_name": action.name,
        "action_slots": len(action.slots),
    }


def solve_arc_pendulum_animation(
    scene: bpy.types.Scene,
    shot_id: str,
    rig: dict[str, bpy.types.Object],
    datum: Vector,
    frame_start: int,
    frame_end: int,
    distance_m: float = 3.5,
    el_start_deg: float = 30.0,
    el_end_deg: float = 90.0,
    orbit_deg: float = 45.0,
    sample_count: int = 13,
    tx: SceneTransaction | None = None,
) -> dict[str, Any]:
    """
    Animate MOVE_PIVOT along a vertical arc (e.g. 30 deg -> 90 deg zenith)
    combined with yaw orbit on RIG_ROOT while UP_POLE stays parented to RIG_ROOT.
    Verifies smooth up-vector continuity across all sampled frames.
    """
    orig_frame = scene.frame_current
    frames = sorted(
        set(
            int(round(frame_start + (frame_end - frame_start) * i / max(sample_count - 1, 1)))
            for i in range(sample_count)
        )
    )

    rig["root"].location = datum
    rig["aim_target"].location = datum
    rig["up_pole"].location = Vector((0.0, 100.0, 0.0))

    action_name = f"ACT_CAMRIG_{shot_id}"
    old_act = bpy.data.actions.get(action_name)
    if old_act is not None:
        bpy.data.actions.remove(old_act)
    action = bpy.data.actions.new(name=action_name)
    if tx is not None:
        tx.track_created_action(action.name)

    slot_map: dict[tuple[str, str], bpy.types.ActionSlot] = {}
    pivot_keys: list[tuple[int, Vector]] = []
    yaw_keys: list[tuple[int, float]] = []

    for i, f in enumerate(frames):
        t = i / max(len(frames) - 1, 1)
        el = math.radians(el_start_deg + (el_end_deg - el_start_deg) * t)
        pivot_keys.append((f, Vector((0.0, -math.cos(el) * distance_m, math.sin(el) * distance_m))))
        yaw_keys.append((f, math.radians(orbit_deg * t)))

    for axis_idx in range(3):
        _bind_slot_fcurve(
            action, slot_map, rig["pivot"], "OBJECT", "location", axis_idx,
            [(f, p[axis_idx]) for f, p in pivot_keys],
            interpolation="LINEAR",
        )
    _bind_slot_fcurve(
        action, slot_map, rig["root"], "OBJECT", "rotation_euler", 2,
        yaw_keys,
        interpolation="LINEAR",
    )
    _bind_slot_fcurve(
        action, slot_map, rig["camera"].data, "CAMERA", "lens", 0,
        [(frame_start, rig["camera"].data.lens), (frame_end, rig["camera"].data.lens)],
        interpolation="LINEAR",
    )

    depsgraph = bpy.context.evaluated_depsgraph_get()
    cam_obj = rig["camera"]
    max_excess_deg = 0.0
    prev_up: Vector | None = None
    prev_el: float | None = None
    prev_yaw: float | None = None
    for i, f in enumerate(frames):
        t = i / max(len(frames) - 1, 1)
        cur_el = el_start_deg + (el_end_deg - el_start_deg) * t
        cur_yaw = orbit_deg * t
        scene.frame_set(f)
        depsgraph.update()
        cam_eval = cam_obj.evaluated_get(depsgraph)
        cur_up = (cam_eval.matrix_world.to_3x3() @ Vector((0.0, 1.0, 0.0))).normalized()
        if prev_up is not None and prev_el is not None and prev_yaw is not None:
            dot = max(-1.0, min(1.0, prev_up.dot(cur_up)))
            raw_step = math.degrees(math.acos(dot))
            expected_bound = math.hypot(cur_el - prev_el, cur_yaw - prev_yaw)
            excess = max(0.0, raw_step - expected_bound)
            max_excess_deg = max(max_excess_deg, excess)
        prev_up = cur_up
        prev_el = cur_el
        prev_yaw = cur_yaw

    scene.frame_set(orig_frame)
    depsgraph.update()
    return {
        "sampled_frames": len(frames),
        "el_range_deg": [el_start_deg, el_end_deg],
        "orbit_deg": orbit_deg,
        "max_up_vector_step_deg": round(max_excess_deg, 3),
        "action_name": action.name,
        "action_slots": len(action.slots),
    }


def audit_multi_frame_sequence(
    scene: bpy.types.Scene,
    cam_obj: bpy.types.Object,
    mesh_targets: list[bpy.types.Object],
    frame_start: int,
    frame_end: int,
    sample_count: int = 9,
    min_visibility_ratio: float = 0.78,
    clearance_radius_m: float = 0.15,
) -> dict[str, Any]:
    """Audit occlusion & clearance across evenly spaced frames of an animated shot."""
    orig_frame = scene.frame_current
    frames = sorted(
        set(
            int(round(frame_start + (frame_end - frame_start) * i / max(sample_count - 1, 1)))
            for i in range(sample_count)
        )
    )
    depsgraph = bpy.context.evaluated_depsgraph_get()
    per_frame: list[dict[str, Any]] = []
    passing = 0

    for f in frames:
        scene.frame_set(f)
        depsgraph.update()
        aud = audit_camera_occlusion(
            scene=scene,
            depsgraph=depsgraph,
            cam_obj=cam_obj,
            mesh_targets=mesh_targets,
            clearance_radius_m=clearance_radius_m,
        )
        ok = (
            float(aud["visibility_ratio"]) >= min_visibility_ratio
            and not aud["inside_objects"]
            and not aud["clearance_hits"]
        )
        if ok:
            passing += 1
        per_frame.append({"frame": f, "passed": ok, "vis": aud["visibility_ratio"], "hits": aud["clearance_hits"]})

    scene.frame_set(orig_frame)
    depsgraph.update()
    ratio = passing / max(len(frames), 1)
    return {
        "sampled_frames": len(frames),
        "passing_frames": passing,
        "passing_frame_ratio": round(ratio, 3),
        "frames": per_frame,
    }
