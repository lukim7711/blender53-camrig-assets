"""
Build Blender 5.3.0 Camera Rig Asset Library (assets/camrig_library.blend + blender_assets.cats.txt).

Generates all 7 decoupled camera rig topologies as Collection Assets marked via
coll.asset_mark() with deterministic Asset Browser catalog UUIDs.

Run:
  blender --background --factory-startup --python-exit-code 1 \
    --python tools/build_asset_library.py -- --out-dir ./assets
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
from engine.camrig_rigs import build_decoupled_rig

CATALOG_ENTRIES = [
    ("a1111111-1111-4111-8111-000000000001", "CameraRigs/Universal", "Universal"),
    ("a1111111-1111-4111-8111-000000000002", "CameraRigs/Specialized", "Specialized"),
]

TOPOLOGY_SPECS = [
    ("LIB_BASE_TRACK", "TOPO_BASE_TRACK", "a1111111-1111-4111-8111-000000000001", "Universal 4-Tier Track Rig"),
    ("LIB_ARCH_2PT", "TOPO_ARCH_2PT", "a1111111-1111-4111-8111-000000000002", "Architectural 2-Point Shift Rig"),
    ("LIB_RELATIONAL_OTS", "TOPO_RELATIONAL_OTS", "a1111111-1111-4111-8111-000000000002", "Over-the-Shoulder 180-Lock Rig"),
    ("LIB_ZENITH_POLE", "TOPO_ZENITH_POLE", "a1111111-1111-4111-8111-000000000002", "Zenith Pole Overhead Rig"),
    ("LIB_ATTACHED_POV", "TOPO_ATTACHED_POV", "a1111111-1111-4111-8111-000000000002", "Socket-Mounted POV Rig"),
    ("LIB_TRACK_DYNAMIC", "TOPO_TRACK_DYNAMIC", "a1111111-1111-4111-8111-000000000002", "Velocity-Lead Chase Rig"),
    ("LIB_ARC_PENDULUM", "TOPO_ARC_PENDULUM", "a1111111-1111-4111-8111-000000000002", "Vertical Arc & Pendulum Rig"),
]


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="./assets")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    runtime = assert_blender_runtime()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    # Write deterministic blender_assets.cats.txt
    cats_lines = [
        "# This is an Asset Catalog Definition file for Blender.",
        "VERSION 1",
        "",
    ]
    for uid, cat_path, simple_name in CATALOG_ENTRIES:
        cats_lines.append(f"{uid}:{cat_path}:{simple_name}")
    cats_path = out_dir / "blender_assets.cats.txt"
    cats_path.write_text("\n".join(cats_lines) + "\n", encoding="utf-8")

    created_assets: list[str] = []
    for shot_id, topology, cat_uuid, desc in TOPOLOGY_SPECS:
        rig = build_decoupled_rig(scene, shot_id, topology=topology)
        asset_coll = bpy.data.collections.new(f"ASSET_{topology}")
        scene.collection.children.link(asset_coll)

        # Move rig objects into dedicated per-topology Asset Collection
        src_coll = bpy.data.collections.get("CameraRigs")
        for obj in rig.values():
            if src_coll is not None and obj.name in src_coll.objects:
                src_coll.objects.unlink(obj)
            if obj.name not in asset_coll.objects:
                asset_coll.objects.link(obj)

        asset_coll.asset_mark()
        if asset_coll.asset_data is not None:
            asset_coll.asset_data.catalog_id = cat_uuid
            asset_coll.asset_data.description = desc
        created_assets.append(asset_coll.name)

    # Remove empty staging collection
    staging = bpy.data.collections.get("CameraRigs")
    if staging is not None and len(staging.objects) == 0:
        bpy.data.collections.remove(staging)

    blend_path = out_dir / "camrig_library.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    assert blend_path.exists() and blend_path.stat().st_size > 4096
    print(
        "[ASSETS] Built library:",
        json.dumps({
            "runtime": runtime,
            "blend": str(blend_path),
            "catalog": str(cats_path),
            "assets": created_assets,
        }),
    )


if __name__ == "__main__":
    main()
