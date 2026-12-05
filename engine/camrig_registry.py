"""Pure-Python loader & validator for camera_registry.json and shot_spec."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

DEFAULT_REGISTRY_PATH = Path(__file__).resolve().parent.parent / "registry" / "camera_registry.json"
SHOT_ID_RE = re.compile(r"^[A-Za-z0-9_]{2,32}$")


def load_registry(path: Path | str = DEFAULT_REGISTRY_PATH) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as fh:
        return json.load(fh)


def select_scale_profile(
    registry: dict[str, Any],
    diameter_m: float,
    indoor: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Select one of the 5 deterministic Scale Profiles from evaluated diameter D."""
    profiles = registry["scale_profiles"]
    if diameter_m < 0.25:
        return "SCALE_MICRO", profiles["SCALE_MICRO"]
    if diameter_m < 1.2:
        return "SCALE_PROP", profiles["SCALE_PROP"]
    if diameter_m < 6.0:
        return "SCALE_SUBJECT", profiles["SCALE_SUBJECT"]
    if indoor:
        return "SCALE_INT_ENV", profiles["SCALE_INT_ENV"]
    return "SCALE_EXT_ENV", profiles["SCALE_EXT_ENV"]


def validate_shot_spec(
    spec: dict[str, Any],
    registry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Validate and normalize a Shot Spec locally before touching Blender MCP.
    Raises ValueError with explicit valid choices on any violation.
    """
    reg = registry if registry is not None else load_registry()
    errors: list[str] = []

    shot_id = spec.get("shot_id")
    if not isinstance(shot_id, str) or not SHOT_ID_RE.match(shot_id):
        errors.append("shot_id must match ^[A-Za-z0-9_]{2,32}$")

    preset_id = spec.get("preset_id")
    presets = reg["presets"]
    if preset_id not in presets:
        errors.append(f"Invalid preset_id {preset_id!r}. Valid: {sorted(presets.keys())}")
        raise ValueError("; ".join(errors))

    preset = presets[preset_id]
    targets = spec.get("targets")
    if not isinstance(targets, list) or not targets or not all(isinstance(t, str) and t for t in targets):
        errors.append("targets must be a non-empty list of object name strings")
    elif preset["requires_target_count"] == "2" and len(targets) != 2:
        errors.append(f"Preset {preset_id} requires exactly 2 targets, got {len(targets)}")
    elif preset["requires_target_count"] == "1" and len(targets) != 1:
        errors.append(f"Preset {preset_id} requires exactly 1 target, got {len(targets)}")

    f_start = spec.get("frame_start")
    f_end = spec.get("frame_end")
    if not isinstance(f_start, int) or not isinstance(f_end, int) or f_start < 1 or f_end < f_start:
        errors.append("frame_start and frame_end must be integers with 1 <= frame_start <= frame_end")

    framing_scale = spec.get("framing_scale") or preset["default_framing_scale"]
    if framing_scale not in preset["supported_framing_scales"]:
        errors.append(
            f"framing_scale {framing_scale!r} unsupported by {preset_id}. "
            f"Allowed: {preset['supported_framing_scales']}"
        )

    bounds = preset["angle_bounds"]
    az = spec.get("azimuth_deg")
    if az is not None:
        az_lo, az_hi = bounds["azimuth_deg_range"]
        if not (az_lo <= float(az) <= az_hi):
            errors.append(f"azimuth_deg={az} outside allowed range [{az_lo}, {az_hi}]")

    el = spec.get("elevation_deg")
    if el is not None:
        el_lo, el_hi = bounds["elevation_deg_range"]
        if not (el_lo <= float(el) <= el_hi):
            errors.append(f"elevation_deg={el} outside allowed range [{el_lo}, {el_hi}]")

    motion = dict(spec.get("motion") or {})
    allowed_moves = preset["motion_policy"]["allowed_moves"]
    move_type = motion.get("move_type", allowed_moves[0])
    if move_type not in allowed_moves:
        errors.append(f"move_type={move_type!r} not allowed for {preset_id}. Allowed: {allowed_moves}")

    video_target = spec.get("video_target", "FIRST_LAST_BRIDGE")
    orbit_deg = float(motion.get("orbit_deg", 0.0))
    max_orbit = (
        preset["motion_policy"]["max_orbit_deg_first_last"]
        if video_target == "FIRST_LAST_BRIDGE"
        else preset["motion_policy"]["max_orbit_deg_continuous"]
    )
    if abs(orbit_deg) > max_orbit + 1e-6:
        errors.append(
            f"|orbit_deg|={abs(orbit_deg)} exceeds {video_target} cap ({max_orbit} deg) for {preset_id}"
        )

    if errors:
        raise ValueError("Shot spec validation failed: " + "; ".join(errors))

    normalized = dict(spec)
    normalized["framing_scale"] = framing_scale
    normalized.setdefault("target_posture", "inanimate")
    normalized.setdefault("target_forward_axis", "AUTO")
    normalized.setdefault("indoor", False)
    normalized.setdefault("floor_z", 0.0)
    normalized["azimuth_deg"] = bounds["azimuth_deg_default"] if az is None else float(az)
    normalized["elevation_deg"] = bounds["elevation_deg_default"] if el is None else float(el)
    normalized.setdefault("roll_deg", 0.0)
    normalized["video_target"] = video_target
    normalized.setdefault("resolution", [1280, 720])
    normalized["motion"] = {
        "move_type": move_type,
        "orbit_deg": orbit_deg,
        "dolly_scale": float(motion.get("dolly_scale", 1.0)),
        "roll_delta_deg": float(motion.get("roll_delta_deg", 0.0)),
        "lens_end_mm": motion.get("lens_end_mm"),
        "interpolation": motion.get("interpolation", preset["motion_policy"]["interpolation_default"]),
    }
    return normalized
