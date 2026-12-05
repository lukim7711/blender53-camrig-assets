"""Transactional Scene & Render State Guard (Snapshot / Rollback) for Blender 5.3.0."""
from __future__ import annotations

from typing import Any
import bpy


class SceneTransaction:
    """
    Context manager that snapshots mutable scene/render/compositor/object state
    and rolls back cleanly if an exception occurs or commit() is not called.
    """

    def __init__(self, scene: bpy.types.Scene, shot_id: str | None = None) -> None:
        self.scene = scene
        self.shot_id = shot_id
        self._committed = False
        self._render_snap: dict[str, Any] = {}
        self._eevee_samples_snap: int | None = None
        self._shading_snap: dict[str, Any] = {}
        self._view_snap: dict[str, Any] = {}
        self._view_layers_snap: dict[str, tuple[bool, bool, bool]] = {}
        self._hide_render_snap: dict[str, bool] = {}
        self._obj_color_snap: dict[str, tuple[float, float, float, float]] = {}
        self._has_comp_effects: bool = False
        self._comp_effects_snap: list[tuple[int, bool, bool, str | None]] = []
        self._comp_active_ptr: int | None = None
        self._comp_node_group_name: str | None = None
        self._orig_camera_name: str | None = None
        self._created_objects: set[str] = set()
        self._created_actions: set[str] = set()
        self._created_node_groups: set[str] = set()

    def __enter__(self) -> "SceneTransaction":
        sc = self.scene
        r = sc.render
        self._orig_camera_name = sc.camera.name if sc.camera is not None else None
        self._render_snap = {
            "engine": r.engine,
            "resolution_x": r.resolution_x,
            "resolution_y": r.resolution_y,
            "resolution_percentage": r.resolution_percentage,
            "use_sequencer": r.use_sequencer,
            "use_compositing": r.use_compositing,
            "use_border": r.use_border,
            "film_transparent": r.film_transparent,
            "use_motion_blur": r.use_motion_blur,
            "filepath": r.filepath,
            "media_type": getattr(r.image_settings, "media_type", None),
            "file_format": r.image_settings.file_format,
        }
        if hasattr(sc, "eevee") and hasattr(sc.eevee, "taa_render_samples"):
            self._eevee_samples_snap = int(sc.eevee.taa_render_samples)

        sh = sc.display.shading
        self._shading_snap = {
            "light": sh.light,
            "color_type": sh.color_type,
            "show_object_outline": sh.show_object_outline,
            "show_specular_highlight": sh.show_specular_highlight,
            "show_cavity": sh.show_cavity,
            "show_shadows": sh.show_shadows,
            "background_type": sh.background_type,
            "background_color": tuple(sh.background_color),
            "render_aa": sc.display.render_aa,
        }
        vs = sc.view_settings
        self._view_snap = {
            "view_transform": vs.view_transform,
            "look": vs.look,
            "exposure": vs.exposure,
        }
        self._view_layers_snap = {
            vl.name: (
                bool(vl.use),
                bool(getattr(vl, "use_pass_z", False)),
                bool(getattr(vl, "use_pass_normal", False)),
            )
            for vl in sc.view_layers
        }
        self._has_comp_effects = hasattr(sc, "compositor_effects")
        if self._has_comp_effects:
            self._comp_effects_snap = [
                (
                    eff.as_pointer(),
                    bool(getattr(eff, "enable_for_render", True)),
                    bool(getattr(eff, "enable_for_preview", True)),
                    eff.node_group.name if getattr(eff, "node_group", None) is not None else None,
                )
                for eff in sc.compositor_effects
            ]
            active_eff = getattr(sc.compositor_effects, "active", None)
            self._comp_active_ptr = active_eff.as_pointer() if active_eff is not None else None
        else:
            ng = getattr(sc, "compositing_node_group", None)
            self._comp_node_group_name = ng.name if ng is not None else None
        return self

    def track_hide_render(self, obj: bpy.types.Object) -> None:
        if obj.name not in self._hide_render_snap:
            self._hide_render_snap[obj.name] = bool(obj.hide_render)

    def track_obj_color(self, obj: bpy.types.Object) -> None:
        if obj.name not in self._obj_color_snap:
            self._obj_color_snap[obj.name] = tuple(obj.color)

    def track_created_object(self, name: str) -> None:
        self._created_objects.add(name)

    def track_created_action(self, name: str) -> None:
        self._created_actions.add(name)

    def track_created_node_group(self, name: str) -> None:
        self._created_node_groups.add(name)

    def commit(self) -> None:
        self._committed = True

    def rollback(self) -> None:
        sc = self.scene
        r = sc.render
        # Restore media_type before file_format (Blender 5.3 video/image enum dependency)
        mt = self._render_snap.get("media_type")
        if mt is not None and hasattr(r.image_settings, "media_type"):
            r.image_settings.media_type = mt
        for k, v in self._render_snap.items():
            if k == "media_type":
                continue
            elif k == "file_format":
                if getattr(r.image_settings, "media_type", "IMAGE") != "VIDEO":
                    r.image_settings.file_format = v
            else:
                setattr(r, k, v)
        if self._eevee_samples_snap is not None and hasattr(sc, "eevee") and hasattr(sc.eevee, "taa_render_samples"):
            sc.eevee.taa_render_samples = self._eevee_samples_snap

        sh = sc.display.shading
        for k, v in self._shading_snap.items():
            if k == "render_aa":
                sc.display.render_aa = v
            else:
                setattr(sh, k, v)

        vs = sc.view_settings
        for k, v in self._view_snap.items():
            setattr(vs, k, v)

        for vl in sc.view_layers:
            if vl.name in self._view_layers_snap:
                vl_use, vl_z, vl_norm = self._view_layers_snap[vl.name]
                vl.use = vl_use
                if hasattr(vl, "use_pass_z"):
                    vl.use_pass_z = vl_z
                if hasattr(vl, "use_pass_normal"):
                    vl.use_pass_normal = vl_norm

        for name, orig_hide in self._hide_render_snap.items():
            obj = bpy.data.objects.get(name)
            if obj is not None:
                obj.hide_render = orig_hide

        for name, orig_col in self._obj_color_snap.items():
            obj = bpy.data.objects.get(name)
            if obj is not None:
                obj.color = orig_col

        if self._has_comp_effects and hasattr(sc, "compositor_effects"):
            orig_by_ptr = {
                ptr: (en_ren, en_prev, ng_name)
                for ptr, en_ren, en_prev, ng_name in self._comp_effects_snap
            }
            for eff in list(sc.compositor_effects):
                if eff.as_pointer() not in orig_by_ptr:
                    sc.compositor_effects.remove(eff)
            active_target = None
            for eff in sc.compositor_effects:
                ptr = eff.as_pointer()
                if ptr in orig_by_ptr:
                    en_ren, en_prev, ng_name = orig_by_ptr[ptr]
                    if hasattr(eff, "enable_for_render"):
                        eff.enable_for_render = en_ren
                    if hasattr(eff, "enable_for_preview"):
                        eff.enable_for_preview = en_prev
                    if hasattr(eff, "node_group"):
                        eff.node_group = (
                            bpy.data.node_groups.get(ng_name)
                            if ng_name is not None
                            else None
                        )
                    if ptr == self._comp_active_ptr:
                        active_target = eff
            if active_target is not None:
                sc.compositor_effects.active = active_target
        elif hasattr(sc, "compositing_node_group"):
            sc.compositing_node_group = (
                bpy.data.node_groups.get(self._comp_node_group_name)
                if self._comp_node_group_name is not None
                else None
            )

        if self._orig_camera_name is not None:
            sc.camera = bpy.data.objects.get(self._orig_camera_name)

        for name in list(self._created_objects):
            obj = bpy.data.objects.get(name)
            if obj is not None:
                data = obj.data
                bpy.data.objects.remove(obj, do_unlink=True)
                if data is not None and data.users == 0 and isinstance(data, bpy.types.Camera):
                    bpy.data.cameras.remove(data)

        for name in list(self._created_actions):
            act = bpy.data.actions.get(name)
            if act is not None:
                bpy.data.actions.remove(act)

        for name in list(self._created_node_groups):
            ng = bpy.data.node_groups.get(name)
            if ng is not None:
                bpy.data.node_groups.remove(ng)

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        if exc_type is not None or not self._committed:
            self.rollback()
        return False
