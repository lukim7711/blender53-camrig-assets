"""Single atomic MCP entrypoint with Transactional Fallback Ladder (Phase 1A)."""
from __future__ import annotations

from typing import Any
import bpy
from mathutils import Vector
from .camrig_anim import write_slotted_camera_move
from .camrig_audit import audit_camera_occlusion
from .camrig_registry import load_registry, select_scale_profile, validate_shot_spec
from .camrig_rigs import build_decoupled_rig
from .camrig_solver import solve_iterative_framing
from .camrig_state import SceneTransaction
from .camrig_targets import (
    get_evaluated_world_points,
    get_target_forward_vector,
    resolve_target_objects,
)


def inspect_scene_targets(
    scene: bpy.types.Scene,
    target_names: list[str],
) -> dict[str, Any]:
    """Read-only MCP Step 1: resolve targets, evaluated bounds, and forward vector."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    roots, meshes = resolve_target_objects(target_names)
    _, center, diameter, b_min, b_max = get_evaluated_world_points(meshes, depsgraph)
    fwd = get_target_forward_vector(roots[0], depsgraph)
    return {
        "root_targets": [r.name for r in roots],
        "resolved_meshes": [m.name for m in meshes],
        "center": [round(v, 4) for v in center],
        "diameter_m": round(diameter, 4),
        "b_min": [round(v, 4) for v in b_min],
        "b_max": [round(v, 4) for v in b_max],
        "forward_vec": [round(v, 4) for v in fwd],
        "frame_range": [scene.frame_start, scene.frame_end],
    }


def _compute_eye_point(
    posture: str,
    b_min: Vector,
    b_max: Vector,
    center: Vector,
) -> Vector | None:
    if posture == "inanimate":
        return None
    h = max(b_max.z - b_min.z, 1e-4)
    eye_ratio = 0.91 if posture == "standing" else 0.86
    return Vector((center.x, center.y, b_min.z + eye_ratio * h))


def _evaluate_attempt(
    scene: bpy.types.Scene,
    reg: dict[str, Any],
    spec: dict[str, Any],
    azimuth_deg: float,
    elevation_deg: float,
    lens_override_mm: float | None,
    hide_occluder_names: list[str],
    force_fail_test: bool = False,
) -> dict[str, Any]:
    """Run one atomic transactional placement + numeric audit attempt."""
    preset = reg["presets"][spec["preset_id"]]
    f_scale = reg["framing_scales"][spec["framing_scale"]]
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()

    with SceneTransaction(scene, shot_id=spec["shot_id"]) as tx:
        for occ_name in hide_occluder_names:
            occ_obj = bpy.data.objects.get(occ_name)
            if occ_obj is not None:
                tx.track_hide_render(occ_obj)
                occ_obj.hide_render = True

        depsgraph.update()
        roots, meshes = resolve_target_objects(spec["targets"])
        posture = spec["target_posture"]
        z_slice = tuple(f_scale["z_slice"][posture])

        _, full_center, full_diameter, full_min, full_max = get_evaluated_world_points(
            meshes, depsgraph, z_slice=(0.0, 1.0), use_vertex_filter=False
        )
        pts, datum, _, _, _ = get_evaluated_world_points(
            meshes,
            depsgraph,
            z_slice=z_slice,
            use_vertex_filter=bool(f_scale["use_vertex_filter"]),
        )
        if "aim_z_bias" in preset and z_slice == (0.0, 1.0):
            h_full = max(full_max.z - full_min.z, 1e-4)
            datum = Vector((datum.x, datum.y, full_min.z + float(preset["aim_z_bias"]) * h_full))

        scale_id, scale_prof = select_scale_profile(reg, full_diameter, indoor=bool(spec["indoor"]))
        fwd = get_target_forward_vector(roots[0], depsgraph, spec["target_forward_axis"])

        rig = build_decoupled_rig(scene, spec["shot_id"], topology=preset["rig_topology"], tx=tx)
        cam_data = rig["camera"].data
        cam_data.clip_start = scale_prof["clip_start_m"]
        cam_data.clip_end = scale_prof["clip_end_m"]

        default_lens = (
            preset.get("preferred_lens_mm")
            or (
                scale_prof.get("indoor_default_lens_mm", scale_prof["default_lens_mm"])
                if spec["indoor"]
                else scale_prof["default_lens_mm"]
            )
        )
        if lens_override_mm is not None:
            lens_mm = float(lens_override_mm)
        elif spec.get("lens_mm") is not None:
            lens_mm = float(spec["lens_mm"])
        else:
            lens_mm = float(default_lens)

        lens_min = max(float(scale_prof["lens_min_mm"]), float(f_scale.get("min_lens_mm", 0.0)))
        lens_mm = max(lens_min, min(float(scale_prof["lens_max_mm"]), lens_mm))

        # Ensure floor clearance always exceeds clearance_radius to avoid self-collision with floor
        clearance_r = float(scale_prof["clearance_radius_m"])
        floor_clearance = max(float(preset["angle_bounds"]["floor_clearance_m"]), clearance_r + 0.05)

        scene.render.resolution_x = int(spec["resolution"][0])
        scene.render.resolution_y = int(spec["resolution"][1])

        framing = solve_iterative_framing(
            scene=scene,
            depsgraph=depsgraph,
            rig=rig,
            pts=pts,
            datum=datum,
            target_forward=fwd,
            azimuth_deg=azimuth_deg,
            elevation_deg=elevation_deg,
            lens_mm=lens_mm,
            lens_min_mm=lens_min,
            target_fill=float(f_scale["target_fill"]),
            edge_margin_min=float(preset["verification_gates"]["edge_margin_min"]),
            floor_z=spec["floor_z"],
            floor_clearance_m=floor_clearance,
            apply_2pt_shift=(preset["rig_topology"] == "TOPO_ARCH_2PT"),
        )

        motion = spec["motion"]
        write_slotted_camera_move(
            shot_id=spec["shot_id"],
            rig=rig,
            frame_start=spec["frame_start"],
            frame_end=spec["frame_end"],
            orbit_deg=motion["orbit_deg"],
            dolly_scale=motion["dolly_scale"],
            roll_delta_deg=motion["roll_delta_deg"],
            lens_end_mm=motion["lens_end_mm"],
            floor_z=spec["floor_z"],
            floor_clearance_m=floor_clearance,
            interpolation=motion["interpolation"],
            tx=tx,
        )

        gates = preset["verification_gates"]
        eye_pt = (
            _compute_eye_point(posture, full_min, full_max, full_center)
            if gates.get("require_eye_ray_clear", False)
            else None
        )
        audit = audit_camera_occlusion(
            scene=scene,
            depsgraph=depsgraph,
            cam_obj=rig["camera"],
            mesh_targets=meshes,
            clearance_radius_m=clearance_r,
            eye_point=eye_pt,
        )

        cov = max(float(framing["width_cov"]), float(framing["height_cov"]))
        gate_failures: list[str] = []
        if force_fail_test:
            gate_failures.append("FORCED_ROLLBACK_TEST")
        if framing["edge_clipped"]:
            gate_failures.append("EDGE_CLIPPED")
        if not (f_scale["coverage_min"] <= cov <= f_scale["coverage_max"]):
            gate_failures.append(f"COVERAGE_OUT_OF_BOUNDS({cov})")
        if float(audit["visibility_ratio"]) < float(gates["min_visibility_ratio"]):
            gate_failures.append(f"LOW_VISIBILITY({audit['visibility_ratio']})")
        if gates.get("require_eye_ray_clear", False) and not audit["eye_ray_clear"]:
            gate_failures.append("EYE_RAY_OCCLUDED")
        if audit["inside_objects"] or audit["clearance_hits"]:
            gate_failures.append("CAMERA_COLLISION")
        if "assert_actual_elevation_deg_max" in gates:
            actual_el = float(framing["actual_elevation_deg"])
            if not framing["floor_constrained"]:
                if actual_el > float(gates["assert_actual_elevation_deg_max"]):
                    gate_failures.append(f"ELEVATION_COLLAPSE({actual_el})")
            else:
                # Physics-bounded low-angle check: must stay clearly upward (<= -5 deg)
                # and genuinely hug the floor clearance plane (no eye-level regression)
                floor_limit = float(spec["floor_z"] or 0.0) + floor_clearance + 0.05
                if actual_el > -5.0 or float(framing["camera_z_m"]) > floor_limit:
                    gate_failures.append(f"ELEVATION_COLLAPSE_FLOOR({actual_el})")

        if gate_failures:
            return {
                "status": "FAILED_ROLLED_BACK",
                "scale_profile": scale_id,
                "gate_failures": gate_failures,
                "framing": framing,
                "occlusion": audit,
                "hidden_occluders": list(hide_occluder_names),
            }

        tx.commit()
        return {
            "status": "PASSED",
            "scale_profile": scale_id,
            "camera_name": rig["camera"].name,
            "framing": framing,
            "occlusion": audit,
            "hidden_occluders": list(hide_occluder_names),
        }


def _collect_blocking_enclosures(audit: dict[str, Any], require_tag: str | None) -> list[str]:
    """Identify blocking non-target walls/enclosures eligible for hide_render fallback."""
    candidates: list[str] = []
    occluders = audit.get("occluders") or {}
    for name, _ in sorted(occluders.items(), key=lambda kv: kv[1], reverse=True):
        if name not in candidates:
            candidates.append(name)
    for name in list(audit.get("inside_objects") or []) + list(audit.get("clearance_hits") or []):
        if name not in candidates:
            candidates.append(name)

    eligible: list[str] = []
    for name in candidates:
        obj = bpy.data.objects.get(name)
        if obj is None or obj.type != "MESH":
            continue
        if require_tag is None or obj.get("camrig_tag") == require_tag:
            eligible.append(name)
    return eligible


def apply_and_audit_shot(
    scene: bpy.types.Scene,
    raw_spec: dict[str, Any],
    force_fail_test: bool = False,
    enable_fallback: bool = True,
) -> dict[str, Any]:
    """
    Atomic MCP Step 3-5: validate spec, run initial attempt, and if gates fail,
    step through the preset's deterministic fallback_ladder (capped at 3 steps)
    with full transactional rollback between attempts.
    """
    reg = load_registry()
    spec = validate_shot_spec(raw_spec, reg)
    preset = reg["presets"][spec["preset_id"]]

    base_az = float(spec["azimuth_deg"])
    base_el = float(spec["elevation_deg"])
    az_lo, az_hi = preset["angle_bounds"]["azimuth_deg_range"]

    res = _evaluate_attempt(
        scene, reg, spec, base_az, base_el, spec.get("lens_mm"), [], force_fail_test=force_fail_test
    )
    if res["status"] == "PASSED" or force_fail_test or not enable_fallback:
        res["fallback_history"] = []
        return res

    history: list[dict[str, Any]] = [{"step": 0, "action": "INITIAL", "failures": res["gate_failures"]}]
    ladder = preset.get("fallback_ladder", [])[:3]
    current_lens = float(res["framing"]["lens_mm"])
    last_res = res

    for step_cfg in ladder:
        action = step_cfg["action"]
        step_num = step_cfg["step"]

        if action == "AZIMUTH_NUDGE":
            for delta in step_cfg.get("deltas_deg", []):
                cand_az = base_az + float(delta)
                if not (az_lo <= cand_az <= az_hi):
                    continue
                if step_cfg.get("preserve_180_axis", False) and (cand_az * base_az < 0.0):
                    continue
                cand = _evaluate_attempt(scene, reg, spec, cand_az, base_el, spec.get("lens_mm"), [])
                history.append({"step": step_num, "action": f"AZIMUTH_NUDGE({delta:+g})", "status": cand["status"]})
                last_res = cand
                if cand["status"] == "PASSED":
                    cand["fallback_history"] = history
                    return cand

        elif action == "WIDEN_LENS_STEP":
            min_l = float(step_cfg.get("min_lens_mm", 24.0))
            cand_lens = max(min_l, min(current_lens - 10.0, current_lens * 0.72))
            if cand_lens < current_lens - 0.5:
                cand = _evaluate_attempt(scene, reg, spec, base_az, base_el, cand_lens, [])
                history.append({"step": step_num, "action": f"WIDEN_LENS({cand_lens:.1f}mm)", "status": cand["status"]})
                last_res = cand
                current_lens = float(cand["framing"]["lens_mm"])
                if cand["status"] == "PASSED":
                    cand["fallback_history"] = history
                    return cand
            else:
                history.append({"step": step_num, "action": f"WIDEN_LENS_SKIPPED({current_lens:.1f}mm)", "status": "SKIPPED"})

        elif action == "HIDE_RENDER_BACK_WALL":
            req_tag = step_cfg.get("require_tag")
            blockers = _collect_blocking_enclosures(last_res["occlusion"], req_tag)
            if blockers:
                cand = _evaluate_attempt(scene, reg, spec, base_az, base_el, current_lens, blockers)
                history.append({"step": step_num, "action": f"HIDE_RENDER({blockers})", "status": cand["status"]})
                last_res = cand
                if cand["status"] == "PASSED":
                    cand["fallback_history"] = history
                    return cand

        elif action == "ESCALATE_PRESET":
            target_pid = step_cfg["target_preset_id"]
            esc_spec = dict(spec, preset_id=target_pid, azimuth_deg=None, elevation_deg=None)
            esc_res = apply_and_audit_shot(scene, esc_spec, enable_fallback=False)
            history.append({"step": step_num, "action": f"ESCALATE({target_pid})", "status": esc_res["status"]})
            last_res = esc_res
            if esc_res["status"] == "PASSED":
                esc_res["fallback_history"] = history
                return esc_res

    last_res["status"] = "BLOCKED_GEOMETRY"
    last_res["fallback_history"] = history
    return last_res
