"""Helper bridge for invoking camrig_mcp_entry via Blender MCP execute_blender_code."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def ensure_repo_on_syspath(repo_dir: str | Path | None = None) -> str:
    root = Path(repo_dir).resolve() if repo_dir else Path(__file__).resolve().parent.parent
    s = str(root)
    if s not in sys.path:
        sys.path.insert(0, s)
    return s


def mcp_inspect_json(target_names: list[str]) -> str:
    """Single-call JSON wrapper for Blender MCP execute_blender_code."""
    import bpy
    from .camrig_mcp_entry import inspect_scene_targets
    return json.dumps(inspect_scene_targets(bpy.context.scene, target_names))


def mcp_apply_shot_json(shot_spec: dict[str, Any]) -> str:
    """Single-call JSON wrapper for Blender MCP execute_blender_code."""
    import bpy
    from .camrig_mcp_entry import apply_and_audit_shot
    return json.dumps(apply_and_audit_shot(bpy.context.scene, shot_spec))
