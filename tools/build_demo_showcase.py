"""
Build Interactive 192-Frame Multi-Scene Camera Rig Demo Showcase (.blend).

Creates a single ready-to-play Blender 5.3.0 file containing 4 switchable scenes
(top-right Scene dropdown in Blender):
  1. 01_D1_Chase_Corridor   — Walking target turning 90 deg corner (SPEC_TRACK_DYNAMIC)
  2. 02_D4_Zenith_Arc_Orbit — Smooth 30 -> 90 deg zenith sweep + 45 deg orbit (SPEC_ARC_PENDULUM)
  3. 03_S2_LowHero_Orbit    — Dramatic floor-hugging low-angle hero orbit on 4.5 m sedan (UNI_LOW_HERO)
  4. 04_S5_OTS_Dialogue_Cut — Auto-cutting 3-shot sequence (WS -> OTS A -> Reverse OTS B, 180-deg locked)

Run:
  blender --background --factory-startup --python-exit-code 1 \
    --python tools/build_demo_showcase.py -- --out-dir ./demo_out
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
    solve_arc_pendulum_animation,
    solve_track_dynamic_animation,
)
from engine.camrig_mcp_entry import apply_and_audit_shot
from engine.camrig_render import apply_semantic_object_colors
from engine.camrig_rigs import build_decoupled_rig


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="./demo_out")
    return parser.parse_args(argv)


def _setup_scene_defaults(scene: bpy.types.Scene) -> None:
    scene.frame_start = 1
    scene.frame_end = 192
    scene.frame_current = 1
    scene.render.fps = 24
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "OBJECT"
    scene.display.shading.show_cavity = True


def _add_box(
    scene: bpy.types.Scene,
    name: str,
    size: tuple[float, float, float],
    center: tuple[float, float, float],
    color: tuple[float, float, float, float] | None = None,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector(center)
    if color is not None:
        obj.color = color
    scene.collection.objects.link(obj)
    return obj


def _animate_path(obj: bpy.types.Object, waypoints: list[tuple[int, Vector]]) -> None:
    act = bpy.data.actions.new(name=f"ACT_DEMO_PATH_{obj.name}")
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


def build_scene_d1_chase(scene: bpy.types.Scene) -> None:
    scene.name = "01_D1_Chase_Corridor"
    _setup_scene_defaults(scene)
    _add_box(scene, "D1_Floor", (26.0, 26.0, 0.05), (2.5, 2.5, -0.025), (0.72, 0.72, 0.72, 1.0))
    _add_box(scene, "D1_Wall_North", (16.0, 0.2, 3.0), (4.0, 7.5, 1.5), (0.55, 0.58, 0.62, 1.0))
    _add_box(scene, "D1_Wall_West", (0.2, 12.0, 3.0), (-2.2, 1.6, 1.5), (0.55, 0.58, 0.62, 1.0))
    # Visual landmark pillars along the route so parallax reads clearly
    for idx, pos in enumerate([(1.8, 2.0, 1.2), (1.8, 6.2, 1.2), (4.5, 6.2, 1.2)]):
        _add_box(scene, f"D1_Landmark_{idx + 1}", (0.35, 0.35, 2.4), pos, (0.42, 0.52, 0.44, 1.0))

    walker = _add_box(scene, "D1_Walker_Hero", (0.45, 0.30, 1.75), (0.0, 0.0, 0.875), (0.78, 0.36, 0.28, 1.0))
    _animate_path(
        walker,
        [
            (1, Vector((0.0, 0.0, 0.875))),
            (96, Vector((0.0, 5.0, 0.875))),
            (192, Vector((5.0, 5.0, 0.875))),
        ],
    )

    rig = build_decoupled_rig(scene, "DEMO_D1", topology="TOPO_TRACK_DYNAMIC")
    rig["camera"].data.lens = 35.0
    rig["camera"].data.clip_start = 0.05
    rig["camera"].data.clip_end = 500.0
    solve_track_dynamic_animation(
        scene, "DEMO_D1", rig, [walker], 1, 192,
        distance_m=4.2, elevation_deg=16.0, azimuth_deg=35.0,
    )
    scene.camera = rig["camera"]


def build_scene_d4_zenith_arc() -> bpy.types.Scene:
    scene = bpy.data.scenes.new("02_D4_Zenith_Arc_Orbit")
    bpy.context.window.scene = scene
    _setup_scene_defaults(scene)
    _add_box(scene, "D4_Floor", (12.0, 12.0, 0.05), (0.0, 0.0, -0.025), (0.74, 0.74, 0.74, 1.0))
    _add_box(scene, "D4_Table", (1.6, 1.0, 0.75), (0.0, 0.0, 0.375), (0.52, 0.44, 0.36, 1.0))
    _add_box(scene, "D4_Hero_Prop", (0.55, 0.38, 0.22), (0.0, 0.0, 0.86), (0.28, 0.52, 0.72, 1.0))
    _add_box(scene, "D4_Accent_Prop", (0.22, 0.22, 0.28), (0.42, 0.18, 0.89), (0.78, 0.56, 0.26, 1.0))

    rig = build_decoupled_rig(scene, "DEMO_D4", topology="TOPO_ARC_PENDULUM")
    rig["camera"].data.lens = 35.0
    rig["camera"].data.clip_start = 0.05
    rig["camera"].data.clip_end = 500.0
    solve_arc_pendulum_animation(
        scene, "DEMO_D4", rig, Vector((0.0, 0.0, 0.86)), 1, 192,
        distance_m=3.2, el_start_deg=30.0, el_end_deg=90.0, orbit_deg=45.0,
    )
    scene.camera = rig["camera"]
    return scene


def build_scene_s2_low_hero() -> bpy.types.Scene:
    scene = bpy.data.scenes.new("03_S2_LowHero_Orbit")
    bpy.context.window.scene = scene
    _setup_scene_defaults(scene)
    _add_box(scene, "S2_Road", (40.0, 40.0, 0.05), (0.0, 0.0, -0.025), (0.65, 0.65, 0.68, 1.0))
    _add_box(scene, "S2_Sedan_Body", (1.85, 4.50, 1.42), (0.0, 0.0, 0.71), (0.26, 0.44, 0.68, 1.0))

    res = apply_and_audit_shot(scene, {
        "shot_id": "DEMO_S2",
        "preset_id": "UNI_LOW_HERO",
        "framing_scale": "FS",
        "targets": ["S2_Sedan_Body"],
        "floor_z": 0.0,
        "frame_start": 1,
        "frame_end": 192,
        "motion": {"move_type": "DOLLY_IN", "orbit_deg": 40.0, "dolly_scale": 0.85},
        "video_target": "FIRST_LAST_BRIDGE",
    })
    assert res["status"] == "PASSED", f"Demo S2 failed: {res}"
    return scene


def build_scene_d2_dialogue_cuts() -> bpy.types.Scene:
    scene = bpy.data.scenes.new("04_S5_OTS_Dialogue_Cut")
    bpy.context.window.scene = scene
    _setup_scene_defaults(scene)
    _add_box(scene, "D2_Floor", (12.0, 12.0, 0.05), (0.0, 0.0, -0.025), (0.72, 0.72, 0.72, 1.0))
    _add_box(scene, "D2_Actor_A", (0.45, 0.28, 1.75), (0.0, -1.1, 0.875), (0.28, 0.50, 0.68, 1.0))
    _add_box(scene, "D2_Actor_B", (0.45, 0.28, 1.75), (0.0, 1.1, 0.875), (0.72, 0.38, 0.30, 1.0))

    ws = apply_and_audit_shot(scene, {
        "shot_id": "DEMO_WS", "preset_id": "UNI_ESTABLISH_WIDE", "framing_scale": "WS",
        "targets": ["D2_Actor_A", "D2_Actor_B"], "frame_start": 1, "frame_end": 64,
    })
    ots_a = apply_and_audit_shot(scene, {
        "shot_id": "DEMO_OTSA", "preset_id": "SPEC_RELATIONAL_OTS", "framing_scale": "MCU",
        "targets": ["D2_Actor_A", "D2_Actor_B"], "target_posture": "standing", "ots_side": 1,
        "frame_start": 65, "frame_end": 128,
    })
    ots_b = apply_and_audit_shot(scene, {
        "shot_id": "DEMO_OTSB", "preset_id": "SPEC_RELATIONAL_OTS", "framing_scale": "MCU",
        "targets": ["D2_Actor_B", "D2_Actor_A"], "target_posture": "standing", "ots_side": -1,
        "frame_start": 129, "frame_end": 192,
    })
    assert ws["status"] == "PASSED" and ots_a["status"] == "PASSED" and ots_b["status"] == "PASSED"

    # Bind Timeline Camera Markers so pressing Play cuts automatically across all 3 shots!
    for label, f_num, cam_name in (
        ("CUT_1_WS", 1, ws["camera_name"]),
        ("CUT_2_OTS_A", 65, ots_a["camera_name"]),
        ("CUT_3_OTS_B", 129, ots_b["camera_name"]),
    ):
        marker = scene.timeline_markers.new(label, frame=f_num)
        marker.camera = bpy.data.objects[cam_name]

    scene.camera = bpy.data.objects[ws["camera_name"]]
    return scene


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    runtime = assert_blender_runtime()
    bpy.ops.wm.read_factory_settings(use_empty=True)

    first_scene = bpy.context.scene
    build_scene_d1_chase(first_scene)
    build_scene_d4_zenith_arc()
    build_scene_s2_low_hero()
    build_scene_d2_dialogue_cuts()

    # Set 01_D1_Chase_Corridor as the default active scene when opened
    bpy.context.window.scene = first_scene
    for sc in bpy.data.scenes:
        apply_semantic_object_colors(sc)

    out_blend = out_dir / "camrig_showcase_192f.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend))
    assert out_blend.exists() and out_blend.stat().st_size > 4096
    print(
        "[DEMO] Built 4-scene 192-frame showcase:",
        json.dumps({
            "runtime": runtime,
            "blend": str(out_blend),
            "scenes": [s.name for s in bpy.data.scenes],
        }),
    )


if __name__ == "__main__":
    main()
