"""Single atomic MCP entrypoint with Transactional Fallback Ladder (v2.1.0 Hardened)."""
from __future__ import annotations

import math
from typing import Any
import bpy
from mathutils import Vector
from .camrig_anim import write_slotted_camera_move
from .camrig_audit import audit_camera_occlusion
from .camrig_dynamic import (
    audit_multi_frame_sequence,
    solve_arc_pendulum_animation,
    solve_track_dynamic_animation,
)
from .camrig_registry import load_registry, select_scale_profile, validate_shot_spec
from .camrig_rigs import build_decoupled_rig
from .camrig_solver import solve_iterative_framing
from .camrig_specialized import (
    measure_vertical_tilt_deg,
    measure_zenith_up_step_deg,
    solve_attached_pov,
    solve_relational_ots,
)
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


def _resolve_motion_defaults(motion: dict[str, Any], preset: dict[str, Any], video_target: str) -> dict[str, Any]:
    """Apply semantic defaults for move_type when caller omits explicit orbit/dolly deltas."""
    m = dict(motion)
    mt = m["move_type"]
    if mt == "DOLLY_IN" and abs(m["dolly_scale"] - 1.0) < 1e-3:
        m["dolly_scale"] = 0.85
    elif mt == "DOLLY_OUT" and abs(m["dolly_scale"] - 1.0) < 1e-3:
        m["dolly_scale"] = 1.20
    elif mt == "ORBIT_ARC" and abs(m["orbit_deg"]) < 1e-3:
        cap = (
            preset["motion_policy"]["max_orbit_deg_first_last"]
            if video_target == "FIRST_LAST_BRIDGE"
            else preset["motion_policy"]["max_orbit_deg_continuous"]
        )
        m["orbit_deg"] = min(25.0, float(cap))
    return m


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
    topology = preset["rig_topology"]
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
        scale_id, scale_prof = select_scale_profile(reg, full_diameter, indoor=bool(spec["indoor"]))

        if scale_id not in preset["allowed_scale_profiles"]:
            return {
                "status": "FAILED_ROLLED_BACK",
                "scale_profile": scale_id,
                "gate_failures": [f"SCALE_PROFILE_DISALLOWED({scale_id})"],
                "framing": {"lens_mm": float(scale_prof["default_lens_mm"])},
                "occlusion": {"visibility_ratio": 0.0, "occluders": {}, "clearance_hits": [], "inside_objects": []},
                "hidden_occluders": list(hide_occluder_names),
            }

        fwd = get_target_forward_vector(roots[0], depsgraph, spec["target_forward_axis"])
        rig = build_decoupled_rig(scene, spec["shot_id"], topology=topology, tx=tx)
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

        clearance_r = (
            float(scale_prof.get("cabin_clearance_radius_m", scale_prof["clearance_radius_m"]))
            if spec.get("cabin_mode", False)
            else float(scale_prof["clearance_radius_m"])
        )
        preset_fc = float(preset["angle_bounds"]["floor_clearance_m"])
        if scale_id == "SCALE_MICRO":
            floor_clearance = clearance_r + 0.02
        else:
            floor_clearance = max(preset_fc, clearance_r + 0.05)

        scene.render.resolution_x = int(spec["resolution"][0])
        scene.render.resolution_y = int(spec["resolution"][1])

        rig["roll_carrier"].rotation_euler.z = math.radians(float(spec.get("roll_deg", 0.0)))

        motion = _resolve_motion_defaults(spec["motion"], preset, spec["video_target"])
        eye_pt: Vector | None = None
        audit_targets = meshes
        dynamic_handled = False

        if topology == "TOPO_RELATIONAL_OTS":
            _, fg_meshes = resolve_target_objects([spec["targets"][0]])
            _, bg_meshes = resolve_target_objects([spec["targets"][1]])
            ots_res = solve_relational_ots(
                scene=scene,
                depsgraph=depsgraph,
                rig=rig,
                fg_meshes=fg_meshes,
                bg_meshes=bg_meshes,
                lens_mm=lens_mm,
                ots_side=int(spec.get("ots_side", 1)),
                azimuth_nudge_deg=azimuth_deg - float(preset["angle_bounds"]["azimuth_deg_default"]),
            )
            eye_pt = ots_res.pop("eye_point")
            framing = ots_res
            audit_targets = bg_meshes + fg_meshes
        elif topology == "TOPO_ATTACHED_POV":
            sock = spec.get("pov_socket_local")
            framing = solve_attached_pov(
                scene=scene,
                depsgraph=depsgraph,
                rig=rig,
                host_root=roots[0],
                host_meshes=meshes,
                target_forward=fwd,
                lens_mm=lens_mm,
                socket_local=tuple(sock) if sock is not None else None,
                pov_anchor_name=spec.get("pov_anchor"),
                forward_axis=spec["target_forward_axis"],
            )
            audit_targets = meshes
        else:
            pts, datum, _, _, _ = get_evaluated_world_points(
                meshes,
                depsgraph,
                z_slice=z_slice,
                use_vertex_filter=bool(f_scale["use_vertex_filter"]),
            )
            if "aim_z_bias" in preset and z_slice == (0.0, 1.0):
                h_full = max(full_max.z - full_min.z, 1e-4)
                datum = Vector((datum.x, datum.y, full_min.z + float(preset["aim_z_bias"]) * h_full))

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
                apply_2pt_shift=(topology == "TOPO_ARCH_2PT"),
            )
            if topology == "TOPO_ARCH_2PT":
                depsgraph.update()
                cam_eval = rig["camera"].evaluated_get(depsgraph)
                framing["vertical_tilt_deg"] = measure_vertical_tilt_deg(scene, cam_eval, datum)
                framing["shift_y"] = round(float(cam_data.shift_y), 4)
            elif topology == "TOPO_ZENITH_POLE":
                framing["max_up_vector_step_deg"] = measure_zenith_up_step_deg(
                    scene, depsgraph, rig, datum, float(framing["distance_m"]),
                    [75.0, 82.5, 90.0, 97.5, 105.0], orbit_deg=45.0,
                )
            elif topology == "TOPO_TRACK_DYNAMIC":
                dyn = solve_track_dynamic_animation(
                    scene, spec["shot_id"], rig, meshes,
                    spec["frame_start"], spec["frame_end"],
                    distance_m=float(framing["distance_m"]),
                    elevation_deg=elevation_deg,
                    azimuth_deg=azimuth_deg,
                    tx=tx,
                )
                framing["dynamic_action_slots"] = dyn["action_slots"]
                dynamic_handled = True
            elif topology == "TOPO_ARC_PENDULUM":
                arc = solve_arc_pendulum_animation(
                    scene, spec["shot_id"], rig, datum,
                    spec["frame_start"], spec["frame_end"],
                    distance_m=float(framing["distance_m"]),
                    el_start_deg=elevation_deg,
                    el_end_deg=min(90.0, elevation_deg + 45.0),
                    orbit_deg=float(motion["orbit_deg"]),
                    tx=tx,
                )
                framing["max_up_vector_step_deg"] = arc["max_up_vector_step_deg"]
                dynamic_handled = True

            if preset["verification_gates"].get("require_eye_ray_clear", False):
                eye_pt = _compute_eye_point(posture, full_min, full_max, full_center)

        if not dynamic_handled:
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
        audit = audit_camera_occlusion(
            scene=scene,
            depsgraph=depsgraph,
            cam_obj=rig["camera"],
            mesh_targets=audit_targets,
            clearance_radius_m=clearance_r,
            eye_point=eye_pt,
        )

        has_motion = (
            spec["frame_end"] > spec["frame_start"]
            and (
                abs(motion["orbit_deg"]) > 1e-3
                or abs(motion["dolly_scale"] - 1.0) > 1e-3
                or topology in {"TOPO_TRACK_DYNAMIC", "TOPO_ARC_PENDULUM"}
            )
        )
        multi_audit: dict[str, Any] | None = None
        if has_motion and topology != "TOPO_ATTACHED_POV":
            sample_n = int(preset["motion_policy"].get("audit_sample_frames", 5))
            multi_audit = audit_multi_frame_sequence(
                scene=scene,
                cam_obj=rig["camera"],
                mesh_targets=audit_targets,
                frame_start=spec["frame_start"],
                frame_end=spec["frame_end"],
                sample_count=sample_n,
                min_visibility_ratio=float(gates["min_visibility_ratio"]),
                clearance_radius_m=clearance_r,
            )
            audit["multi_frame"] = multi_audit

        gate_failures: list[str] = []
        if force_fail_test:
            gate_failures.append("FORCED_ROLLBACK_TEST")

        if topology not in {"TOPO_ATTACHED_POV", "TOPO_RELATIONAL_OTS"}:
            cov = max(float(framing["width_cov"]), float(framing["height_cov"]))
            if framing["edge_clipped"]:
                gate_failures.append("EDGE_CLIPPED")
            if not (f_scale["coverage_min"] <= cov <= f_scale["coverage_max"]):
                gate_failures.append(f"COVERAGE_OUT_OF_BOUNDS({cov})")

        if topology != "TOPO_ATTACHED_POV":
            if float(audit["visibility_ratio"]) < float(gates["min_visibility_ratio"]):
                gate_failures.append(f"LOW_VISIBILITY({audit['visibility_ratio']})")
        if multi_audit is not None:
            min_ratio = float(gates.get("min_passing_frame_ratio", 1.0))
            if float(multi_audit["passing_frame_ratio"]) < min_ratio:
                gate_failures.append(f"MULTI_FRAME_OCCLUSION({multi_audit['passing_frame_ratio']})")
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
                fc_max = float(gates.get("assert_floor_constrained_elevation_deg_max", -5.0))
                floor_limit = float(spec["floor_z"] or 0.0) + floor_clearance + 0.05
                if actual_el > fc_max or float(framing["camera_z_m"]) > floor_limit:
                    gate_failures.append(f"ELEVATION_COLLAPSE_FLOOR({actual_el})")
        elif "elevation_tolerance_deg" in gates and topology not in {"TOPO_ATTACHED_POV", "TOPO_RELATIONAL_OTS"}:
            tol = float(gates["elevation_tolerance_deg"])
            actual_el = float(framing["actual_elevation_deg"])
            if abs(actual_el - elevation_deg) > tol:
                gate_failures.append(f"ELEVATION_DRIFT(req={elevation_deg},actual={actual_el})")

        if "max_vertical_tilt_deg" in gates:
            vt = float(framing.get("vertical_tilt_deg", 0.0))
            if vt > float(gates["max_vertical_tilt_deg"]):
                gate_failures.append(f"VERTICAL_KEYSTONING({vt})")

        if "max_up_vector_step_deg" in gates and "max_up_vector_step_deg" in framing:
            step = float(framing["max_up_vector_step_deg"])
            if step > float(gates["max_up_vector_step_deg"]):
                gate_failures.append(f"ZENITH_UP_FLIP({step})")

        if "min_screen_separation" in gates:
            sep = float(framing.get("screen_separation", 0.0))
            if sep < float(gates["min_screen_separation"]):
                gate_failures.append(f"OTS_LOW_SEPARATION({sep})")
        if "min_fg_bg_depth_ratio" in gates:
            dr = float(framing.get("fg_bg_depth_ratio", 0.0))
            if dr < float(gates["min_fg_bg_depth_ratio"]):
                gate_failures.append(f"OTS_LOW_DEPTH_RATIO({dr})")

        if gates.get("require_pov_foreground_anchor", False):
            if not framing.get("pov_anchor_visible", False):
                gate_failures.append("POV_ANCHOR_NOT_VISIBLE")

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


