"""
Detached Headless Previs Exporter for Blender 5.3.0 (Step 7 of Agent Protocol).

Run outside Blender MCP:
  blender --background scene.blend --python-exit-code 1 \
    --python export_previs.py -- --spec shot_spec.json --out-dir ./export_out
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bpy
from engine import assert_blender_runtime
from engine.camrig_registry import load_registry, validate_shot_spec
from engine.camrig_render import (
    configure_eevee_aux_passes_53,
    sanitize_scene_for_workbench_previs,
)
from engine.camrig_state import SceneTransaction


def _is_single_mesh_interior(scene: bpy.types.Scene, spec: dict) -> bool:
    if not spec.get("indoor", False):
        return False
    target_set = set(spec.get("targets", []))
    env_meshes = [
        o for o in scene.objects
        if o.type == "MESH" and not o.hide_render and o.name not in target_set
    ]
    return len(env_meshes) == 1


def export_previs_from_spec(
    scene: bpy.types.Scene,
    raw_spec: dict,
    out_dir: Path,
    include_aux_exr: bool = False,
) -> dict:
    """Export First+Last PNG pairs or continuous 24fps MP4 (Blender 5.3 VIDEO API) + manifest."""
    reg = load_registry()
    spec = validate_shot_spec(raw_spec, reg)
    preset = reg["presets"][spec["preset_id"]]
    hints = preset.get("export_hints", {})
    out_dir.mkdir(parents=True, exist_ok=True)

    res_x, res_y = int(spec["resolution"][0]), int(spec["resolution"][1])
    shading_mode = hints.get("shading_mode", "FLAT_OBJECT_COLOR")
    if _is_single_mesh_interior(scene, spec):
        shading_mode = hints.get("single_mesh_interior_fallback", "STUDIO_CAVITY")

    video_target = spec["video_target"]
    f_start, f_end = int(spec["frame_start"]), int(spec["frame_end"])
    exported_files: list[str] = []

    with SceneTransaction(scene, shot_id=f"EXP_{spec['shot_id']}") as tx:
        sanitize_scene_for_workbench_previs(
            scene, res_x=res_x, res_y=res_y, shading_mode=shading_mode, tx=tx
        )

        if video_target == "FIRST_LAST_BRIDGE":
            if hasattr(scene.render.image_settings, "media_type"):
                scene.render.image_settings.media_type = "IMAGE"
            scene.render.image_settings.file_format = "PNG"
            for label, f_num in (("frame_start", f_start), ("frame_end", f_end)):
                scene.frame_set(f_num)
                out_png = out_dir / f"{spec['shot_id']}_{label}.png"
                scene.render.filepath = str(out_png)
                bpy.ops.render.render(write_still=True)
                exported_files.append(str(out_png))
        else:
            scene.frame_start = f_start
            scene.frame_end = f_end
            scene.render.fps = 24
            if hasattr(scene.render.image_settings, "media_type"):
                scene.render.image_settings.media_type = "VIDEO"
            else:
                scene.render.image_settings.file_format = "FFMPEG"
            scene.render.ffmpeg.format = "MPEG4"
            scene.render.ffmpeg.codec = "H264"
            out_mp4 = out_dir / f"{spec['shot_id']}_24fps.mp4"
            scene.render.filepath = str(out_mp4)
            bpy.ops.render.render(animation=True)
            exported_files.append(str(out_mp4))

        if include_aux_exr or hints.get("requires_aux_depth_pass", False):
            aux_dir = out_dir / f"{spec['shot_id']}_aux_exr"
            configure_eevee_aux_passes_53(scene, str(aux_dir), prefix="aux_", tx=tx)
            scene.frame_set(f_start)
            bpy.ops.render.render(write_still=False)
            exported_files.extend(str(p) for p in sorted(aux_dir.glob("aux_*.exr")))

    manifest = {
        "shot_id": spec["shot_id"],
        "preset_id": spec["preset_id"],
        "video_target": video_target,
        "shading_mode": shading_mode,
        "prompt_camera_clause": (
            hints.get("first_last_bridge_prompt_clause", "")
            if video_target == "FIRST_LAST_BRIDGE"
            else hints.get("continuous_ref_prompt_camera_clause", "")
        ),
        "exported_files": exported_files,
    }
    manifest_path = out_dir / f"{spec['shot_id']}_export_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", required=True)
    parser.add_argument("--out-dir", default="./export_out")
    parser.add_argument("--aux-exr", action="store_true")
    args = parser.parse_args(argv)

    assert_blender_runtime()
    raw_spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    manifest = export_previs_from_spec(
        bpy.context.scene, raw_spec, Path(args.out_dir).resolve(), include_aux_exr=args.aux_exr
    )
    print("[EXPORT] Done:", json.dumps(manifest))


if __name__ == "__main__":
    main()
