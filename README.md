# Blender 5.3.0 Camera Asset Engine (`blender53-camrig-assets`)

Arsitektur deterministik aset angle kamera 3D untuk dijalankan oleh AI agent (`antigravity-cli`) melalui **Blender MCP** pada **Blender 5.3.0**.

## Struktur Direktori
- `registry/camera_registry.json` — Katalog 5 Scale Profiles, 6 Framing Scales, dan 10 Camera Presets non-redundan.
- `registry/shot_spec.schema.json` — JSON Schema validator lokal untuk payload agent.
- `engine/` — Modul Python 3.13-safe (`bpy.data`-only) dengan `SceneTransaction` rollback, vertex-filtered `z_slice`, `UP_POLE` parented, render-aware occlusion audit, Semantic Colorizer, Blender 5.3 Compositor Effects Stack + 32-bit EXR, dan *transactional fallback ladder*.
- `tests/phase0_smoke_blender53.py` — Uji asap *headless* Phase 0.
- `tests/phase1a_benchmark_blender53.py` — Uji benchmark otomatis Phase 1A (`S1`, `S2`, `S3`, `S7`, `S8` × 16:9 & 9:16).
- `rules/AGENTS.md` & `rules/CONSTRAINTS.md` — Kontrak operasional dan guardrail agent.

## Cara Menjalankan Uji di Blender 5.3.0

### Phase 0 (Smoke Gate)
```bash
blender --background --factory-startup --python-exit-code 1 \
  --python tests/phase0_smoke_blender53.py -- --out-dir ./phase0_out
```

### Phase 1A (Synthetic Unit Benchmarks)
```bash
blender --background --factory-startup --python-exit-code 1 \
  --python tests/phase1a_benchmark_blender53.py -- --out-dir ./phase1a_out
```
Tambahkan `--render-previews` untuk mengekspor PNG Workbench dari setiap skenario benchmark.
