"""Render-aware occlusion auditor, manifold inside-mesh check, and eye-ray check."""
from __future__ import annotations

import bpy
from mathutils import Vector
from .camrig_targets import get_evaluated_world_points


def _is_transparent_ignorable(obj: bpy.types.Object) -> bool:
    return bool(obj.get("transparent_occluder_ignore", False))


def ray_cast_render_visible(
    scene: bpy.types.Scene,
    depsgraph: bpy.types.Depsgraph,
    origin: Vector,
    direction: Vector,
    max_distance: float,
    ignore_names: set[str],
    max_hops: int = 8,
) -> tuple[bool, bpy.types.Object | None, Vector | None]:
    """
    Wrapper around scene.ray_cast that skips objects with hide_render=True,
    transparent_occluder_ignore=True, or names in ignore_names (fixes Audit A1 & A11).
    """
    cur_origin = origin.copy()
    remaining = max_distance
    dir_n = direction.normalized()

    for _ in range(max_hops):
        if remaining <= 1e-4:
            return False, None, None
        hit, loc, _, _, hit_obj, _ = scene.ray_cast(
            depsgraph, cur_origin, dir_n, distance=remaining
        )
        if not hit or hit_obj is None:
            return False, None, None

        if hit_obj.hide_render or hit_obj.name in ignore_names or _is_transparent_ignorable(hit_obj):
            step = (loc - cur_origin).length + 0.005
            cur_origin = cur_origin + dir_n * step
            remaining -= step
            continue
        return True, hit_obj, loc

    return False, None, None


def _is_closed_manifold(obj_eval: bpy.types.Object) -> bool:
    """Quick edge-face incidence check to skip parity test on single-sided walls."""
    mesh = obj_eval.to_mesh()
    try:
        if len(mesh.polygons) < 4 or len(mesh.edges) == 0:
            return False
        edge_counts: dict[tuple[int, int], int] = {}
        for poly in mesh.polygons:
            for e in poly.edge_keys:
                edge_counts[e] = edge_counts.get(e, 0) + 1
        return all(c == 2 for c in edge_counts.values())
    finally:
        obj_eval.to_mesh_clear()


def audit_camera_occlusion(
    scene: bpy.types.Scene,
    depsgraph: bpy.types.Depsgraph,
    cam_obj: bpy.types.Object,
    mesh_targets: list[bpy.types.Object],
    clearance_radius_m: float = 0.15,
    eye_point: Vector | None = None,
) -> dict[str, object]:
    """
    Deterministic render-aware 9-ray visibility + optional eye-line ray +
    6-axis physical clearance + manifold-safe inside-mesh audit.
    """
    depsgraph.update()
    cam_eval = cam_obj.evaluated_get(depsgraph)
    cam_pos = cam_eval.matrix_world.translation.copy()
    target_names = {t.name for t in mesh_targets}

    clearance_hits: list[str] = []
    for axis in (
        Vector((1, 0, 0)), Vector((-1, 0, 0)),
        Vector((0, 1, 0)), Vector((0, -1, 0)),
        Vector((0, 0, 1)), Vector((0, 0, -1)),
    ):
        hit, hit_obj, _ = ray_cast_render_visible(
            scene, depsgraph, cam_pos, axis, clearance_radius_m, target_names
        )
        if hit and hit_obj is not None:
            clearance_hits.append(hit_obj.name)

    inside_objects: list[str] = []
    for obj in scene.objects:
        if (
            obj.type != "MESH"
            or obj.hide_render
            or obj.name in target_names
            or _is_transparent_ignorable(obj)
        ):
            continue
        obj_eval = obj.evaluated_get(depsgraph)
        mw = obj_eval.matrix_world
        if abs(mw.determinant()) < 1e-8:
            continue
        local_cam = mw.inverted() @ cam_pos
        ok, loc, normal, _ = obj_eval.closest_point_on_mesh(local_cam)
        if ok and (cam_pos - (mw @ loc)).length < 1.5:
            if normal.dot(local_cam - loc) < -1e-4 and _is_closed_manifold(obj_eval):
                hits = 0
                origin = local_cam.copy()
                for _ in range(16):
                    h, hloc, _, _ = obj_eval.ray_cast(origin, Vector((1.0, 0.0, 0.0)))
                    if not h:
                        break
                    hits += 1
                    origin = hloc + Vector((1e-3, 0.0, 0.0))
                if hits % 2 == 1:
                    inside_objects.append(obj.name)

    _, center, _, b_min, b_max = get_evaluated_world_points(mesh_targets, depsgraph)
    sample_pts = [center] + [
        Vector((x, y, z))
        for x in (b_min.x, b_max.x)
        for y in (b_min.y, b_max.y)
        for z in (b_min.z, b_max.z)
    ]

    visible_count = 0
    occluders: dict[str, int] = {}
    for pt in sample_pts:
        vec = pt - cam_pos
        dist = vec.length
        if dist < 1e-4:
            continue
        direction = vec / dist
        hit, hit_obj, _ = ray_cast_render_visible(
            scene,
            depsgraph,
            cam_pos + direction * 0.01,
            direction,
            max(dist - 0.02, 0.01),
            target_names,
        )
        if not hit:
            visible_count += 1
        elif hit_obj is not None:
            occluders[hit_obj.name] = occluders.get(hit_obj.name, 0) + 1

    eye_ray_clear = True
    if eye_point is not None:
        e_vec = eye_point - cam_pos
        e_dist = e_vec.length
        if e_dist > 1e-4:
            e_dir = e_vec / e_dist
            e_hit, _, _ = ray_cast_render_visible(
                scene, depsgraph, cam_pos + e_dir * 0.01, e_dir, max(e_dist - 0.02, 0.01), target_names
            )
            eye_ray_clear = not e_hit

    vis_ratio = visible_count / max(len(sample_pts), 1)
    return {
        "visibility_ratio": round(vis_ratio, 3),
        "eye_ray_clear": eye_ray_clear,
        "occluders": occluders,
        "clearance_hits": sorted(set(clearance_hits)),
        "inside_objects": inside_objects,
        "passed": (vis_ratio >= 0.78 and eye_ray_clear and not inside_objects and not clearance_hits),
    }
