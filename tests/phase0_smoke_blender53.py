"""
Phase 0 Headless Smoke Gate for Blender 5.3.0.
Run:
  blender --background --factory-startup --python-exit-code 1 \\
    --python tests/phase0_smoke_blender53.py -- --out-dir ./phase0_out
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bpy
from engine import assert_blender_runtime
from engine.camrig_mcp_entry import apply_and_audit_shot, inspect_scene_targets
from engine.camrig_render import (
    configure_eevee_aux_passes_53,
    sanitize_scene_for_workbench_previs,
)
from engine.camrig_state import SceneTransaction


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="./phase0_out")
    parser.add_argument("--skip-render", action="store_true")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    runtime = assert_blender_runtime()
    print("[PHASE0] Runtime:", json.dumps(runtime))

    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = 24

    info = inspect_scene_targets(scene, ["Cube"])
    assert info["resolved_meshes"] == ["Cube"], f"Unexpected meshes: {info}"
    print("[PHASE0] Introspection OK:", json.dumps(info))

    spec = {
        "shot_id": "P0_HERO",
        "preset_id": "UNI_HERO_THREE_QUARTER",
        "framing_scale": "FS",
        "targets": ["Cube"],
        "frame_start": 1,
        "frame_end": 24,
        "motion": {"move_type": "ORBIT_ARC", "orbit_deg": 30.0, "dolly_scale": 0.9},
        "video_target": "FIRST_LAST_BRIDGE",
    }

    last_res = None
    for i in range(5):
        last_res = apply_and_audit_shot(scene, spec)
        assert last_res["status"] == "PASSED", f"Rebuild {i + 1} failed: {last_res}"
    print("[PHASE0] 5x Idempotent rebuilds PASSED:", json.dumps(last_res))

    blend_path = out_dir / "phase0_verified.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    bpy.ops.wm.open_mainfile(filepath=str(blend_path))
    act = bpy.data.actions.get("ACT_CAMRIG_P0_HERO")
    assert act is not None and len(act.slots) >= 2, "Slotted Action slots missing after reload!"
    print(f"[PHASE0] Reloaded Slotted Action OK (slots={len(act.slots)})")

    scene = bpy.context.scene
    fail_spec = dict(spec, shot_id="P0_ROLLBACK")
    fail_res = apply_and_audit_shot(scene, fail_spec, force_fail_test=True)
    assert fail_res["status"] == "FAILED_ROLLED_BACK"
    orphans = [o.name for o in bpy.data.objects if o.name.startswith("CAMRIG_P0_ROLLBACK_")]
    assert not orphans, f"Rollback left orphan objects: {orphans}"
    print("[PHASE0] Transactional rollback PASSED (0 orphans)")

    if not args.skip_render:
        with SceneTransaction(scene, shot_id="P0_RENDER") as tx:
            sanitize_scene_for_workbench_previs(scene, res_x=640, res_y=360, tx=tx)
            png_path = out_dir / "phase0_workbench.png"
            scene.render.image_settings.file_format = "PNG"
            scene.render.filepath = str(png_path)
            bpy.ops.render.render(write_still=True)
            assert png_path.exists() and png_path.stat().st_size > 1024, "Workbench PNG missing/empty"

            aux_dir = out_dir / "aux_exr"
            configure_eevee_aux_passes_53(scene, str(aux_dir), prefix="aux_", tx=tx)
            bpy.ops.render.render(write_still=False)
            exr_files = list(aux_dir.glob("aux_*.exr"))
            assert exr_files and exr_files[0].stat().st_size > 1024, "32-bit Depth/Normal EXR missing"
            print(f"[PHASE0] Render gate PASSED: {png_path.name} + {exr_files[0].name}")

    print("[PHASE0] ALL GATES PASSED.")


if __name__ == "__main__":
    main()
