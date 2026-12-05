"""Blender 5.3.0 Deterministic Camera Asset Engine (Python 3.13-safe target)."""
from __future__ import annotations

__version__ = "2.0.0-phase1a"
MIN_BLENDER_VERSION = (5, 3, 0)


def assert_blender_runtime() -> dict[str, object]:
    """Verify Blender >= 5.3.0 and report embedded Python runtime."""
    import sys
    import bpy

    ver = tuple(bpy.app.version)
    if ver < MIN_BLENDER_VERSION:
        raise RuntimeError(
            f"Blender {MIN_BLENDER_VERSION} or newer required, found {ver}."
        )
    return {
        "blender_version": list(ver),
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "is_background": bool(bpy.app.background),
    }
