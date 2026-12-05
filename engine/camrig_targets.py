"""Target resolver (recursive hierarchy), facing extractor, and vertex-filtered z_slice."""
from __future__ import annotations

from typing import Iterable
import bpy
from mathutils import Vector


def resolve_target_objects(target_names: list[str]) -> tuple[list[bpy.types.Object], list[bpy.types.Object]]:
    """
    Validate root target names and recursively expand EMPTY/ARMATURE hierarchies
    into all renderable child MESH objects (fixing empty bound_box bugs).
    Returns (root_targets, expanded_render_meshes).
    """
    roots: list[bpy.types.Object] = []
    missing: list[str] = []
    for name in target_names:
        obj = bpy.data.objects.get(name)
        if obj is None:
            missing.append(name)
        else:
            roots.append(obj)
    if missing:
        available = sorted(o.name for o in bpy.data.objects if o.type in {"MESH", "ARMATURE", "EMPTY"})[:25]
        raise KeyError(f"Missing target object(s): {missing}. Available sample: {available}")

    meshes: list[bpy.types.Object] = []
    seen: set[str] = set()
    for root in roots:
        candidates = [root] + list(root.children_recursive)
        for cand in candidates:
            if cand.type == "MESH" and not cand.hide_render and cand.name not in seen:
                meshes.append(cand)
                seen.add(cand.name)

    if not meshes:
        raise ValueError(f"Target hierarchy {target_names} contains zero renderable MESH objects.")
    return roots, meshes


def get_target_forward_vector(
    root_obj: bpy.types.Object,
    depsgraph: bpy.types.Depsgraph,
    forward_axis: str = "AUTO",
) -> Vector:
    """
    Compute horizontal unit forward vector in world space.
    Default AUTO uses Blender object local -Y projected onto XY plane.
    """
    axis_map = {
        "AUTO": Vector((0.0, -1.0, 0.0)),
        "-Y": Vector((0.0, -1.0, 0.0)),
        "+Y": Vector((0.0, 1.0, 0.0)),
        "+X": Vector((1.0, 0.0, 0.0)),
        "-X": Vector((-1.0, 0.0, 0.0)),
    }
    local_fwd = axis_map.get(forward_axis, Vector((0.0, -1.0, 0.0)))
    obj_eval = root_obj.evaluated_get(depsgraph)
    world_fwd = (obj_eval.matrix_world.to_3x3() @ local_fwd)
    world_fwd.z = 0.0
    if world_fwd.length < 1e-5:
        return Vector((0.0, -1.0, 0.0))
    return world_fwd.normalized()


def get_evaluated_world_points(
    mesh_targets: Iterable[bpy.types.Object],
    depsgraph: bpy.types.Depsgraph,
    z_slice: tuple[float, float] = (0.0, 1.0),
    use_vertex_filter: bool = False,
) -> tuple[list[Vector], Vector, float, Vector, Vector]:
    """
    Extract evaluated world points with true vertex-filtered z_slice
    (prevents T-pose / outstretched arms from inflating MCU/CU head width).
    Returns (pts, center, diameter, b_min, b_max).
    """
    need_verts = use_vertex_filter or (z_slice != (0.0, 1.0))
    raw_pts: list[Vector] = []

    for obj in mesh_targets:
        obj_eval = obj.evaluated_get(depsgraph)
        mw = obj_eval.matrix_world
        if need_verts and obj_eval.type == "MESH":
            mesh = obj_eval.to_mesh()
            try:
                vcount = len(mesh.vertices)
                if vcount > 0:
                    step = max(1, vcount // 1024)
                    raw_pts.extend(mw @ v.co for v in mesh.vertices[::step])
                    if z_slice == (0.0, 1.0):
                        raw_pts.extend(mw @ Vector(c) for c in obj_eval.bound_box)
            finally:
                obj_eval.to_mesh_clear()
        else:
            raw_pts.extend(mw @ Vector(c) for c in obj_eval.bound_box)

    if not raw_pts:
        raise ValueError("Target meshes produced zero evaluated world points.")

    zs_all = [p.z for p in raw_pts]
    z_min_all, z_max_all = min(zs_all), max(zs_all)
    h_all = max(z_max_all - z_min_all, 1e-4)

    if z_slice != (0.0, 1.0):
        z_lo = z_min_all + z_slice[0] * h_all
        z_hi = z_min_all + z_slice[1] * h_all
        sliced = [p for p in raw_pts if z_lo <= p.z <= z_hi]
        if len(sliced) >= 4:
            pts = sliced
        else:
            xs = [p.x for p in raw_pts]
            ys = [p.y for p in raw_pts]
            cx = 0.5 * (min(xs) + max(xs))
            cy = 0.5 * (min(ys) + max(ys))
            half_w = 0.25 * (max(xs) - min(xs))
            half_d = 0.25 * (max(ys) - min(ys))
            pts = [
                Vector((x, y, z))
                for x in (cx - half_w, cx + half_w)
                for y in (cy - half_d, cy + half_d)
                for z in (z_lo, z_hi)
            ]
    else:
        pts = raw_pts

    b_min = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    b_max = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center = (b_min + b_max) * 0.5
    diameter = (b_max - b_min).length
    return pts, center, diameter, b_min, b_max
