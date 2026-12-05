"""
Phase 3 A/B Calibration Render Suite (FLAT_OBJECT_COLOR vs STUDIO_CAVITY + 32-bit EXR).

Generates side-by-side reference stills and 32-bit Depth/Normal EXR passes across
3 canonical shot archetypes (Hero 3/4, OTS Dialogue, Overhead Zenith) to calibrate
downstream AI Video Generator conditioning (Veo 3.1 / Gemini Omni Flash / Seedance 2.5).

Run:
  blender --background --factory-startup --python-exit-code 1 \
    --python tools/run_phase3_ab_calibration.py -- --out-dir ./phase3_out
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
from engine.camrig_render import (
    configure_eevee_aux_passes_53,
    sanitize_scene_for_workbench_previs,
)
from engine.camrig_state import SceneTransaction


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="./phase3_out")
    return parser.parse_args(argv)


def reset_scene() -> bpy.types.Scene:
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
    return obj


def render_ab_pair(scene: bpy.types.Scene, case_id: str, out_dir: Path) -> dict:
    case_dir = out_dir / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    outputs: dict[str, str] = {}

    with SceneTransaction(scene, shot_id=f"AB_{case_id}") as tx:
        for mode in ("FLAT_OBJECT_COLOR", "STUDIO_CAVITY"):
            sanitize_scene_for_workbench_previs(scene, res_x=960, res_y=540, shading_mode=mode, tx=tx)
            out_png = case_dir / f"{case_id}_{mode}.png"
            scene.render.image_settings.file_format = "PNG"
            scene.render.filepath = str(out_png)
            bpy.ops.render.render(write_still=True)
            assert out_png.exists() and out_png.stat().st_size > 1024
            outputs[mode] = str(out_png)

        aux_dir = case_dir / "aux_exr"
        configure_eevee_aux_passes_53(scene, str(aux_dir), prefix="aux_", tx=tx)
        bpy.ops.render.render(write_still=False)
        exrs = sorted(aux_dir.glob("aux_*.exr"))
        assert exrs and exrs[0].stat().st_size > 1024
        outputs["DEPTH_NORMAL_EXR_32F"] = str(exrs[0])

    return outputs


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    runtime = assert_blender_runtime()
    manifest: dict[str, object] = {"runtime": runtime, "cases": {}}

    # A1: Hero 3/4 Sedan
    s1 = reset_scene()
    add_box(s1, "Road", (30.0, 30.0, 0.05), (0.0, 0.0, -0.025))
    add_box(s1, "Sedan_Hero", (1.85, 4.5, 1.42), (0.0, 0.0, 0.71))
    r1 = apply_and_audit_shot(s1, {
        "shot_id": "A1_HERO", "preset_id": "UNI_HERO_THREE_QUARTER", "framing_scale": "FS",
        "targets": ["Sedan_Hero"], "frame_start": 1, "frame_end": 24,
    })
    assert r1["status"] == "PASSED"
    manifest["cases"]["A1_HERO"] = render_ab_pair(s1, "A1_HERO", out_dir)

    # A2: Relational OTS Dialogue
    s2 = reset_scene()
    add_box(s2, "Floor", (12.0, 12.0, 0.05), (0.0, 0.0, -0.025))
    add_box(s2, "Speaker_A", (0.45, 0.28, 1.75), (0.0, -1.1, 0.875))
    add_box(s2, "Speaker_B", (0.45, 0.28, 1.75), (0.0, 1.1, 0.875))
    r2 = apply_and_audit_shot(s2, {
        "shot_id": "A2_OTS", "preset_id": "SPEC_RELATIONAL_OTS", "framing_scale": "MCU",
        "targets": ["Speaker_A", "Speaker_B"], "target_posture": "standing", "ots_side": 1,
        "frame_start": 1, "frame_end": 24,
    })
    assert r2["status"] == "PASSED"
    manifest["cases"]["A2_OTS"] = render_ab_pair(s2, "A2_OTS", out_dir)

    # A3: Overhead Zenith Flat-Lay
    s3 = reset_scene()
    add_box(s3, "Table", (2.0, 1.2, 0.05), (0.0, 0.0, -0.025))
    add_box(s3, "Prop_Main", (0.55, 0.35, 0.14), (0.0, 0.0, 0.07))
    add_box(s3, "Prop_Accent", (0.20, 0.20, 0.18), (0.35, 0.18, 0.09))
    r3 = apply_and_audit_shot(s3, {
        "shot_id": "A3_ZENITH", "preset_id": "SPEC_ZENITH_POLE", "framing_scale": "FS",
        "targets": ["Prop_Main", "Prop_Accent"], "elevation_deg": 90.0, "frame_start": 1, "frame_end": 24,
    })
    assert r3["status"] == "PASSED"
    manifest["cases"]["A3_ZENITH"] = render_ab_pair(s3, "A3_ZENITH", out_dir)

    manifest_path = out_dir / "phase3_ab_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"[PHASE3] ALL 3 A/B CALIBRATION PAIRS + 32-BIT EXR PASSED. Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
