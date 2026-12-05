# CONSTRAINTS.md — Invariant Produksi Kamera 3D

- **Target Runtime:** Blender >= 5.3.0 dengan kompatibilitas Python 3.13-safe (`from __future__ import annotations`, tanpa fitur eksklusif 3.14) di dalam `engine/`.
- **Zero Ad-Hoc `bpy`:** Seluruh mutasi rig, animasi, dan render wajib melewati API publik `engine/camrig_mcp_entry.py`.
- **Immutable Verification Gates:** Agent dilarang menurunkan `min_visibility_ratio`, `coverage_min`, atau melonggarkan batas elevasi untuk memaksa status `PASS`.
- **Mandatory Rollback:** Setiap kegagalan eksekusi atau perpindahan langkah fallback wajib memulihkan `hide_render`, `compositor_effects`, `view_layers`, dan menghapus `CAMRIG_*` yatim melalui `SceneTransaction`.
- **32-Bit Depth EXR:** Pass `Depth` dan `Normal` pada `OPEN_EXR_MULTILAYER` wajib `color_depth = "32"` dengan pola nama `aux_####`.
- **180-Degree Lock:** Pada `SPEC_RELATIONAL_OTS`, langkah fallback tidak boleh membalik sisi normal garis aksi (180°).
