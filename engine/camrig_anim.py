"""Blender 5.3.0 Slotted Action writer with consistent relative deltas & floor-safe dolly."""
from __future__ import annotations

import math
import bpy
from bpy_extras import anim_utils
from .camrig_state import SceneTransaction


def write_slotted_camera_move(
    shot_id: str,
    rig: dict[str, bpy.types.Object],
    frame_start: int,
    frame_end: int,
    orbit_deg: float = 0.0,
    dolly_scale: float = 1.0,
    roll_delta_deg: float = 0.0,
    lens_end_mm: float | None = None,
    floor_z: float | None = None,
    floor_clearance_m: float = 0.15,
    interpolation: str = "LINEAR",
    tx: SceneTransaction | None = None,
) -> bpy.types.Action:
    """
    Write multi-slot Blender 5.3.0 Layered Action animating RIG_ROOT (orbit),
    MOVE_PIVOT (floor-safe dolly), ROLL_CARRIER (relative local-Z roll),
    and CAMERA datablock (lens).
    """
    action_name = f"ACT_CAMRIG_{shot_id}"
    old_act = bpy.data.actions.get(action_name)
    if old_act is not None:
        bpy.data.actions.remove(old_act)

    action = bpy.data.actions.new(name=action_name)
    if tx is not None:
        tx.track_created_action(action.name)

    slot_map: dict[tuple[str, str], bpy.types.ActionSlot] = {}

    def bind_and_key(
        id_block: bpy.types.ID,
        id_type: str,
        data_path: str,
        index: int,
        keyframes: list[tuple[int, float]],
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

    z0 = rig["root"].rotation_euler.z
    bind_and_key(
        rig["root"],
        "OBJECT",
        "rotation_euler",
        2,
        [(frame_start, z0), (frame_end, z0 + math.radians(orbit_deg))],
    )

    if abs(dolly_scale - 1.0) > 1e-3:
        p0 = rig["pivot"].location.copy()
        p1 = p0 * dolly_scale
        if floor_z is not None:
            min_local_z = (floor_z + floor_clearance_m) - rig["root"].location.z
            if p1.z < min_local_z:
                p1.z = min_local_z
        for axis_idx in range(3):
            bind_and_key(
                rig["pivot"],
                "OBJECT",
                "location",
                axis_idx,
                [(frame_start, p0[axis_idx]), (frame_end, p1[axis_idx])],
            )

    if abs(roll_delta_deg) > 1e-3:
        r0 = rig["roll_carrier"].rotation_euler.z
        bind_and_key(
            rig["roll_carrier"],
            "OBJECT",
            "rotation_euler",
            2,
            [(frame_start, r0), (frame_end, r0 + math.radians(roll_delta_deg))],
        )

    cam_data = rig["camera"].data
    end_lens = cam_data.lens if lens_end_mm is None else float(lens_end_mm)
    bind_and_key(
        cam_data,
        "CAMERA",
        "lens",
        0,
        [(frame_start, cam_data.lens), (frame_end, end_lens)],
    )

    return action
