"""
Phase 1A Synthetic Unit Benchmark Suite for Blender 5.3.0:
  S1: 0.08 m wristwatch on desk (SCALE_MICRO near-clip test)
  S2: 4.5 m sedan on road (elongated BBox + UNI_LOW_HERO elevation test)
  S3: 1.75 m mannequin inside tight 3.5 x 3.5 x 2.7 m 4-walled room (fallback ladder test)
  S7: Rotated +90 deg character under EMPTY parent (recursive hierarchy + facing vector test)
  S8: T-pose CU & Seated MS character (vertex-filtered z_slice test)

Always runs ALL 14 cases, prints per-case summary, and writes phase1a_report.json
before returning non-zero exit code if any case failed.
"""
from __future__ import annotations

import argparse
import json
import math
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
from engine.camrig_render import sanitize_scene_for_workbench_previs
from engine.camrig_state import SceneTransaction

ASPECTS = {
    "16x9": [1280, 720],
    "9x16": [720, 1280],
}


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="./phase1a_out")
    parser.add_argument("--render-previews", action="store_true")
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
    if parent is not None:
        obj.parent = parent
    return obj


def add_subdivided_box(
    scene: bpy.types.Scene,
    name: str,
    size: tuple[float, float, float],
    center: tuple[float, float, float],
    cuts: int = 4,
    parent: bpy.types.Object | None = None,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector(center)
    scene.collection.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def maybe_render_preview(scene: bpy.types.Scene, out_dir: Path, name: str, enabled: bool) -> None:
    if not enabled:
        return
    with SceneTransaction(scene, shot_id=f"PREV_{name}") as tx:
        sanitize_scene_for_workbench_previs(
            scene,
            res_x=scene.render.resolution_x // 2,
            res_y=scene.render.resolution_y // 2,
            tx=tx,
        )
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = str(out_dir / f"{name}.png")
        bpy.ops.render.render(write_still=True)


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
        f"[PHASE1A] {'PASS' if passed else 'FAIL'} {case_name} | "
        f"scale={out.get('scale_profile')} dist={fr.get('distance_m')}m "
        f"lens={fr.get('lens_mm')}mm el={fr.get('actual_elevation_deg')}deg "
        f"cov=({fr.get('width_cov')},{fr.get('height_cov')}) "
        f"vis={occ.get('visibility_ratio')} fb={len(out.get('fallback_history', []))}"
        + (f" ERR={case_errors}" if case_errors else "")
    )
    results.append({"case": case_name, "case_passed": passed, "case_errors": case_errors, **out})


