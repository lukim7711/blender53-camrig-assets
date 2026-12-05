"""
Phase 2 Dynamic & Multi-Shot Stress Suite (192 frames @ 24 fps = 8 s):
  D1: Walking character rounding a 90 deg corridor corner (SPEC_TRACK_DYNAMIC)
  D2: 3-shot dialogue cut sequence (WS -> OTS A -> Reverse OTS B, zero 180 deg flip)
  D3: Cluttered workshop with foreground occluder pillars (fallback ladder <= 3 steps)
  D4: Continuous 30 deg -> 90 deg zenith arc + 45 deg orbit (SPEC_ARC_PENDULUM, < 5 deg excess)
  D5: Forced impossible geometry rollback + headless First+Last bridge export smoke

Run:
  blender --background --factory-startup --python-exit-code 1 \
    --python tests/phase2_dynamic_stress_blender53.py -- --out-dir ./phase2_out
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bmesh
import bpy
from bpy_extras import anim_utils
from mathutils import Vector
from engine import assert_blender_runtime
from engine.camrig_dynamic import (
    audit_multi_frame_sequence,
    solve_arc_pendulum_animation,
    solve_track_dynamic_animation,
)
from engine.camrig_mcp_entry import apply_and_audit_shot
from engine.camrig_rigs import build_decoupled_rig
from engine.camrig_state import SceneTransaction
from export_previs import export_previs_from_spec


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="./phase2_out")
    return parser.parse_args(argv)


def reset_scene_192() -> bpy.types.Scene:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = 192
    scene.render.fps = 24
    return scene


def add_box(
    scene: bpy.types.Scene,
    name: str,
    size: tuple[float, float, float],
    center: tuple[float, float, float],
    tag: str | None = None,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector(center)
    scene.collection.objects.link(obj)
    if tag is not None:
        obj["camrig_tag"] = tag
    return obj


def animate_object_path_53(obj: bpy.types.Object, waypoints: list[tuple[int, Vector]]) -> None:
    act = bpy.data.actions.new(name=f"ACT_PATH_{obj.name}")
    slot = act.slots.new(id_type="OBJECT", name=obj.name)
    ad = obj.animation_data_create()
    ad.action = act
    ad.action_slot = slot
    cb = anim_utils.action_ensure_channelbag_for_slot(act, slot)
    for axis_idx in range(3):
        fc = cb.fcurves.ensure("location", index=axis_idx)
        for frame, pos in waypoints:
            kp = fc.keyframe_points.insert(frame=float(frame), value=float(pos[axis_idx]))
            kp.interpolation = "LINEAR"
        fc.update()


def record(results: list[dict], failures: list[str], name: str, passed: bool, detail: dict) -> None:
    if not passed:
        failures.append(f"{name}: {detail}")
    print(f"[PHASE2] {'PASS' if passed else 'FAIL'} {name} | {json.dumps(detail)}")
    results.append({"case": name, "passed": passed, **detail})


def run_d1_corridor_corner(results: list[dict], failures: list[str]) -> None:
    scene = reset_scene_192()
    add_box(scene, "Floor", (30.0, 30.0, 0.05), (0.0, 0.0, -0.025))
    add_box(scene, "Corridor_BackWall", (16.0, 0.2, 3.0), (4.0, 8.0, 1.5))
    walker = add_box(scene, "Walker_Hero", (0.45, 0.30, 1.75), (0.0, 0.0, 0.875))
    animate_object_path_53(
        walker,
        [
            (1, Vector((0.0, 0.0, 0.875))),
            (96, Vector((0.0, 5.0, 0.875))),
            (192, Vector((5.0, 5.0, 0.875))),
        ],
    )

    with SceneTransaction(scene, shot_id="D1_TRACK") as tx:
        rig = build_decoupled_rig(scene, "D1_TRACK", topology="TOPO_TRACK_DYNAMIC", tx=tx)
        rig["camera"].data.lens = 35.0
        rig["camera"].data.clip_start = 0.05
        rig["camera"].data.clip_end = 500.0
        dyn = solve_track_dynamic_animation(
            scene, "D1_TRACK", rig, [walker], 1, 192,
            distance_m=4.2, elevation_deg=16.0, azimuth_deg=35.0, tx=tx,
        )
        aud = audit_multi_frame_sequence(scene, rig["camera"], [walker], 1, 192, sample_count=9)
        ok = aud["passing_frame_ratio"] >= 0.95 and dyn["action_slots"] >= 3
        if ok:
            tx.commit()
    record(results, failures, "D1_TRACK_DYNAMIC_192F", ok, {
        "passing_frame_ratio": aud["passing_frame_ratio"],
        "action_slots": dyn["action_slots"],
    })


def run_d2_three_shot_dialogue(results: list[dict], failures: list[str]) -> None:
    scene = reset_scene_192()
    add_box(scene, "Floor", (12.0, 12.0, 0.05), (0.0, 0.0, -0.025))
    add_box(scene, "Actor_A", (0.45, 0.28, 1.75), (0.0, -1.1, 0.875))
    add_box(scene, "Actor_B", (0.45, 0.28, 1.75), (0.0, 1.1, 0.875))

    ws = apply_and_audit_shot(scene, {
        "shot_id": "D2_WS", "preset_id": "UNI_ESTABLISH_WIDE", "framing_scale": "WS",
        "targets": ["Actor_A", "Actor_B"], "frame_start": 1, "frame_end": 64,
    })
    ots_a = apply_and_audit_shot(scene, {
        "shot_id": "D2_OTS_A", "preset_id": "SPEC_RELATIONAL_OTS", "framing_scale": "MCU",
        "targets": ["Actor_A", "Actor_B"], "target_posture": "standing", "ots_side": 1,
        "frame_start": 65, "frame_end": 128,
    })
    ots_b = apply_and_audit_shot(scene, {
        "shot_id": "D2_OTS_B", "preset_id": "SPEC_RELATIONAL_OTS", "framing_scale": "MCU",
        "targets": ["Actor_B", "Actor_A"], "target_posture": "standing", "ots_side": -1,
        "frame_start": 129, "frame_end": 192,
    })

    same_side = False
    if ots_a["status"] == "PASSED" and ots_b["status"] == "PASSED":
        dg = bpy.context.evaluated_depsgraph_get()
        xa = bpy.data.objects[ots_a["camera_name"]].evaluated_get(dg).matrix_world.translation.x
        xb = bpy.data.objects[ots_b["camera_name"]].evaluated_get(dg).matrix_world.translation.x
        same_side = (xa * xb) > 0.0

    ok = (ws["status"] == "PASSED" and ots_a["status"] == "PASSED" and ots_b["status"] == "PASSED" and same_side)
    record(results, failures, "D2_DIALOGUE_3SHOT_180LOCK", ok, {
        "ws": ws["status"], "ots_a": ots_a["status"], "ots_b": ots_b["status"], "same_180_side": same_side,
    })


def run_d3_workshop_pillars(results: list[dict], failures: list[str]) -> None:
    scene = reset_scene_192()
    add_box(scene, "Floor", (12.0, 12.0, 0.05), (0.0, 0.0, -0.025))
    add_box(scene, "Workbench_Prop", (0.9, 0.6, 0.8), (0.0, 0.0, 0.4))
    # Placed directly on the default +38 deg azimuth sightline (-X, -Y quadrant for -Y forward)
    add_box(scene, "Pillar_Blocker", (0.65, 0.65, 2.8), (-0.95, -1.25, 1.4))

    spec = {
        "shot_id": "D3_WORKSHOP",
        "preset_id": "UNI_HERO_THREE_QUARTER",
        "framing_scale": "FS",
        "targets": ["Workbench_Prop"],
        "frame_start": 1,
        "frame_end": 48,
        "motion": {"move_type": "ORBIT_ARC", "orbit_deg": 25.0},
        "video_target": "FIRST_LAST_BRIDGE",
    }
    out = apply_and_audit_shot(scene, spec)
    fb_steps = len(out.get("fallback_history", []))
    ok = (out["status"] == "PASSED" and float(out["occlusion"]["visibility_ratio"]) >= 0.80 and fb_steps >= 1)
    record(results, failures, "D3_WORKSHOP_PILLAR_FALLBACK", ok, {
        "status": out["status"],
        "vis": out["occlusion"]["visibility_ratio"],
        "fallback_events": fb_steps,
    })


def run_d4_zenith_arc_orbit(results: list[dict], failures: list[str]) -> None:
    scene = reset_scene_192()
    add_box(scene, "Floor", (10.0, 10.0, 0.05), (0.0, 0.0, -0.025))
    hero = add_box(scene, "Arc_Target", (0.8, 0.8, 0.8), (0.0, 0.0, 0.4))

    with SceneTransaction(scene, shot_id="D4_ARC") as tx:
        rig = build_decoupled_rig(scene, "D4_ARC", topology="TOPO_ARC_PENDULUM", tx=tx)
        rig["camera"].data.lens = 35.0
        rig["camera"].data.clip_start = 0.05
        rig["camera"].data.clip_end = 500.0
        arc = solve_arc_pendulum_animation(
            scene, "D4_ARC", rig, Vector((0.0, 0.0, 0.4)), 1, 192,
            distance_m=3.2, el_start_deg=30.0, el_end_deg=90.0, orbit_deg=45.0, tx=tx,
        )
        aud = audit_multi_frame_sequence(scene, rig["camera"], [hero], 1, 192, sample_count=9)
        ok = (arc["max_up_vector_step_deg"] < 5.0 and aud["passing_frame_ratio"] >= 0.95)
        if ok:
            tx.commit()
    record(results, failures, "D4_ARC_30_TO_90_ORBIT", ok, {
        "max_up_vector_step_deg": arc["max_up_vector_step_deg"],
        "passing_frame_ratio": aud["passing_frame_ratio"],
    })


def run_d5_rollback_and_export(out_dir: Path, results: list[dict], failures: list[str]) -> None:
    scene_box = reset_scene_192()
    add_box(scene_box, "Sealed_Vault", (2.0, 2.0, 2.0), (0.0, 0.0, 1.0))
    add_box(scene_box, "Trapped_Prop", (0.4, 0.4, 0.4), (0.0, 0.0, 1.0))
    res = apply_and_audit_shot(scene_box, {
        "shot_id": "D5_SEALED",
        "preset_id": "UNI_HERO_THREE_QUARTER",
        "framing_scale": "FS",
        "targets": ["Trapped_Prop"],
        "frame_start": 1,
        "frame_end": 24,
    })
    orphans = [o.name for o in bpy.data.objects if o.name.startswith("CAMRIG_D5_SEALED_")]
    vault_still_visible = not bpy.data.objects["Sealed_Vault"].hide_render
    ok_a = (res["status"] == "BLOCKED_GEOMETRY" and not orphans and vault_still_visible)
    record(results, failures, "D5A_BLOCKED_ROLLBACK_CLEAN", ok_a, {
        "status": res["status"], "orphans": len(orphans), "vault_restored": vault_still_visible,
    })

    scene_exp = reset_scene_192()
    add_box(scene_exp, "Floor", (12.0, 12.0, 0.05), (0.0, 0.0, -0.025))
    add_box(scene_exp, "Export_Prop", (0.9, 0.6, 0.8), (0.0, 0.0, 0.4))
    exp_spec = {
        "shot_id": "D5_EXP",
        "preset_id": "UNI_HERO_THREE_QUARTER",
        "framing_scale": "FS",
        "targets": ["Export_Prop"],
        "frame_start": 1,
        "frame_end": 24,
        "motion": {"move_type": "ORBIT_ARC", "orbit_deg": 20.0},
        "video_target": "FIRST_LAST_BRIDGE",
        "resolution": [640, 360],
    }
    applied = apply_and_audit_shot(scene_exp, exp_spec)
    manifest = export_previs_from_spec(scene_exp, exp_spec, out_dir / "d5_export", include_aux_exr=False)
    files_ok = (
        len(manifest["exported_files"]) == 2
        and all(Path(p).exists() and Path(p).stat().st_size > 1024 for p in manifest["exported_files"])
    )
    ok_b = (applied["status"] == "PASSED" and files_ok)
    record(results, failures, "D5B_HEADLESS_FIRST_LAST_EXPORT", ok_b, {
        "exported_count": len(manifest["exported_files"]),
        "shading_mode": manifest["shading_mode"],
    })


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    runtime = assert_blender_runtime()
    print("[PHASE2] Runtime:", json.dumps(runtime))

    results: list[dict] = []
    failures: list[str] = []

    try:
        run_d1_corridor_corner(results, failures)
        run_d2_three_shot_dialogue(results, failures)
        run_d3_workshop_pillars(results, failures)
        run_d4_zenith_arc_orbit(results, failures)
        run_d5_rollback_and_export(out_dir, results, failures)
    finally:
        report_path = out_dir / "phase2_report.json"
        report_path.write_text(
            json.dumps({"runtime": runtime, "total": len(results), "failed": len(failures), "cases": results}, indent=2),
            encoding="utf-8",
        )
        print(f"[PHASE2] Summary: {len(results) - len(failures)}/{len(results)} PASSED. Report: {report_path}")

    if failures:
        raise AssertionError("Phase 2 failures:\n  - " + "\n  - ".join(failures))


if __name__ == "__main__":
    main()
