"""Idempotent 4-tier camera rig builder for all 7 topologies (Blender 5.3.0)."""
from __future__ import annotations

import math
import bpy
from .camrig_state import SceneTransaction

SUPPORTED_TOPOLOGIES = {
    "TOPO_BASE_TRACK",
    "TOPO_ARCH_2PT",
    "TOPO_RELATIONAL_OTS",
    "TOPO_ZENITH_POLE",
    "TOPO_ATTACHED_POV",
    "TOPO_TRACK_DYNAMIC",
    "TOPO_ARC_PENDULUM",
}


def _ensure_collection(scene: bpy.types.Scene, name: str) -> bpy.types.Collection:
    coll = bpy.data.collections.get(name)
    if coll is None:
        coll = bpy.data.collections.new(name)
        scene.collection.children.link(coll)
    return coll


def teardown_rig(shot_id: str) -> None:
    """Idempotently remove all objects and camera data for shot_id."""
    prefix = f"CAMRIG_{shot_id}_"
    obj_names = [o.name for o in bpy.data.objects if o.name.startswith(prefix)]
    for name in obj_names:
        obj = bpy.data.objects.get(name)
        if obj is not None:
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data is not None and data.users == 0 and isinstance(data, bpy.types.Camera):
                bpy.data.cameras.remove(data)


def build_decoupled_rig(
    scene: bpy.types.Scene,
    shot_id: str,
    topology: str = "TOPO_BASE_TRACK",
    tx: SceneTransaction | None = None,
) -> dict[str, bpy.types.Object]:
    """
    Construct the 4-tier decoupled rig:
    RIG_ROOT -> MOVE_PIVOT -> AIM_CARRIER -> ROLL_CARRIER -> CAMERA
    with UP_POLE parented to RIG_ROOT (fixes world-space roll spin during orbits).
    """
    if topology not in SUPPORTED_TOPOLOGIES:
        raise ValueError(f"Unsupported rig topology: {topology}. Valid: {sorted(SUPPORTED_TOPOLOGIES)}")

    teardown_rig(shot_id)
    coll = _ensure_collection(scene, "CameraRigs")
    p = f"CAMRIG_{shot_id}_"

    def make_empty(suffix: str, size: float = 0.25) -> bpy.types.Object:
        ob = bpy.data.objects.new(f"{p}{suffix}", None)
        ob.empty_display_type = "PLAIN_AXES"
        ob.empty_display_size = size
        coll.objects.link(ob)
        if tx is not None:
            tx.track_created_object(ob.name)
        return ob

    root = make_empty("ROOT", 0.4)
    pivot = make_empty("MOVE_PIVOT", 0.3)
    aim_carrier = make_empty("AIM_CARRIER", 0.25)
    roll_carrier = make_empty("ROLL_CARRIER", 0.2)
    aim_target = make_empty("AIM_TARGET", 0.3)
    up_pole = make_empty("UP_POLE", 0.3)

    cam_data = bpy.data.cameras.new(f"{p}CAMERA_DATA")
    cam_data.sensor_fit = "AUTO"
    cam_data.sensor_width = 36.0
    cam_obj = bpy.data.objects.new(f"{p}CAMERA", cam_data)
    coll.objects.link(cam_obj)
    if tx is not None:
        tx.track_created_object(cam_obj.name)

    pivot.parent = root
    aim_carrier.parent = pivot
    roll_carrier.parent = aim_carrier
    cam_obj.parent = roll_carrier
    up_pole.parent = root

    if topology in {"TOPO_BASE_TRACK", "TOPO_RELATIONAL_OTS", "TOPO_TRACK_DYNAMIC"}:
        c_track = aim_carrier.constraints.new(type="TRACK_TO")
        c_track.target = aim_target
        c_track.track_axis = "TRACK_NEGATIVE_Z"
        c_track.up_axis = "UP_Y"
    elif topology in {"TOPO_ZENITH_POLE", "TOPO_ARC_PENDULUM"}:
        c_damp = aim_carrier.constraints.new(type="DAMPED_TRACK")
        c_damp.target = aim_target
        c_damp.track_axis = "TRACK_NEGATIVE_Z"

        c_lock = aim_carrier.constraints.new(type="LOCKED_TRACK")
        c_lock.target = up_pole
        c_lock.track_axis = "TRACK_Y"
        c_lock.lock_axis = "LOCK_Z"
    elif topology == "TOPO_ARCH_2PT":
        aim_carrier.rotation_mode = "XYZ"
        aim_carrier.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    elif topology == "TOPO_ATTACHED_POV":
        c_damp = aim_carrier.constraints.new(type="DAMPED_TRACK")
        c_damp.target = aim_target
        c_damp.track_axis = "TRACK_NEGATIVE_Z"

    scene.camera = cam_obj
    return {
        "root": root,
        "pivot": pivot,
        "aim_carrier": aim_carrier,
        "roll_carrier": roll_carrier,
        "camera": cam_obj,
        "aim_target": aim_target,
        "up_pole": up_pole,
    }
