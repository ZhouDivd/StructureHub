"""Batched 3D selection highlight and single-object focus highlight meshes."""

from __future__ import annotations

from typing import Any

import numpy as np
import pyvista as pv

from structai.viewer.state import (
    compute_model_bounds,
    is_light_background,
    model_characteristic_span,
)

# Selection / focus highlight palette, keyed by viewport background luminance.
_HIGHLIGHT_COLORS: dict[bool, dict[str, str]] = {
    False: {"body": "#5b9dff", "edge": "#8abcff"},
    True: {"body": "#2463d4", "edge": "#1a4faf"},
}


class HighlightsMixin:
    """Build and render 3D focus/selection highlight actors in the PyVista scene."""

    def _highlight_palette(self) -> dict[str, str]:
        """Resolve highlight body / edge colours for the current background."""
        options = getattr(self, "_options", None)
        bg = getattr(options, "background_color", None) if options is not None else None
        try:
            light = is_light_background(bg)
        except Exception:
            light = False
        return _HIGHLIGHT_COLORS[light]

    def _build_highlight_mesh_for(
        self,
        object_type: str,
        object_id: str,
        node_map: dict[str, Any],
        section_map: dict[str, Any],
        span: float,
        is_extruded_view: bool,
    ) -> tuple[tuple[float, float, float] | None, pv.PolyData | None]:
        def _sec_max_dim(sec_id: str) -> float:
            sec = section_map.get(sec_id)
            if sec is None or not sec.dims:
                return 0.35
            vals = [float(v) for v in sec.dims.values() if isinstance(v, (int, float)) and v > 0]
            return max(vals) if vals else 0.35

        if object_type == "member":
            mem = next((m for m in self._model.members if m.id == object_id), None)
            if mem is not None and mem.i_node in node_map and mem.j_node in node_map:
                p1 = np.asarray(node_map[mem.i_node].xyz, dtype=np.float64)
                p2 = np.asarray(node_map[mem.j_node].xyz, dtype=np.float64)
                mid = 0.5 * (p1 + p2)
                center = (float(mid[0]), float(mid[1]), float(mid[2]))
                line_mesh = pv.PolyData(
                    np.vstack([p1, p2]), lines=np.array([2, 0, 1], dtype=np.int64)
                )
                if is_extruded_view:
                    radius = max(0.65 * _sec_max_dim(mem.section_id), 0.14)
                    return center, line_mesh.tube(radius=radius, n_sides=12)
                return center, line_mesh
        elif object_type == "node":
            node = node_map.get(object_id)
            if node is not None:
                base_r = min(max(0.012 * span, 0.22), 0.75)
                if is_extruded_view:
                    inc_dims = [
                        _sec_max_dim(m.section_id)
                        for m in self._model.members
                        if m.i_node == object_id or m.j_node == object_id
                    ]
                    if inc_dims:
                        base_r = max(base_r, 0.72 * max(inc_dims))
                return node.xyz, pv.Sphere(radius=float(base_r), center=node.xyz)
        elif object_type == "area":
            area = next((a for a in self._model.areas if a.id == object_id), None)
            if area is not None:
                pts = [
                    np.asarray(node_map[nid].xyz, dtype=np.float64)
                    for nid in area.node_ids
                    if nid in node_map
                ]
                if len(pts) >= 3:
                    cen = np.mean(pts, axis=0)
                    center = (float(cen[0]), float(cen[1]), float(cen[2]))
                    arr = np.asarray(pts, dtype=np.float64)
                    faces = np.hstack([[len(pts)], np.arange(len(pts), dtype=np.int64)])
                    return center, pv.PolyData(arr, faces)
        elif object_type == "scene_asset":
            b = self._scene_asset_world_bounds(object_id)
            if b is not None:
                pad = 0.06
                center = (0.5 * (b[0] + b[1]), 0.5 * (b[2] + b[3]), 0.5 * (b[4] + b[5]))
                box = pv.Box(
                    bounds=(
                        b[0] - pad,
                        b[1] + pad,
                        b[2] - pad,
                        b[3] + pad,
                        b[4] - pad,
                        b[5] + pad,
                    )
                ).outline()
                return center, box
        return None, None

    def _render_selection_highlights(self) -> None:
        """Render a batched 3D highlight covering every item in ``self._selected_objects``."""
        if self._model is None or not self._selected_objects:
            try:
                self.plotter.remove_actor("focus_highlight")
                self.plotter.render()
            except Exception:
                pass
            return
        node_map = {n.id: n for n in self._model.nodes}
        section_map = {s.id: s for s in self._model.sections}
        span = model_characteristic_span(compute_model_bounds(self._model))
        is_extruded_view = bool(
            self._scene is not None and getattr(self._scene, "member_solids", None) is not None
        )
        meshes: list[pv.PolyData] = []
        for otype, oid in self._selected_objects:
            _cen, mesh = self._build_highlight_mesh_for(
                otype, oid, node_map, section_map, span, is_extruded_view
            )
            if mesh is not None and mesh.n_points > 0:
                meshes.append(mesh)
        if not meshes:
            try:
                self.plotter.remove_actor("focus_highlight")
                self.plotter.render()
            except Exception:
                pass
            return
        combined = meshes[0] if len(meshes) == 1 else pv.merge(meshes)
        has_structural_surface = combined.n_cells > 0 and any(
            (t == "member" and is_extruded_view) or t in ("node", "area")
            for t, _ in self._selected_objects
        )
        only_scene_assets = all(t == "scene_asset" for t, _ in self._selected_objects)
        palette = self._highlight_palette()
        mesh_kwargs: dict[str, Any] = {
            "color": palette["body"],
            "line_width": 4.5 if only_scene_assets else 9.0,
            "pickable": False,
            "name": "focus_highlight",
        }
        if has_structural_surface:
            mesh_kwargs.update({"opacity": 0.65, "show_edges": True, "edge_color": palette["edge"]})
        self.plotter.add_mesh(combined, **mesh_kwargs)
        try:
            self.plotter.render()
        except Exception:
            pass

    def _render_focus_highlight(
        self,
        object_type: str,
        object_id: str,
        *,
        move_camera: bool = True,
    ) -> tuple[float, float, float] | None:
        if self._model is None:
            return None
        node_map = {n.id: n for n in self._model.nodes}
        section_map = {s.id: s for s in self._model.sections}
        span = model_characteristic_span(compute_model_bounds(self._model))
        is_extruded_view = bool(
            self._scene is not None and getattr(self._scene, "member_solids", None) is not None
        )
        center, highlight_mesh = self._build_highlight_mesh_for(
            object_type, object_id, node_map, section_map, span, is_extruded_view
        )
        if highlight_mesh is not None:
            palette = self._highlight_palette()
            mesh_kwargs: dict[str, Any] = {
                "color": palette["body"],
                "line_width": 4.5 if object_type == "scene_asset" else 9.0,
                "pickable": False,
                "name": "focus_highlight",
            }
            if (object_type == "member" and is_extruded_view) or object_type in ("node", "area"):
                mesh_kwargs.update({"opacity": 0.65, "show_edges": True, "edge_color": palette["edge"]})
            self.plotter.add_mesh(highlight_mesh, **mesh_kwargs)
            if move_camera and center is not None:
                try:
                    self.plotter.camera.focal_point = center
                    self.plotter.render()
                except Exception:
                    pass
        return center
