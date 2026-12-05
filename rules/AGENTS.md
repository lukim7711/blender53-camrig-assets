# AGENTS.md — Protokol Eksekusi Kamera Blender 5.3.0 (antigravity-cli + Blender MCP)

Seluruh panggilan ke Blender melalui tool MCP `execute_blender_code` wajib mengimpor `engine.mcp_bootstrap` (dilarang menulis skrip manipulasi kamera `bpy` ad-hoc):

1. **Introspection (1× Read-Only MCP):**
   Jalankan via `execute_blender_code`:
   `sys.path.insert(0, "<repo>"); from engine.mcp_bootstrap import mcp_inspect_json; print(mcp_inspect_json(["TargetName"]))`
2. **Validasi Lokal:** Bentuk `shot_spec` JSON mengacu pada `registry/camera_registry.json`, lalu validasi lokal via `camrig_registry.validate_shot_spec(spec)` sebelum mengirim panggilan MCP.
3. **Eksekusi Atomik + Transaksional:**
   Jalankan via `execute_blender_code`:
   `from engine.mcp_bootstrap import mcp_apply_shot_json; print(mcp_apply_shot_json(shot_spec))`
4. **Fallback Terkendali:** Biarkan engine menjalankan `fallback_ladder` (maks 3 langkah dengan rollback otomatis). Jika status akhir `BLOCKED_GEOMETRY`, laporkan penyebab pasti ke user tanpa melonggarkan gerbang validasi.
5. **Contact Sheet Cepat:** Hanya setelah numeric gate lulus, render preview cepat Workbench dan periksa arah hadap, pemisahan siluet, serta kesesuaian brief.
6. **Headless Production Export:** Simpan `.blend`, lalu jalankan `export_previs.py` via `blender --background --python-exit-code 1` di luar soket MCP.
