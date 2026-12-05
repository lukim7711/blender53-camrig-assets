# AGENTS.md — Protokol Eksekusi Kamera Blender 5.3.0 (antigravity-cli)

1. **Introspection (1× Read-Only MCP):** Panggil `inspect_scene_targets(target_names)` terlebih dahulu untuk memperoleh daftar mesh terverifikasi, bounding box, dan arah hadap.
2. **Validasi Lokal:** Bentuk `shot_spec` JSON mengacu pada `registry/camera_registry.json`, lalu validasi lokal via `camrig_registry.validate_shot_spec(spec)` sebelum mengirim panggilan MCP.
3. **Eksekusi Atomik + Transaksional:** Panggil `apply_and_audit_shot(shot_spec)` secara tunggal. Dilarang menulis kode `bpy` kamera ad-hoc.
4. **Fallback Terkendali:** Biarkan engine menjalankan `fallback_ladder` (maks 3 langkah dengan rollback otomatis). Jika status akhir `BLOCKED_GEOMETRY`, laporkan penyebab pasti ke user tanpa memodifikasi ambang batas.
5. **Contact Sheet Cepat:** Hanya setelah numeric gate lulus, render 3-panel `640x360` Workbench dan periksa arah hadap, pemisahan siluet, serta kesesuaian brief.
6. **Headless Production Export:** Simpan `.blend`, lalu jalankan export 1080p / MP4 / 32-bit EXR via `blender --background --python-exit-code 1` di luar soket MCP.