def run_s1_micro_watch(out_dir: Path, render_previews: bool, results: list[dict], failures: list[str]) -> None:
    for ar_name, res in ASPECTS.items():
        scene = reset_empty_scene()
        add_box(scene, "Desk_Surface", (1.6, 0.8, 0.04), (0.0, 0.0, -0.02))
        add_box(scene, "Watch_Hero", (0.045, 0.065, 0.015), (0.0, 0.0, 0.0075))
        spec = {
            "shot_id": f"S1_{ar_name}",
            "preset_id": "UNI_HERO_THREE_QUARTER",
            "framing_scale": "FS",
            "targets": ["Watch_Hero"],
            "floor_z": 0.0,
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out = apply_and_audit_shot(scene, spec)
        record_case(
            results, failures, f"S1_{ar_name}", out,
            [
                (out.get("scale_profile") == "SCALE_MICRO", f"expected SCALE_MICRO got {out.get('scale_profile')}"),
                (float(out["framing"]["min_depth_z"]) > 0.005 * 1.25, "near-clip violation"),
            ],
        )
        if out.get("status") == "PASSED":
            maybe_render_preview(scene, out_dir, f"S1_{ar_name}", render_previews)


def run_s2_sedan_and_low_hero(out_dir: Path, render_previews: bool, results: list[dict], failures: list[str]) -> None:
    for ar_name, res in ASPECTS.items():
        scene = reset_empty_scene()
        add_box(scene, "Road_Plane", (40.0, 40.0, 0.05), (0.0, 0.0, -0.025))
        add_box(scene, "Sedan_Hero", (1.85, 4.50, 1.42), (0.0, 0.0, 0.71))

        spec_3q = {
            "shot_id": f"S2_3Q_{ar_name}",
            "preset_id": "UNI_HERO_THREE_QUARTER",
            "framing_scale": "FS",
            "targets": ["Sedan_Hero"],
            "floor_z": 0.0,
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out_3q = apply_and_audit_shot(scene, spec_3q)
        record_case(results, failures, f"S2_3Q_{ar_name}", out_3q, [])
        if out_3q.get("status") == "PASSED":
            maybe_render_preview(scene, out_dir, f"S2_3Q_{ar_name}", render_previews)

        spec_low = {
            "shot_id": f"S2_LOW_{ar_name}",
            "preset_id": "UNI_LOW_HERO",
            "framing_scale": "FS",
            "targets": ["Sedan_Hero"],
            "floor_z": 0.0,
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out_low = apply_and_audit_shot(scene, spec_low)
        record_case(
            results, failures, f"S2_LOW_{ar_name}", out_low,
            [(float(out_low["framing"]["actual_elevation_deg"]) <= -5.0, "low-angle elevation collapsed")],
        )
        if out_low.get("status") == "PASSED":
            maybe_render_preview(scene, out_dir, f"S2_LOW_{ar_name}", render_previews)


def run_s3_tight_indoor_room(out_dir: Path, render_previews: bool, results: list[dict], failures: list[str]) -> None:
    for ar_name, res in ASPECTS.items():
        scene = reset_empty_scene()
        add_box(scene, "Floor", (3.5, 3.5, 0.1), (0.0, 0.0, -0.05), tag="architecture_floor")
        add_box(scene, "Ceiling", (3.5, 3.5, 0.1), (0.0, 0.0, 2.75), tag="architecture_ceiling")
        add_box(scene, "Wall_North", (3.5, 0.12, 2.7), (0.0, 1.81, 1.35), tag="architecture_enclosure")
        add_box(scene, "Wall_South", (3.5, 0.12, 2.7), (0.0, -1.81, 1.35), tag="architecture_enclosure")
        add_box(scene, "Wall_East", (0.12, 3.5, 2.7), (1.81, 0.0, 1.35), tag="architecture_enclosure")
        add_box(scene, "Wall_West", (0.12, 3.5, 2.7), (-1.81, 0.0, 1.35), tag="architecture_enclosure")
        add_subdivided_box(scene, "Mannequin_Hero", (0.50, 0.30, 1.75), (0.0, 0.0, 0.875))

        spec = {
            "shot_id": f"S3_{ar_name}",
            "preset_id": "UNI_HERO_THREE_QUARTER",
            "framing_scale": "FS",
            "targets": ["Mannequin_Hero"],
            "target_posture": "standing",
            "indoor": True,
            "floor_z": 0.0,
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out = apply_and_audit_shot(scene, spec)
        record_case(
            results, failures, f"S3_{ar_name}", out,
            [
                (float(out["occlusion"]["visibility_ratio"]) >= 0.80, "visibility < 0.80"),
                (not out["occlusion"]["inside_objects"], "inside_objects non-empty"),
                (not out["occlusion"]["clearance_hits"], "clearance_hits non-empty"),
            ],
        )
        if out.get("status") == "PASSED":
            maybe_render_preview(scene, out_dir, f"S3_{ar_name}", render_previews)


def run_s7_rotated_parent_hierarchy(out_dir: Path, render_previews: bool, results: list[dict], failures: list[str]) -> None:
    for ar_name, res in ASPECTS.items():
        scene = reset_empty_scene()
        add_box(scene, "Floor", (10.0, 10.0, 0.05), (0.0, 0.0, -0.025))
        root_empty = bpy.data.objects.new("Hero_Root", None)
        root_empty.rotation_euler = (0.0, 0.0, math.radians(90.0))
        scene.collection.objects.link(root_empty)

        add_subdivided_box(scene, "Hero_Torso", (0.45, 0.25, 1.45), (0.0, 0.0, 0.725), parent=root_empty)
        add_subdivided_box(scene, "Hero_Head", (0.22, 0.24, 0.28), (0.0, 0.0, 1.60), parent=root_empty)

        spec = {
            "shot_id": f"S7_{ar_name}",
            "preset_id": "UNI_HERO_THREE_QUARTER",
            "framing_scale": "FS",
            "targets": ["Hero_Root"],
            "target_posture": "standing",
            "floor_z": 0.0,
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out = apply_and_audit_shot(scene, spec)
        cam_ok = False
        if out.get("status") == "PASSED":
            cam_obj = bpy.data.objects[out["camera_name"]]
            depsgraph = bpy.context.evaluated_depsgraph_get()
            cam_pos = cam_obj.evaluated_get(depsgraph).matrix_world.translation
            cam_ok = cam_pos.x > 0.5
        record_case(
            results, failures, f"S7_{ar_name}", out,
            [
                (out.get("scale_profile") == "SCALE_SUBJECT", f"expected SCALE_SUBJECT got {out.get('scale_profile')}"),
                (cam_ok, "camera did not shoot +X front hemisphere of rotated character"),
            ],
        )
        if out.get("status") == "PASSED":
            maybe_render_preview(scene, out_dir, f"S7_{ar_name}", render_previews)


def run_s8_tpose_and_seated(out_dir: Path, render_previews: bool, results: list[dict], failures: list[str]) -> None:
    for ar_name, res in ASPECTS.items():
        scene = reset_empty_scene()
        add_box(scene, "Floor", (10.0, 10.0, 0.05), (0.0, 0.0, -0.025))
        tpose_root = bpy.data.objects.new("TPose_Hero", None)
        scene.collection.objects.link(tpose_root)
        add_subdivided_box(scene, "TPose_Body", (0.40, 0.25, 1.45), (0.0, 0.0, 0.725), parent=tpose_root)
        add_subdivided_box(scene, "TPose_Arms", (1.70, 0.14, 0.14), (0.0, 0.0, 1.32), parent=tpose_root)
        add_subdivided_box(scene, "TPose_Head", (0.22, 0.24, 0.28), (0.0, 0.0, 1.61), parent=tpose_root)

        spec_cu = {
            "shot_id": f"S8A_CU_{ar_name}",
            "preset_id": "UNI_HERO_THREE_QUARTER",
            "framing_scale": "CU",
            "targets": ["TPose_Hero"],
            "target_posture": "standing",
            "floor_z": 0.0,
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out_cu = apply_and_audit_shot(scene, spec_cu)
        record_case(
            results, failures, f"S8A_CU_{ar_name}", out_cu,
            [(float(out_cu["framing"]["distance_m"]) < 2.5, f"T-pose arms inflated CU dist={out_cu['framing']['distance_m']}")],
        )
        if out_cu.get("status") == "PASSED":
            maybe_render_preview(scene, out_dir, f"S8A_CU_{ar_name}", render_previews)

    for ar_name, res in ASPECTS.items():
        scene = reset_empty_scene()
        add_box(scene, "Floor", (10.0, 10.0, 0.05), (0.0, 0.0, -0.025))
        add_subdivided_box(scene, "Seated_Hero", (0.50, 0.65, 1.25), (0.0, 0.0, 0.625))
        spec_ms = {
            "shot_id": f"S8B_SEATED_{ar_name}",
            "preset_id": "UNI_HERO_THREE_QUARTER",
            "framing_scale": "MS",
            "targets": ["Seated_Hero"],
            "target_posture": "seated",
            "floor_z": 0.0,
            "frame_start": 1,
            "frame_end": 24,
            "resolution": res,
        }
        out_ms = apply_and_audit_shot(scene, spec_ms)
        record_case(results, failures, f"S8B_SEATED_{ar_name}", out_ms, [])
        if out_ms.get("status") == "PASSED":
            maybe_render_preview(scene, out_dir, f"S8B_SEATED_{ar_name}", render_previews)


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    runtime = assert_blender_runtime()
    print("[PHASE1A] Runtime:", json.dumps(runtime))

    results: list[dict] = []
    failures: list[str] = []

    run_s1_micro_watch(out_dir, args.render_previews, results, failures)
    run_s2_sedan_and_low_hero(out_dir, args.render_previews, results, failures)
    run_s3_tight_indoor_room(out_dir, args.render_previews, results, failures)
    run_s7_rotated_parent_hierarchy(out_dir, args.render_previews, results, failures)
    run_s8_tpose_and_seated(out_dir, args.render_previews, results, failures)

    report_path = out_dir / "phase1a_report.json"
    report_path.write_text(
        json.dumps({"runtime": runtime, "total": len(results), "failed": len(failures), "cases": results}, indent=2),
        encoding="utf-8",
    )
    print(f"[PHASE1A] Summary: {len(results) - len(failures)}/{len(results)} PASSED. Report: {report_path}")
    if failures:
        raise AssertionError("Phase 1A failures:\n  - " + "\n  - ".join(failures))


if __name__ == "__main__":
    main()