def _build_escalated_spec(spec: dict[str, Any], target_pid: str, reg: dict[str, Any]) -> dict[str, Any]:
    """Safely remap framing_scale, move_type, and orbit_deg for ESCALATE_PRESET (Fix #3)."""
    target_preset = reg["presets"][target_pid]
    esc = dict(spec)
    esc["preset_id"] = target_pid
    esc["azimuth_deg"] = None
    esc["elevation_deg"] = None

    if esc["framing_scale"] not in target_preset["supported_framing_scales"]:
        esc["framing_scale"] = target_preset["default_framing_scale"]

    motion = dict(esc.get("motion") or {})
    allowed_moves = target_preset["motion_policy"]["allowed_moves"]
    if motion.get("move_type") not in allowed_moves:
        motion["move_type"] = allowed_moves[0]
    max_orb = (
        target_preset["motion_policy"]["max_orbit_deg_first_last"]
        if esc["video_target"] == "FIRST_LAST_BRIDGE"
        else target_preset["motion_policy"]["max_orbit_deg_continuous"]
    )
    if abs(float(motion.get("orbit_deg", 0.0))) > max_orb:
        motion["orbit_deg"] = 0.0
    esc["motion"] = motion
    return esc


def apply_and_audit_shot(
    scene: bpy.types.Scene,
    raw_spec: dict[str, Any],
    force_fail_test: bool = False,
    enable_fallback: bool = True,
) -> dict[str, Any]:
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
            esc_spec = _build_escalated_spec(spec, target_pid, reg)
            esc_res = apply_and_audit_shot(scene, esc_spec, enable_fallback=False)
            history.append({"step": step_num, "action": f"ESCALATE({target_pid})", "status": esc_res["status"]})
            last_res = esc_res
            if esc_res["status"] == "PASSED":
                esc_res["fallback_history"] = history
                return esc_res

    last_res["status"] = "BLOCKED_GEOMETRY"
    last_res["fallback_history"] = history
    return last_res
