"""
Phase 1B Specialized Topology & Edge-Case Benchmark Suite (Blender 5.3.0):
  S4: 15 m Building Facade (SPEC_ARCH_2PT: vertical_tilt_deg < 0.5 deg)
  S5: Two Dialogue Mannequins 2.2 m apart (SPEC_RELATIONAL_OTS + Reverse OTS 180-deg lock)
  S6: Overhead 90 deg Flat-Lay + Zenith Sweep & Orbit (SPEC_ZENITH_POLE: max_up_step < 5 deg)
  S9: Non-Manifold Single-Sided Inward-Normal Room + Transparent Glass Window
  S10: Vehicle Cabin Cockpit POV + Steering Wheel Anchor (SPEC_ATTACHED_POV)

Run:
  blender --background --factory-startup --python-exit-code 1 \\
    --python tests/phase1b_specialized_blender53.py -- --out-dir ./phase1b_out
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
from mathutils import Vector
from engine import assert_blender_runtime
from engine.camrig_mcp_entry import apply_and_audit_shot

ASPECTS = {
    "16x9": [1280, 720],
    "9x16": [720, 1280],
}


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="./phase1b_out")
    return parser.parse_args(argv)


def reset_empty_scene() -> bpy.types.Scene:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = 24
    return scene


def add_box(
    scene: bpy.types.Scene,
    name: str,
    size: tuple[float, float, float],
    center: tuple[float, float, float],
    tag: str | None = None,
    transparent: bool = False,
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
    scene.collection.objects.link(obj)
    if tag is not None:
        obj["camrig_tag"] = tag
    if transparent:
        obj["transparent_occluder_ignore"] = True
    if parent is not None:
        obj.parent = parent
    return obj


def add_open_inward_shell_room(scene: bpy.types.Scene, name: str, size: tuple[float, float, float]) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    top_faces = [f for f in bm.faces if f.normal.z > 0.5]
    bmesh.ops.delete(bm, geom=top_faces, context="FACES_ONLY")
    bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector((0.0, 0.0, size[2] * 0.5))
    scene.collection.objects.link(obj)
    return obj


def record_case(
    results: list[dict],
    failures: list[str],
    case_name: str,
    out: dict,
    extra_checks: list[tuple[bool, str]],
) -> None:
    case_errors: list[str] = []
    if out.get("status") != "PASSED":
        case_errors.append(f"status={out.get('status')} failures={out.get('gate_failures')}")
    for ok, msg in extra_checks:
        if not ok:
            case_errors.append(msg)

    passed = len(case_errors) == 0
    if not passed:
        failures.append(f"{case_name}: {'; '.join(case_errors)}")

    fr = out.get("framing", {})
    occ = out.get("occlusion", {})
    print(
        f"[PHASE1B] {'PASS' if passed else 'FAIL'} {case_name} | "
        f"scale={out.get('scale_profile')} dist={fr.get('distance_m')}m "
        f"lens={fr.get('lens_mm')}mm vis={occ.get('visibility_ratio')} "
        f"eye={occ.get('eye_ray_clear')} in={occ.get('inside_objects')}"
        + (f" ERR={case_errors}" if case_errors else "")
    )
    results.append({"case": case_name, "case_passed": passed, "case_errors": case_errors, **out})


def run_s4_arch_2pt(results: list[dict], failures: list[str]) -> None:
    for ar_name, res in ASPECTS.items():
        scene = reset_empty_scene()
        add_box(scene, "Ground", (80.0, 80.0, 0.1), (0.0, 0.0, -0.05))
        add_box(scene, "Building_Facade", (12.0, 8.0, 15.0), (0.0, 0.0, 7.5))
        spec = {
            "shot_id": f"S4_{ar_name}",
            "preset_id": "SPEC_ARCH_2PT",
            "framing_scale": "WS",
            "targets": ["Building_Facade"],
            "floor_z": 0.0,
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out = apply_and_audit_shot(scene, spec)
        vt = float(out["framing"].get("vertical_tilt_deg", 99.0))
        record_case(
            results, failures, f"S4_ARCH2PT_{ar_name}", out,
            [
                (out.get("scale_profile") == "SCALE_EXT_ENV", f"expected SCALE_EXT_ENV got {out.get('scale_profile')}"),
                (vt < 0.5, f"vertical_tilt_deg={vt} >= 0.5"),
            ],
        )


def run_s5_relational_ots(results: list[dict], failures: list[str]) -> None:
    for ar_name, res in ASPECTS.items():
        scene = reset_empty_scene()
        add_box(scene, "Floor", (12.0, 12.0, 0.05), (0.0, 0.0, -0.025))
        add_box(scene, "Speaker_A", (0.45, 0.28, 1.75), (0.0, -1.1, 0.875))
        add_box(scene, "Speaker_B", (0.45, 0.28, 1.75), (0.0, 1.1, 0.875))

        spec_ab = {
            "shot_id": f"S5_AB_{ar_name}",
            "preset_id": "SPEC_RELATIONAL_OTS",
            "framing_scale": "MCU",
            "targets": ["Speaker_A", "Speaker_B"],
            "target_posture": "standing",
            "ots_side": 1,
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out_ab = apply_and_audit_shot(scene, spec_ab)
        record_case(
            results, failures, f"S5_OTS_AB_{ar_name}", out_ab,
            [
                (float(out_ab["framing"].get("screen_separation", 0.0)) >= 0.30, "screen_sep < 0.30"),
                (float(out_ab["framing"].get("fg_bg_depth_ratio", 0.0)) >= 2.5, "depth_ratio < 2.5"),
                (float(out_ab["framing"].get("fg_depth_z", 0.0)) >= 0.45, "fg shoulder too close"),
                (bool(out_ab["occlusion"].get("eye_ray_clear", False)), "eye ray occluded"),
            ],
        )

        spec_ba = {
            "shot_id": f"S5_BA_{ar_name}",
            "preset_id": "SPEC_RELATIONAL_OTS",
            "framing_scale": "MCU",
            "targets": ["Speaker_B", "Speaker_A"],
            "target_posture": "standing",
            "ots_side": -1,
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out_ba = apply_and_audit_shot(scene, spec_ba)
        same_world_side = False
        if out_ab.get("status") == "PASSED" and out_ba.get("status") == "PASSED":
            depsgraph = bpy.context.evaluated_depsgraph_get()
            x_ab = bpy.data.objects[out_ab["camera_name"]].evaluated_get(depsgraph).matrix_world.translation.x
            x_ba = bpy.data.objects[out_ba["camera_name"]].evaluated_get(depsgraph).matrix_world.translation.x
            same_world_side = (x_ab * x_ba) > 0.0
        record_case(
            results, failures, f"S5_OTS_REV_{ar_name}", out_ba,
            [(same_world_side, "180-degree line-of-action violated between OTS and Reverse OTS")],
        )


def run_s6_zenith_pole(results: list[dict], failures: list[str]) -> None:
    for ar_name, res in ASPECTS.items():
        scene = reset_empty_scene()
        add_box(scene, "Table", (2.0, 1.2, 0.05), (0.0, 0.0, -0.025))
        add_box(scene, "FlatLay_Prop", (0.60, 0.40, 0.12), (0.0, 0.0, 0.06))
        spec = {
            "shot_id": f"S6_{ar_name}",
            "preset_id": "SPEC_ZENITH_POLE",
            "framing_scale": "FS",
            "targets": ["FlatLay_Prop"],
            "elevation_deg": 90.0,
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out = apply_and_audit_shot(scene, spec)
        step = float(out["framing"].get("max_up_vector_step_deg", 99.0))
        record_case(
            results, failures, f"S6_ZENITH_{ar_name}", out,
            [(step < 5.0, f"zenith up-vector flip detected ({step} deg)")],
        )


def run_s9_single_mesh_and_glass(results: list[dict], failures: list[str]) -> None:
    for ar_name, res in ASPECTS.items():
        scene = reset_empty_scene()
        add_open_inward_shell_room(scene, "SingleMesh_Room", (8.0, 8.0, 4.0))
        add_box(scene, "Hero_Prop", (0.8, 0.6, 0.9), (0.0, 0.0, 0.45))
        add_box(scene, "Glass_Window", (3.0, 0.04, 2.2), (0.0, -1.2, 1.1), transparent=True)
        spec = {
            "shot_id": f"S9_{ar_name}",
            "preset_id": "UNI_HERO_THREE_QUARTER",
            "framing_scale": "FS",
            "targets": ["Hero_Prop"],
            "indoor": True,
            "floor_z": 0.0,
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out = apply_and_audit_shot(scene, spec)
        record_case(
            results, failures, f"S9_SHELL_GLASS_{ar_name}", out,
            [
                (not out["occlusion"]["inside_objects"], f"false inside_objects={out['occlusion']['inside_objects']}"),
                (float(out["occlusion"]["visibility_ratio"]) >= 0.95, "glass blocked visibility"),
            ],
        )


def run_s10_cabin_pov(results: list[dict], failures: list[str]) -> None:
    for ar_name, res in ASPECTS.items():
        scene = reset_empty_scene()
        cabin_root = bpy.data.objects.new("Car_Cabin_Root", None)
        scene.collection.objects.link(cabin_root)
        add_box(scene, "Cabin_Floor", (1.45, 2.4, 0.05), (0.0, 0.0, 0.0), parent=cabin_root)
        add_box(scene, "Cabin_Roof", (1.45, 2.4, 0.05), (0.0, 0.0, 1.45), parent=cabin_root)
        add_box(scene, "Dashboard", (1.40, 0.45, 0.35), (0.0, -0.85, 0.72), parent=cabin_root)
        add_box(scene, "Steering_Wheel", (0.36, 0.08, 0.36), (-0.32, -0.58, 0.88), parent=cabin_root)

        spec = {
            "shot_id": f"S10_{ar_name}",
            "preset_id": "SPEC_ATTACHED_POV",
            "framing_scale": "WS",
            "targets": ["Car_Cabin_Root"],
            "cabin_mode": True,
            "pov_socket_local": [-0.32, -0.05, 1.12],
            "pov_anchor": "Steering_Wheel",
            "lens_mm": 24.0,
            "motion": {"move_type": "FOLLOW_SOCKET"},
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out = apply_and_audit_shot(scene, spec)
        record_case(
            results, failures, f"S10_POV_{ar_name}", out,
            [
                (bool(out["framing"].get("pov_anchor_visible", False)), "Steering_Wheel anchor not visible"),
                (not out["occlusion"]["clearance_hits"], f"cabin clearance_hits={out['occlusion']['clearance_hits']}"),
            ],
        )


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    runtime = assert_blender_runtime()
    print("[PHASE1B] Runtime:", json.dumps(runtime))

    results: list[dict] = []
    failures: list[str] = []

    try:
        run_s4_arch_2pt(results, failures)
        run_s5_relational_ots(results, failures)
        run_s6_zenith_pole(results, failures)
        run_s9_single_mesh_and_glass(results, failures)
        run_s10_cabin_pov(results, failures)
    finally:
        report_path = out_dir / "phase1b_report.json"
        report_path.write_text(
            json.dumps({"runtime": runtime, "total": len(results), "failed": len(failures), "cases": results}, indent=2),
            encoding="utf-8",
        )
        print(f"[PHASE1B] Summary: {len(results) - len(failures)}/{len(results)} PASSED. Report: {report_path}")

    if failures:
        raise AssertionError("Phase 1B failures:\n  - " + "\n  - ".join(failures))


if __name__ == "__main__":
    main()
