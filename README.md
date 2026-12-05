# Blender 5.3.0 Camera Asset Engine (`blender53-camrig-assets`)

Arsitektur deterministik aset angle kamera 3D untuk dijalankan oleh AI agent (`antigravity-cli`) melalui **Blender MCP** pada **Blender 5.3.0**.

## Struktur Direktori
- `registry/camera_registry.json` — Katalog 5 Scale Profiles, 6 Framing Scales, dan 10 Camera Presets non-redundan.
- `registry/shot_spec.schema.json` — JSON Schema validator lokal untuk payload agent.
- `engine/` — Modul Python 3.13-safe (`bpy.data`-only):
  - `camrig_registry.py`, `camrig_state.py` (`SceneTransaction` rollback + Blender 5.3 `compositor_effects`)
  - `camrig_targets.py` (rekursi hierarki `EMPTY`/`ARMATURE`, facing vector, vertex-filtered `z_slice`)
  - `camrig_rigs.py` (7 topologi rig dengan `UP_POLE` parented ke `RIG_ROOT`)
  - `camrig_solver.py`, `camrig_specialized.py`, `camrig_dynamic.py`, `camrig_audit.py`
  - `camrig_anim.py` (Blender 5.3 Slotted Actions), `camrig_render.py` (Semantic Colorizer + 32-bit EXR), `camrig_mcp_entry.py`
- `export_previs.py` — Eksporter *headless* terpisah di luar MCP (`FIRST_LAST_BRIDGE` PNG & `CONTINUOUS_VIDEO_REF` 24 fps MP4 + 32-bit EXR).
- `tools/build_asset_library.py` — Pembangkit `assets/camrig_library.blend` + `assets/blender_assets.cats.txt`.
- `tools/run_phase3_ab_calibration.py` — Kalibrasi A/B shading (`FLAT_OBJECT_COLOR` vs `STUDIO_CAVITY` + 32-bit EXR).
- `tests/` — Suite uji otomatis Phase 0, Phase 1A (14 skenario), Phase 1B (12 skenario), dan Phase 2 (6 skenario stress 192 frame).
- `rules/AGENTS.md` & `rules/CONSTRAINTS.md` — Kontrak operasional dan guardrail agent.

## Alur Uji & Build Lengkap (Phase 0 → Phase 3)

```bash
# Phase 0 — Environment & API 5.3 Smoke Gate
blender --background --factory-startup --python-exit-code 1 \
  --python tests/phase0_smoke_blender53.py -- --out-dir ./phase0_out

# Phase 1A — 14 Synthetic Unit Benchmarks (S1, S2, S3, S7, S8)
blender --background --factory-startup --python-exit-code 1 \
  --python tests/phase1a_benchmark_blender53.py -- --out-dir ./phase1a_out

# Phase 1B — 12 Specialized Topology Benchmarks (S4, S5, S6, S9, S10)
blender --background --factory-startup --python-exit-code 1 \
  --python tests/phase1b_specialized_blender53.py -- --out-dir ./phase1b_out

# Phase 2 — 192-Frame Dynamic & Multi-Shot Stress Suite (D1–D5)
blender --background --factory-startup --python-exit-code 1 \
  --python tests/phase2_dynamic_stress_blender53.py -- --out-dir ./phase2_out

# Phase 3A — Generate Blender Asset Library (.blend + blender_assets.cats.txt)
blender --background --factory-startup --python-exit-code 1 \
  --python tools/build_asset_library.py -- --out-dir ./assets

# Phase 3B — Generate A/B Shading Calibration Pack (FLAT vs STUDIO_CAVITY + 32-bit EXR)
blender --background --factory-startup --python-exit-code 1 \
  --python tools/run_phase3_ab_calibration.py -- --out-dir ./phase3_out
```
