"""
Permanent Audit Regression Suite (v2.1.0) — turns all 7 audit_probes + medium findings
into mandatory Blender 5.3.0 CI gates.

Run:
  blender --background --factory-startup --python-exit-code 1 \
    --python tests/test_audit_regression_blender53.py
"""
from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bmesh
import bpy
from bpy_extras import anim_utils
from mathutils import Vector
from engine import assert_blender_runtime
from engine.camrig_mcp_entry import apply_and_audit_shot
from engine.camrig_registry import validate_shot_spec
from engine.camrig_render import configure_eevee_aux_passes_53
from engine.camrig_state import SceneTransaction
from export_previs import export_previs_from_spec


def reset_scene(f_end: int = 24) -> bpy.types.Scene:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.frame_start = 1
    sc.frame_end = f_end
    return sc


def add_box(
    scene: bpy.types.Scene,
    name: str,
    size: tuple[float, float, float],
    center: tuple[float, float, float],
    parent: bpy.types.Object | None = None,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector(center)
    if parent is not None:
        obj.parent = parent
    scene.collection.objects.link(obj)
    return obj


def _animate_y(obj: bpy.types.Object, y_end: float, f_end: int = 24) -> None:
    act = bpy.data.actions.new(f"ACT_MOVE_{obj.name}")
    slot = act.slots.new(id_type="OBJECT", name=obj.name)
    ad = obj.animation_data_create()
    ad.action = act
    ad.action_slot = slot
    cb = anim_utils.action_ensure_channelbag_for_slot(act, slot)
    fc = cb.fcurves.ensure("location", index=1)
    fc.keyframe_points.insert(1.0, 0.0)
    fc.keyframe_points.insert(float(f_end), y_end)
    fc.update()


def test_1_pov_upright_and_follows_host() -> None:
    sc = reset_scene(24)
    host = bpy.data.objects.new("Host_Car", None)
    sc.collection.objects.link(host)
    add_box(sc, "Chassis", (1.8, 4.2, 1.3), (0.0, 0.0, 0.65), parent=host)
    add_box(sc, "Steer", (0.36, 0.08, 0.36), (-0.32, -0.55, 0.88), parent=host)
    _animate_y(host, -10.0, 24)

    out = apply_and_audit_shot(sc, {
        "shot_id": "REG1_POV",
        "preset_id": "SPEC_ATTACHED_POV",
        "framing_scale": "WS",
        "targets": ["Host_Car"],
        "cabin_mode": True,
        "pov_socket_local": [-0.32, -0.05, 1.12],
        "pov_anchor": "Steer",
        "lens_mm": 24.0,
        "motion": {"move_type": "FOLLOW_SOCKET"},
        "frame_start": 1,
        "frame_end": 24,
    })
    assert out["status"] == "PASSED", out
    cam = bpy.data.objects[out["camera_name"]]
    dg = bpy.context.evaluated_depsgraph_get()
    sc.frame_set(1)
    dg.update()
    up_z = (cam.evaluated_get(dg).matrix_world.to_3x3() @ Vector((0.0, 1.0, 0.0))).normalized().z
    assert up_z > 0.9, f"POV camera still upside-down: up_z={up_z}"

    sc.frame_set(24)
    dg.update()
    cam_y24 = cam.evaluated_get(dg).matrix_world.translation.y
    assert abs(cam_y24 - (-10.05)) < 0.05, f"POV did not follow moving host: y24={cam_y24}"
    print("[REG] PASS test_1_pov_upright_and_follows_host")


def test_2_export_continuous_mp4() -> None:
    sc = reset_scene(12)
    add_box(sc, "Hero", (1.0, 1.0, 1.0), (0.0, 0.0, 0.5))
    spec = {
        "shot_id": "REG2_MP4",
        "preset_id": "UNI_HERO_THREE_QUARTER",
        "framing_scale": "FS",
        "targets": ["Hero"],
        "frame_start": 1,
        "frame_end": 12,
        "motion": {"move_type": "ORBIT_ARC", "orbit_deg": 20.0},
        "video_target": "CONTINUOUS_VIDEO_REF",
        "resolution": [640, 360],
    }
    res = apply_and_audit_shot(sc, spec)
    assert res["status"] == "PASSED", res
    manifest = export_previs_from_spec(sc, spec, Path(tempfile.mkdtemp()))
    mp4 = Path(manifest["exported_files"][0])
    assert mp4.exists() and mp4.stat().st_size > 1024, f"MP4 missing/empty: {manifest}"
    print("[REG] PASS test_2_export_continuous_mp4")


def test_3_escalate_preset_no_crash() -> None:
    sc = reset_scene(24)
    # 30m sealed vault around 10x8x12m building forces SPEC_ARCH_2PT to reach ESCALATE_PRESET
    add_box(sc, "Sealed_Vault", (30.0, 30.0, 30.0), (0.0, 0.0, 15.0))
    add_box(sc, "Building", (10.0, 8.0, 12.0), (0.0, 0.0, 6.0))
    out = apply_and_audit_shot(sc, {
        "shot_id": "REG3_ESC",
        "preset_id": "SPEC_ARCH_2PT",
        "framing_scale": "WS",
        "targets": ["Building"],
        "frame_start": 1,
        "frame_end": 24,
        "motion": {"move_type": "LEVEL_DOLLY"},
    })
    assert out["status"] == "BLOCKED_GEOMETRY", out
    assert any("ESCALATE(UNI_ESTABLISH_WIDE)" in h["action"] for h in out["fallback_history"]), out
    print("[REG] PASS test_3_escalate_preset_no_crash")


def test_4_roll_and_dynamic_dispatch() -> None:
    sc = reset_scene(24)
    add_box(sc, "Hero", (1.0, 1.0, 1.0), (0.0, 0.0, 0.5))
    r = apply_and_audit_shot(sc, {
        "shot_id": "REG4_ROLL",
        "preset_id": "UNI_HERO_THREE_QUARTER",
        "framing_scale": "FS",
        "targets": ["Hero"],
        "roll_deg": 8.0,
        "frame_start": 1,
        "frame_end": 24,
    })
    assert r["status"] == "PASSED", r
    roll_rad = bpy.data.objects["CAMRIG_REG4_ROLL_ROLL_CARRIER"].rotation_euler.z
    assert abs(roll_rad - math.radians(8.0)) < 1e-3, f"roll_deg ignored: {roll_rad}"

    sc2 = reset_scene(24)
    mover = add_box(sc2, "Mover", (0.6, 0.6, 1.7), (0.0, 0.0, 0.85))
    _animate_y(mover, -12.0, 24)
    rd = apply_and_audit_shot(sc2, {
        "shot_id": "REG4_DYN",
        "preset_id": "SPEC_TRACK_DYNAMIC",
        "framing_scale": "FS",
        "targets": ["Mover"],
        "motion": {"move_type": "CHASE"},
        "frame_start": 1,
        "frame_end": 24,
    })
    assert rd["status"] == "PASSED", rd
    dg = bpy.context.evaluated_depsgraph_get()
    sc2.frame_set(24)
    dg.update()
    root_y = bpy.data.objects["CAMRIG_REG4_DYN_ROOT"].evaluated_get(dg).matrix_world.translation.y
    assert abs(root_y - (-12.0)) < 0.2, f"SPEC_TRACK_DYNAMIC did not follow mover: root_y={root_y}"
    print("[REG] PASS test_4_roll_and_dynamic_dispatch")


def test_5_multi_frame_orbit_wall_caught() -> None:
    sc = reset_scene(24)
    add_box(sc, "Hero", (1.0, 1.0, 1.5), (0.0, 0.0, 0.75))
    add_box(sc, "Side_Wall", (0.4, 4.0, 4.0), (-2.2, -0.2, 2.0))
    res = apply_and_audit_shot(sc, {
        "shot_id": "REG5_WALL",
        "preset_id": "UNI_HERO_THREE_QUARTER",
        "framing_scale": "FS",
        "targets": ["Hero"],
        "azimuth_deg": 38.0,
        "motion": {"move_type": "ORBIT_ARC", "orbit_deg": -45.0},
        "frame_start": 1,
        "frame_end": 24,
    }, enable_fallback=False)
    assert res["status"] == "FAILED_ROLLED_BACK", f"Mid-orbit wall occlusion was missed: {res}"
    assert any("MULTI_FRAME_OCCLUSION" in f for f in res["gate_failures"]), res
    print("[REG] PASS test_5_multi_frame_orbit_wall_caught")


def test_6_strict_validation_and_gates() -> None:
    for bad in (
        {"shot_id": "B1", "preset_id": "SPEC_ARCH_2PT", "targets": ["X"], "frame_start": 1, "frame_end": 24, "extra": 1},
        {"shot_id": "B2", "preset_id": "SPEC_ARCH_2PT", "targets": ["X"], "frame_start": 1, "frame_end": 24, "roll_deg": 45.0},
        {"shot_id": "B3", "preset_id": "UNI_HERO_THREE_QUARTER", "targets": ["X"], "frame_start": 1, "frame_end": 24, "lens_mm": 4.0},
        {"shot_id": "B4", "preset_id": "UNI_HERO_THREE_QUARTER", "targets": ["X"], "frame_start": 1, "frame_end": 24, "resolution": [64, 64]},
        {"shot_id": "B5", "preset_id": "UNI_HERO_THREE_QUARTER", "targets": ["X"], "frame_start": 1, "frame_end": 24, "motion": {"dolly_scale": 0.05}},
    ):
        try:
            validate_shot_spec(bad)
            raise AssertionError(f"Should have rejected bad spec: {bad}")
        except ValueError:
            pass

    sc = reset_scene(24)
    add_box(sc, "MicroWatch", (0.04, 0.05, 0.015), (0.0, 0.0, 0.0075))
    r_micro = apply_and_audit_shot(sc, {
        "shot_id": "REG6_ARCH", "preset_id": "SPEC_ARCH_2PT", "framing_scale": "WS",
        "targets": ["MicroWatch"], "frame_start": 1, "frame_end": 24,
    }, enable_fallback=False)
    assert r_micro["status"] == "FAILED_ROLLED_BACK" and any("SCALE_PROFILE_DISALLOWED" in f for f in r_micro["gate_failures"]), r_micro

    sc2 = reset_scene(24)
    add_box(sc2, "Box", (1.2, 1.2, 1.2), (0.0, 0.0, 0.6))
    r_el = apply_and_audit_shot(sc2, {
        "shot_id": "REG6_EL", "preset_id": "UNI_HERO_THREE_QUARTER", "framing_scale": "FS",
        "targets": ["Box"], "elevation_deg": -5.0, "floor_z": 1.8, "frame_start": 1, "frame_end": 24,
    }, enable_fallback=False)
    assert r_el["status"] == "FAILED_ROLLED_BACK" and any("ELEVATION_DRIFT" in f for f in r_el["gate_failures"]), r_el
    print("[REG] PASS test_6_strict_validation_and_gates")


def test_7_ots_off_origin_dolly() -> None:
    sc = reset_scene(24)
    add_box(sc, "Speaker_A", (0.45, 0.28, 1.75), (20.0, 15.0, 0.875))
    add_box(sc, "Speaker_B", (0.45, 0.28, 1.75), (20.0, 17.2, 0.875))
    out = apply_and_audit_shot(sc, {
        "shot_id": "REG7_OTS",
        "preset_id": "SPEC_RELATIONAL_OTS",
        "framing_scale": "MCU",
        "targets": ["Speaker_A", "Speaker_B"],
        "target_posture": "standing",
        "ots_side": 1,
        "motion": {"move_type": "DOLLY_IN", "dolly_scale": 0.7},
        "frame_start": 1,
        "frame_end": 24,
    })
    assert out["status"] == "PASSED", out
    cam = bpy.data.objects[out["camera_name"]]
    dg = bpy.context.evaluated_depsgraph_get()
    speaker_b = Vector((20.0, 17.2, 1.5))
    sc.frame_set(1)
    dg.update()
    d1 = (cam.evaluated_get(dg).matrix_world.translation - speaker_b).length
    sc.frame_set(24)
    dg.update()
    d24 = (cam.evaluated_get(dg).matrix_world.translation - speaker_b).length
    assert d24 < d1, f"OTS DOLLY_IN moved away from Speaker_B! d1={d1:.3f}, d24={d24:.3f}"
    print("[REG] PASS test_7_ots_off_origin_dolly")


def test_8_preexisting_aux_effect_rollback() -> None:
    sc = reset_scene(24)
    pre = sc.compositor_effects.new("CAMRIG_AUX_PASSES")
    pre.enable_for_render = True
    pre_ptr = pre.as_pointer()
    with SceneTransaction(sc, shot_id="REG8_TX") as tx:
        configure_eevee_aux_passes_53(sc, tempfile.mkdtemp(), prefix="aux_", tx=tx)
        assert len(sc.compositor_effects) == 2
    assert len(sc.compositor_effects) == 1 and sc.compositor_effects[0].as_pointer() == pre_ptr
    assert sc.compositor_effects[0].enable_for_render is True
    print("[REG] PASS test_8_preexisting_aux_effect_rollback")


def main() -> None:
    runtime = assert_blender_runtime()
    print("[REG] Runtime:", json.dumps(runtime))
    test_1_pov_upright_and_follows_host()
    test_2_export_continuous_mp4()
    test_3_escalate_preset_no_crash()
    test_4_roll_and_dynamic_dispatch()
    test_5_multi_frame_orbit_wall_caught()
    test_6_strict_validation_and_gates()
    test_7_ots_off_origin_dolly()
    test_8_preexisting_aux_effect_rollback()
    print("[REG] ALL 8 AUDIT REGRESSION TESTS PASSED.")


if __name__ == "__main__":
    main()
