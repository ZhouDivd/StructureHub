"""3D viewport interaction, picking, Window/Crossing box selection, multi-selection, and view cuts."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pyvista as pv
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QFrame, QMenu, QWidget

from structai.usm.naming import area_section_label
from structai.viewer.state import (
    CameraPreset,
    PickEvent,
    SceneBuildResult,
    compute_model_bounds,
    model_characteristic_span,
)


def _infer_actor_kind(actor_name: str) -> str:
    lowered = actor_name.lower()
    if "node" in lowered:
        return "node"
    if "member" in lowered or "solid" in lowered or "line" in lowered or "diagram" in lowered:
        return "member"
    if "area" in lowered:
        return "area"
    return actor_name


def _point_in_polygon_2d(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    """Ray-casting 2D point-in-polygon test."""
    n = len(poly)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > py) != (yj > py):
            denom = yj - yi
            if abs(denom) > 1e-12:
                x_hit = xi + (py - yi) * (xj - xi) / denom
                if px < x_hit:
                    inside = not inside
        j = i
    return inside


def _role_str(val: Any) -> str:
    raw = getattr(val, "value", val)
    return str(raw or "").strip().lower()


def _import_optional(module_name: str) -> Any | None:
    try:
        return __import__(module_name, fromlist=["*"])
    except ImportError:
        return None


class ViewportInteractionMixin:
    """CAD/ETABS mouse handling, picking, box select, multi-select highlights, and view presets."""

    _VALID_PICK_MASKS = frozenset(
        {"all", "node", "member", "area", "column", "beam", "brace", "truss", "slab", "wall"}
    )
    _point_in_polygon_2d = staticmethod(_point_in_polygon_2d)

    def set_pick_mask(self, mask: str) -> None:
        """Set active viewport pick/box-select mask filter."""
        normalized = str(mask or "").strip().lower()
        resolved = normalized if normalized in self._VALID_PICK_MASKS else "all"
        self._pick_mask = resolved
        if hasattr(self, "log_message"):
            self.log_message(f"Pick mask set to '{resolved}'.")

    def get_pick_mask(self) -> str:
        """Return active viewport pick/box-select mask filter."""
        return str(getattr(self, "_pick_mask", "all")).lower()

    # ------------------------------------------------------------------
    # Camera / Split Viewport / Plan & Elevation Cuts
    # ------------------------------------------------------------------

    def set_viewport_layout(self, kind: str) -> None:
        """Switch viewport between ``1x1``, ``1x2``, and ``2x2`` split layouts."""
        resolved = kind if kind in ("1x1", "1x2", "2x2") else "1x1"
        if hasattr(self, "split_combo"):
            was_updating = self._updating_controls
            self._updating_controls = True
            try:
                idx = self.split_combo.findData(resolved)
                if idx >= 0:
                    self.split_combo.setCurrentIndex(idx)
            finally:
                self._updating_controls = was_updating

        if resolved == "1x1":
            self.multi_viewport.set_layout_kind("1x1", self._model, self._options, self._filter)
            self.viewport_stack.setCurrentIndex(0)
            if self._model is not None:
                self.refresh_scene(reset_camera=False)
        else:
            self.stop_animation(refresh=False)
            self.multi_viewport.set_layout_kind(resolved, self._model, self._options, self._filter)
            self.viewport_stack.setCurrentIndex(1)
        self.log_message(f"Switched viewport layout to {resolved}.")

    def set_plan_view(self, story_name: str, z_elev: float, tol: float = 0.5) -> None:
        """One-click story Plan (XY) view with Z-slab clip and parallel projection."""
        if self._model is None:
            return
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_global_tab()
        if hasattr(self, "viewport_stack") and self.viewport_stack.currentIndex() != 0:
            self.set_viewport_layout("1x1")
        xmin, xmax, ymin, ymax, _zmin, _zmax = compute_model_bounds(self._model)
        pad = 1.0
        self._filter.clip_box = (
            xmin - pad,
            xmax + pad,
            ymin - pad,
            ymax + pad,
            float(z_elev) - float(tol),
            float(z_elev) + float(tol),
        )
        self._options.camera_preset = CameraPreset.TOP
        self.refresh_scene(reset_camera=True)
        try:
            self.plotter.enable_parallel_projection()
            self.plotter.render()
        except Exception:
            pass
        self._active_story_name = story_name
        if hasattr(self, "viewport_hud"):
            self.viewport_hud.set_active_story(story_name)
        if hasattr(self, "pipeline_panel"):
            self.pipeline_panel.set_slice_status(f"{story_name} 平面")
        self.log_message(f"Plan view: {story_name} (Z={z_elev:.2f} ± {tol:.2f} m).")

    def set_elevation_view(self, axis_dir: str, coord: float, tol: float = 0.5) -> None:
        """One-click grid-axis Elevation (XZ or YZ) view with parallel projection."""
        if self._model is None:
            return
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_global_tab()
        if hasattr(self, "viewport_stack") and self.viewport_stack.currentIndex() != 0:
            self.set_viewport_layout("1x1")
        xmin, xmax, ymin, ymax, zmin, zmax = compute_model_bounds(self._model)
        pad = 1.0
        axis = axis_dir.strip().upper()
        if axis == "X":
            self._filter.clip_box = (
                float(coord) - float(tol),
                float(coord) + float(tol),
                ymin - pad,
                ymax + pad,
                zmin - pad,
                zmax + pad,
            )
            self._options.camera_preset = CameraPreset.RIGHT
        else:
            self._filter.clip_box = (
                xmin - pad,
                xmax + pad,
                float(coord) - float(tol),
                float(coord) + float(tol),
                zmin - pad,
                zmax + pad,
            )
            self._options.camera_preset = CameraPreset.FRONT
        self.refresh_scene(reset_camera=True)
        try:
            self.plotter.enable_parallel_projection()
            self.plotter.render()
        except Exception:
            pass
        self._active_story_name = None
        if hasattr(self, "viewport_hud"):
            self.viewport_hud.set_active_story(None)
        if hasattr(self, "pipeline_panel"):
            self.pipeline_panel.set_slice_status(f"{axis}={coord:.1f}m 立面")
        self.log_message(f"Elevation view: {axis}={coord:.2f} ± {tol:.2f} m.")

    def reset_3d_view(self) -> None:
        """Exit plan/elevation clip view back to full 3D perspective ISO view."""
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_global_tab()
        self._filter.clip_box = None
        self._options.camera_preset = CameraPreset.ISO
        try:
            self.plotter.disable_parallel_projection()
        except Exception:
            pass
        self.refresh_scene(reset_camera=True)
        self._active_story_name = None
        if hasattr(self, "viewport_hud"):
            self.viewport_hud.set_active_story(None)
        if hasattr(self, "pipeline_panel"):
            self.pipeline_panel.set_slice_status("全模型 3D")
        self.log_message("Restored full 3D ISO view.")

    def set_clip_box(
        self,
        clip_box: tuple[float, float, float, float, float, float] | None,
    ) -> SceneBuildResult | None:
        """Set or clear the 3D clipping bounding box (in meters) and rebuild scene."""
        self._filter = self._filter.model_copy(update={"clip_box": clip_box})
        return self.refresh_scene(reset_camera=False)

    # ------------------------------------------------------------------
    # Mouse Remapping: Left Click/Drag = Pick/Box-Select, Right Drag = Rotate
    # ------------------------------------------------------------------

    def _install_vtk_pick_observer(self) -> None:
        interactor_w = getattr(self.plotter, "interactor", None)
        if interactor_w is not None:
            interactor_w.installEventFilter(self)
            overlay = QFrame(interactor_w)
            overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            overlay.hide()
            self._box_overlay = overlay

    def _forward_vtk_rotate_event(self, widget: Any, event: Any, phase: str) -> None:
        iren = getattr(self.plotter, "iren", None)
        raw = getattr(iren, "interactor", None) if iren is not None else None
        if raw is None:
            return
        dpr = float(widget.devicePixelRatioF()) if hasattr(widget, "devicePixelRatioF") else 1.0
        pos = event.position()
        mods = event.modifiers()
        ctrl = 1 if (mods & Qt.KeyboardModifier.ControlModifier) else 0
        shift = 1 if (mods & Qt.KeyboardModifier.ShiftModifier) else 0
        raw.SetEventInformationFlipY(int(round(pos.x() * dpr)), int(round(pos.y() * dpr)), ctrl, shift)
        if phase == "press":
            raw.LeftButtonPressEvent()
        elif phase == "move":
            raw.MouseMoveEvent()
        elif phase == "release":
            raw.LeftButtonReleaseEvent()

    def _handle_viewport_mouse_event(self, widget: Any, event: Any) -> bool:
        """CAD/ETABS mouse mapping: Left click/drag = pick & box select, Right drag = rotate."""
        etype = event.type()
        pos = event.position()

        # Right button -> Rotate 3D viewport (or context menu on click without drag)
        if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.RightButton:
            self._right_rotating = True
            self._right_press_pos = pos
            self._right_moved = False
            self._forward_vtk_rotate_event(widget, event, "press")
            return True
        if etype == QEvent.Type.MouseMove and getattr(self, "_right_rotating", False):
            press = getattr(self, "_right_press_pos", None)
            if press is not None and math.hypot(pos.x() - press.x(), pos.y() - press.y()) > 4.0:
                self._right_moved = True
            self._forward_vtk_rotate_event(widget, event, "move")
            return True
        if etype == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.RightButton:
            if getattr(self, "_right_rotating", False):
                self._right_rotating = False
                self._forward_vtk_rotate_event(widget, event, "release")
                if (
                    not getattr(self, "_right_moved", False)
                    and not getattr(self, "_headless", False)
                ):
                    self._show_viewport_context_menu(
                        event.globalPosition().toPoint(),
                        widget,
                        pos,
                    )
                return True
            return False

        # Left button -> Click pick or Window/Crossing box select
        if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._box_start_qt = (float(pos.x()), float(pos.y()))
            self._box_dragging = False
            return True

        if (
            etype == QEvent.Type.MouseMove
            and self._box_start_qt is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            sx, sy = self._box_start_qt
            ex, ey = float(pos.x()), float(pos.y())
            if abs(ex - sx) > 5.0 or abs(ey - sy) > 5.0:
                self._box_dragging = True
                if self._box_overlay is not None:
                    crossing = ex < sx
                    if crossing:
                        self._box_overlay.setStyleSheet(
                            "border: 1.5px dashed #22c55e; background-color: rgba(34, 197, 94, 0.16);"
                        )
                    else:
                        self._box_overlay.setStyleSheet(
                            "border: 1.5px solid #38bdf8; background-color: rgba(56, 189, 248, 0.16);"
                        )
                    self._box_overlay.setGeometry(
                        int(min(sx, ex)),
                        int(min(sy, ey)),
                        max(1, int(abs(ex - sx))),
                        max(1, int(abs(ey - sy))),
                    )
                    self._box_overlay.show()
                    self._box_overlay.raise_()
            return True

        if etype == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            if self._box_start_qt is None:
                return False
            sx, sy = self._box_start_qt
            ex, ey = float(pos.x()), float(pos.y())
            was_drag = self._box_dragging
            self._box_start_qt = None
            self._box_dragging = False
            if self._box_overlay is not None:
                self._box_overlay.hide()

            dpr = float(widget.devicePixelRatioF()) if hasattr(widget, "devicePixelRatioF") else 1.0
            h_qt = float(widget.height())
            ctrl_held = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
            btn_multi = bool(
                hasattr(self, "workbench_panel")
                and hasattr(self.workbench_panel, "multi_select_btn")
                and self.workbench_panel.multi_select_btn.isChecked()
            )
            multi = ctrl_held or btn_multi
            if was_drag:
                self._box_select_display_rect(
                    sx * dpr,
                    (h_qt - sy) * dpr,
                    ex * dpr,
                    (h_qt - ey) * dpr,
                    crossing=(ex < sx),
                    multi=multi,
                )
            else:
                self._pick_at_display_pos(ex * dpr, (h_qt - ey) * dpr, multi=multi)
            return True

        return False

    def _get_vtk_event_pos(self, obj: Any) -> tuple[int, int] | None:
        iren = getattr(self.plotter, "iren", None)
        if iren is not None:
            try:
                pos = iren.get_event_position()
                return int(pos[0]), int(pos[1])
            except Exception:
                pass
        for candidate in (obj, getattr(obj, "GetInteractor", lambda: None)()):
            if candidate is not None and hasattr(candidate, "GetEventPosition"):
                try:
                    pos = candidate.GetEventPosition()
                    return int(pos[0]), int(pos[1])
                except Exception:
                    pass
        return None

    def _on_vtk_left_press(self, obj: Any, _event: str) -> None:
        self._press_pos = self._get_vtk_event_pos(obj)

    def _on_vtk_left_release(self, obj: Any, _event: str) -> None:
        if self._press_pos is None or self._model is None or self._scene is None:
            return
        pos = self._get_vtk_event_pos(obj)
        if pos is None:
            return
        x, y = pos
        if abs(x - self._press_pos[0]) > 6 or abs(y - self._press_pos[1]) > 6:
            return
        ctrl_held = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
        btn_multi = bool(
            hasattr(self, "workbench_panel")
            and hasattr(self.workbench_panel, "multi_select_btn")
            and self.workbench_panel.multi_select_btn.isChecked()
        )
        self._pick_at_display_pos(x, y, multi=(ctrl_held or btn_multi))

    # ------------------------------------------------------------------
    # Picking & Window / Crossing Box Selection
    # ------------------------------------------------------------------

    @staticmethod
    def _seg_intersects_rect(
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        xmin: float,
        ymin: float,
        xmax: float,
        ymax: float,
    ) -> bool:
        """Liang-Barsky 2D segment-vs-rectangle intersection test (exact for Crossing select)."""
        dx = x1 - x0
        dy = y1 - y0
        t0, t1 = 0.0, 1.0
        for p, q in (
            (-dx, x0 - xmin),
            (dx, xmax - x0),
            (-dy, y0 - ymin),
            (dy, ymax - y0),
        ):
            if abs(p) < 1e-12:
                if q < 0.0:
                    return False
            else:
                t = q / p
                if p < 0.0:
                    if t > t1:
                        return False
                    if t > t0:
                        t0 = t
                else:
                    if t < t0:
                        return False
                    if t < t1:
                        t1 = t
        return t0 <= t1

    def _box_select_display_rect(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        *,
        crossing: bool = False,
        multi: bool = False,
    ) -> list[tuple[str, str]]:
        """Window (left->right) or Crossing (right->left) box selection in VTK display coords."""
        if self._model is None or self._scene is None:
            return []
        xmin, xmax = min(float(x0), float(x1)), max(float(x0), float(x1))
        ymin, ymax = min(float(y0), float(y1)), max(float(y0), float(y1))
        renderer = self.plotter.renderer

        node_screen: dict[str, tuple[float, float, float]] = {}
        for n in self._model.nodes:
            renderer.SetWorldPoint(float(n.xyz[0]), float(n.xyz[1]), float(n.xyz[2]), 1.0)
            renderer.WorldToDisplay()
            dp = renderer.GetDisplayPoint()
            node_screen[n.id] = (float(dp[0]), float(dp[1]), float(dp[2]))

        def _in_rect(pt: tuple[float, float, float]) -> bool:
            return xmin <= pt[0] <= xmax and ymin <= pt[1] <= ymax and 0.0 <= pt[2] <= 1.0

        mask = str(getattr(self, "_pick_mask", "all")).lower()
        hits: list[tuple[str, str]] = []
        if mask in {"all", "node"} and getattr(self._options, "show_nodes", False):
            for nid, pt in node_screen.items():
                if _in_rect(pt):
                    hits.append(("node", nid))

        if mask in {"all", "member", "column", "beam", "brace", "truss"}:
            rendered_mids = set(getattr(self._scene, "member_ids_rendered", ()))
            for m in self._model.members:
                if m.id not in rendered_mids:
                    continue
                if mask in {"column", "beam", "brace", "truss"}:
                    if _role_str(getattr(m, "role", "")) != mask:
                        continue
                p1 = node_screen.get(m.i_node)
                p2 = node_screen.get(m.j_node)
                if p1 is None or p2 is None:
                    continue
                in1, in2 = _in_rect(p1), _in_rect(p2)
                if crossing:
                    if in1 or in2 or self._seg_intersects_rect(
                        p1[0], p1[1], p2[0], p2[1], xmin, ymin, xmax, ymax
                    ):
                        hits.append(("member", m.id))
                else:
                    if in1 and in2:
                        hits.append(("member", m.id))

        if mask in {"all", "area", "slab", "wall"}:
            rendered_aids = set(getattr(self._scene, "area_ids_rendered", ()))
            cx, cy = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax)
            for a in self._model.areas:
                if a.id not in rendered_aids:
                    continue
                atype = _role_str(getattr(a, "type", "slab")) or "slab"
                if mask in {"slab", "wall"} and atype != mask:
                    continue
                poly = [node_screen[nid] for nid in a.node_ids if nid in node_screen]
                if len(poly) < 3:
                    continue
                if crossing:
                    poly_2d = [(p[0], p[1]) for p in poly]
                    n_pts = len(poly)
                    edge_hit = any(
                        self._seg_intersects_rect(
                            poly[k][0],
                            poly[k][1],
                            poly[(k + 1) % n_pts][0],
                            poly[(k + 1) % n_pts][1],
                            xmin,
                            ymin,
                            xmax,
                            ymax,
                        )
                        for k in range(n_pts)
                    )
                    if any(_in_rect(p) for p in poly) or edge_hit or _point_in_polygon_2d(
                        cx, cy, poly_2d
                    ):
                        hits.append(("area", a.id))
                else:
                    if all(_in_rect(p) for p in poly):
                        hits.append(("area", a.id))

        if hits:
            result = self.set_selection(hits, append=multi)
            mode_zh = "窗交(绿框)" if crossing else "窗选(蓝框)"
            self.log_message(f"{mode_zh}选中 {len(hits)} 个对象，当前共选 {len(result)} 个。")
            return result
        if not multi:
            self.clear_selection()
        return []

    def _pick_at_display_pos(self, x: float, y: float, *, multi: bool = False) -> PickEvent | None:
        """Priority-pick node (screen-accurate) -> member -> area at VTK display coords ``(x, y)``."""
        if self._model is None or self._scene is None:
            return None
        picking_mod = _import_optional("structai.viewer.picking")
        if picking_mod is None or not hasattr(picking_mod, "resolve_pick_from_cell"):
            return None

        from vtkmodules.vtkRenderingCore import vtkCellPicker

        renderer = self.plotter.renderer
        actors = getattr(renderer, "actors", {}) or {}

        def _try_pick_cell(
            actor_names: tuple[str, ...],
            *,
            tolerance: float = 0.012,
        ) -> tuple[str, int, tuple[float, float, float], float] | None:
            candidates = [(name, actors[name]) for name in actor_names if name in actors]
            if not candidates:
                return None
            picker = vtkCellPicker()
            picker.SetTolerance(tolerance)
            picker.PickFromListOn()
            for _name, act in candidates:
                picker.AddPickList(act)
            if not picker.Pick(float(x), float(y), 0.0, renderer):
                return None
            hit_actor = picker.GetActor()
            if hit_actor is None:
                return None
            matched_name = ""
            for name, act in candidates:
                if act is hit_actor or act == hit_actor:
                    matched_name = name
                    break
            if not matched_name:
                matched_name = candidates[0][0]
            kind = _infer_actor_kind(matched_name)
            idx = picker.GetCellId()
            if idx is None or int(idx) < 0:
                return None
            if matched_name in ("member_concrete", "member_steel", "member_other"):
                mat_key = matched_name.split("_", 1)[1]
                batches = getattr(self._scene, "member_solids_by_material", None) or {}
                batch_ds = batches.get(mat_key)
                if batch_ds is not None and "member_index" in getattr(batch_ds, "cell_data", {}):
                    arr = batch_ds.cell_data["member_index"]
                    if 0 <= int(idx) < len(arr):
                        mem_idx = int(arr[int(idx)])
                        ms = getattr(self._scene, "member_solids", None)
                        if ms is not None and "member_index" in getattr(ms, "cell_data", {}):
                            ms_arr = np.asarray(ms.cell_data["member_index"])
                            pos = int(np.argmax(ms_arr == mem_idx))
                            if len(ms_arr) > 0 and int(ms_arr[pos]) == mem_idx:
                                idx = pos
            world_pt = tuple(float(v) for v in picker.GetPickPosition())
            renderer.SetWorldPoint(world_pt[0], world_pt[1], world_pt[2], 1.0)
            renderer.WorldToDisplay()
            hit_z = float(renderer.GetDisplayPoint()[2])
            return kind, int(idx), world_pt, hit_z

        mask = str(getattr(self, "_pick_mask", "all")).lower()
        allow_node = mask in {"all", "node"}
        allow_member = mask in {"all", "member", "column", "beam", "brace", "truss"}
        allow_area = mask in {"all", "area", "slab", "wall"}

        cell_hit: tuple[str, int, tuple[float, float, float], float] | None = None
        if allow_member:
            cand = _try_pick_cell(
                ("member_primary", "member_concrete", "member_steel", "member_other", "diagram_mesh"),
                tolerance=0.012,
            )
            if cand is not None:
                if mask in {"column", "beam", "brace", "truss"}:
                    evt_chk = picking_mod.resolve_pick_from_cell(
                        self._model,
                        self._scene,
                        cand[0],
                        cand[1],
                        world_point=cand[2],
                        case_name=self._options.case_name,
                    )
                    mem = next(
                        (m for m in self._model.members if m.id == evt_chk.object_id),
                        None,
                    )
                    if mem is not None and _role_str(getattr(mem, "role", "")) == mask:
                        cell_hit = cand
                else:
                    cell_hit = cand
        if cell_hit is None and allow_area:
            cand = _try_pick_cell(("area_surface",), tolerance=0.008)
            if cand is not None:
                if mask in {"slab", "wall"}:
                    evt_chk = picking_mod.resolve_pick_from_cell(
                        self._model,
                        self._scene,
                        cand[0],
                        cand[1],
                        world_point=cand[2],
                        case_name=self._options.case_name,
                    )
                    area = next(
                        (a for a in self._model.areas if a.id == evt_chk.object_id),
                        None,
                    )
                    atype = (_role_str(getattr(area, "type", "slab")) or "slab") if area else ""
                    if area is not None and atype == mask:
                        cell_hit = cand
                else:
                    cell_hit = cand

        # Screen-pixel node pick: works with show_nodes=True (11.5px) or False (8.5px)
        show_nodes = bool(getattr(self._options, "show_nodes", False))
        interactor_w = getattr(self.plotter, "interactor", None)
        has_dpr = interactor_w is not None and hasattr(interactor_w, "devicePixelRatioF")
        dpr = float(interactor_w.devicePixelRatioF()) if has_dpr else 1.0
        node_px_tol = (11.5 if show_nodes else 8.5) * max(1.0, dpr)

        best_node_idx: int | None = None
        best_node_dist = node_px_tol
        best_node_xyz: tuple[float, float, float] | None = None
        best_node_z = 1.0

        if allow_node:
            node_ids_rendered = self._scene.node_ids_rendered
            node_map = {n.id: n for n in self._model.nodes}
            for idx, nid in enumerate(node_ids_rendered):
                node = node_map.get(nid)
                if node is None:
                    continue
                nx, ny, nz = float(node.xyz[0]), float(node.xyz[1]), float(node.xyz[2])
                renderer.SetWorldPoint(nx, ny, nz, 1.0)
                renderer.WorldToDisplay()
                dp = renderer.GetDisplayPoint()
                sx, sy, sz = float(dp[0]), float(dp[1]), float(dp[2])
                if not (0.0 <= sz <= 1.0):
                    continue
                dist = float(np.hypot(sx - float(x), sy - float(y)))
                if dist <= best_node_dist:
                    if (
                        best_node_idx is None
                        or dist < best_node_dist - 1.5
                        or sz < best_node_z
                    ):
                        best_node_idx = idx
                        best_node_dist = dist
                        best_node_xyz = (nx, ny, nz)
                        best_node_z = sz

        use_node = False
        if best_node_idx is not None and best_node_xyz is not None:
            if cell_hit is None:
                use_node = True
            else:
                cell_kind, _cell_idx, cell_world, cell_z = cell_hit
                not_occluded = best_node_z <= (cell_z + 0.02)
                if show_nodes:
                    use_node = not_occluded
                elif cell_kind == "member":
                    d3 = float(
                        np.linalg.norm(
                            np.asarray(cell_world, dtype=float)
                            - np.asarray(best_node_xyz, dtype=float)
                        )
                    )
                    use_node = not_occluded and d3 <= 0.40
                else:
                    use_node = not_occluded and best_node_dist <= 6.5 * max(1.0, dpr)

        if use_node and best_node_idx is not None and best_node_xyz is not None:
            hit: tuple[str, int, tuple[float, float, float]] | None = (
                "node",
                best_node_idx,
                best_node_xyz,
            )
        elif cell_hit is not None:
            hit = (cell_hit[0], cell_hit[1], cell_hit[2])
        else:
            hit = None

        if hit is None:
            if not multi:
                self.clear_selection()
            return None

        actor_kind, cell_or_point, world_pt = hit
        evt = picking_mod.resolve_pick_from_cell(
            self._model,
            self._scene,
            actor_kind,
            cell_or_point,
            world_point=world_pt,
            case_name=self._options.case_name,
        )
        self.handle_pick_event(evt, multi=multi)
        if len(self._selected_objects) > 1:
            self.set_selection(self._selected_objects, append=False)
        elif self._selected_objects:
            self._render_selection_highlights()
        else:
            try:
                self.plotter.remove_actor("focus_highlight")
                self.plotter.render()
            except Exception:
                pass
        return evt

    # ------------------------------------------------------------------
    # Multi-Selection State & Batched 3D Highlights
    # ------------------------------------------------------------------

    def _update_selection_badge(self) -> None:
        if hasattr(self, "workbench_panel") and hasattr(self.workbench_panel, "selection_count_label"):
            n = len(self._selected_objects)
            self.workbench_panel.selection_count_label.setText(f"已选: {n}")

    def clear_selection(self) -> None:
        """Clear all selected structural objects and remove 3D highlight."""
        self._selected_objects = []
        self._selected_object = None
        self._last_pick = PickEvent()
        for lbl in self.pick_labels.values():
            lbl.setText("-")
        self._update_selection_badge()
        if hasattr(self, "floating_inspector"):
            self.floating_inspector.set_context_kind("none")
            self.floating_inspector.hide_card()
        if hasattr(self, "_reposition_overlays"):
            self._reposition_overlays()
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.select_members([])
        try:
            self.plotter.remove_actor("focus_highlight")
            self.plotter.render()
        except Exception:
            pass
        self.statusBar().showMessage("已清空选择 / Selection cleared")
        if hasattr(self, "_sync_selection_filter_bar"):
            self._sync_selection_filter_bar()

    def get_selection_breakdown(self) -> dict[str, Any]:
        """Return role counts and section breakdown for currently selected objects."""
        sel = list(getattr(self, "_selected_objects", []) or [])
        counts: dict[str, int] = {
            "column": 0,
            "beam": 0,
            "brace": 0,
            "slab": 0,
            "wall": 0,
            "node": 0,
            "other": 0,
        }
        sections: dict[str, int] = {}
        model = getattr(self, "_model", None)
        member_map = {m.id: m for m in model.members} if model is not None else {}
        area_map = {a.id: a for a in model.areas} if model is not None else {}

        for otype, oid in sel:
            if otype == "node":
                counts["node"] += 1
            elif otype == "member":
                mem = member_map.get(oid)
                if mem is not None:
                    role = _role_str(getattr(mem, "role", ""))
                    bucket = role if role in {"column", "beam", "brace"} else "other"
                    counts[bucket] += 1
                    sec = str(getattr(mem, "section_id", "") or "").strip()
                    if sec:
                        sections[sec] = sections.get(sec, 0) + 1
                else:
                    counts["other"] += 1
            elif otype == "area":
                area = area_map.get(oid)
                if area is not None:
                    atype = _role_str(getattr(area, "type", "slab")) or "slab"
                    bucket = atype if atype in {"slab", "wall"} else "other"
                    counts[bucket] += 1
                    sec = area_section_label(area)
                    if sec:
                        sections[sec] = sections.get(sec, 0) + 1
                else:
                    counts["other"] += 1
            else:
                counts["other"] += 1

        return {"total": len(sel), "counts": counts, "sections": sections}

    def filter_selection(
        self,
        *,
        roles: set[str] | None = None,
        section_id: str | None = None,
    ) -> list[tuple[str, str]]:
        """Narrow current selection by role bucket(s) and/or section label."""
        sel = list(getattr(self, "_selected_objects", []) or [])
        norm_roles = {str(r).strip().lower() for r in roles if str(r).strip()} if roles is not None else None
        target_sec = section_id.strip() if section_id is not None else None

        model = getattr(self, "_model", None)
        member_map = {m.id: m for m in model.members} if model is not None else {}
        area_map = {a.id: a for a in model.areas} if model is not None else {}

        filtered: list[tuple[str, str]] = []
        for otype, oid in sel:
            raw_role = ""
            item_role = "other"
            item_sec = ""
            if otype == "node":
                item_role = "node"
            elif otype == "member":
                mem = member_map.get(oid)
                if mem is not None:
                    raw_role = _role_str(getattr(mem, "role", ""))
                    item_role = raw_role if raw_role in {"column", "beam", "brace"} else "other"
                    item_sec = str(getattr(mem, "section_id", "") or "").strip()
            elif otype == "area":
                area = area_map.get(oid)
                if area is not None:
                    atype = _role_str(getattr(area, "type", "slab")) or "slab"
                    raw_role = atype
                    item_role = atype if atype in {"slab", "wall"} else "other"
                    item_sec = area_section_label(area)

            if norm_roles is not None and item_role not in norm_roles and raw_role not in norm_roles:
                continue
            if target_sec and item_sec != target_sec:
                continue
            filtered.append((otype, oid))

        return self.set_selection(filtered, append=False)

    def select_same_section(self) -> list[tuple[str, str]]:
        """Select all members and areas sharing section ID(s) with the current selection."""
        model = getattr(self, "_model", None)
        sel = list(getattr(self, "_selected_objects", []) or [])
        if model is None or not sel:
            if hasattr(self, "log_message"):
                self.log_message("请先选中构件后再按同截面全选。")
            return []

        member_map = {m.id: m for m in model.members}
        area_map = {a.id: a for a in model.areas}
        target_secs: set[str] = set()
        for otype, oid in sel:
            if otype == "member":
                mem = member_map.get(oid)
                if mem is not None:
                    sec = str(getattr(mem, "section_id", "") or "").strip()
                    if sec:
                        target_secs.add(sec)
            elif otype == "area":
                area = area_map.get(oid)
                if area is not None:
                    sec = area_section_label(area)
                    if sec:
                        target_secs.add(sec)

        if not target_secs:
            if hasattr(self, "log_message"):
                self.log_message("请先选中构件后再按同截面全选。")
            return []

        matches: list[tuple[str, str]] = []
        for m in model.members:
            if str(getattr(m, "section_id", "") or "").strip() in target_secs:
                matches.append(("member", m.id))
        for a in model.areas:
            if area_section_label(a) in target_secs:
                matches.append(("area", a.id))

        result = self.set_selection(matches, append=False) if matches else []
        if hasattr(self, "log_message"):
            secs_txt = ", ".join(sorted(target_secs))
            self.log_message(f"按同截面全选：共选中 {len(result)} 个构件 ({secs_txt})。")
        return result

    def _open_edit_section_drawer(self) -> None:
        if hasattr(self, "activity_rail") and hasattr(self.activity_rail, "set_active_page"):
            self.activity_rail.set_active_page("edit", True)
        if hasattr(self, "_on_rail_page_toggled"):
            self._on_rail_page_toggled("edit", True)

    def _show_viewport_context_menu(
        self,
        global_pos: Any,
        widget: Any = None,
        local_pos: Any = None,
    ) -> QMenu | None:
        """Build and optionally execute the 3D viewport right-click context menu."""
        target_w = (
            widget
            if widget is not None
            else getattr(getattr(self, "plotter", None), "interactor", None)
        )
        if (
            not getattr(self, "_selected_objects", [])
            and local_pos is not None
            and target_w is not None
            and not getattr(self, "_headless", False)
        ):
            try:
                dpr = float(target_w.devicePixelRatioF()) if hasattr(target_w, "devicePixelRatioF") else 1.0
                h_qt = float(target_w.height()) if hasattr(target_w, "height") else 0.0
                lx = float(local_pos.x()) if hasattr(local_pos, "x") else float(local_pos[0])
                ly = float(local_pos.y()) if hasattr(local_pos, "y") else float(local_pos[1])
                self._pick_at_display_pos(lx * dpr, (h_qt - ly) * dpr, multi=False)
            except Exception:
                pass

        parent_w = self if isinstance(self, QWidget) else None
        menu = QMenu(parent_w)
        sel = list(getattr(self, "_selected_objects", []) or [])

        if sel:
            mids = [oid for otype, oid in sel if otype == "member"]
            aids = [oid for otype, oid in sel if otype == "area"]
            has_area = bool(aids)
            has_member = bool(mids)
            has_node_or_member = any(otype in ("node", "member") for otype, _ in sel)

            if hasattr(self, "isolate_selected"):
                act_iso = menu.addAction("隔离选中 (Isolate)")
                act_iso.triggered.connect(lambda _checked=False: self.isolate_selected())
            if hasattr(self, "hide_selected"):
                act_hide = menu.addAction("隐藏选中 (Hide)")
                act_hide.triggered.connect(lambda _checked=False: self.hide_selected())
            act_same = menu.addAction("选中同截面构件")
            act_same.triggered.connect(lambda _checked=False: self.select_same_section())
            act_edit = menu.addAction("替换截面 / 指派...")
            act_edit.triggered.connect(lambda _checked=False: self._open_edit_section_drawer())

            if hasattr(self, "_on_tree_assign_load_requested"):
                act_load = menu.addAction("施加荷载 (面/线/节点)...")
                load_kind = "area" if has_area else "member"
                act_load.triggered.connect(
                    lambda _checked=False, k=load_kind, m=mids, a=aids: (
                        self._on_tree_assign_load_requested(k, m, a)
                    )
                )

            menu.addSeparator()

            if has_member and hasattr(self, "show_member_force_dialog"):
                act_force = menu.addAction("查看内力图 (M/V/P)...")
                act_force.triggered.connect(lambda _checked=False: self.show_member_force_dialog())

            model = getattr(self, "_model", None)
            mid_set = set(mids)
            has_column = bool(
                model is not None
                and mid_set
                and any(
                    m.id in mid_set and _role_str(getattr(m, "role", "")) == "column"
                    for m in model.members
                )
            )
            if has_column and hasattr(self, "show_column_pmm_dialog"):
                act_pmm = menu.addAction("查看柱 PMM 曲线...")
                act_pmm.triggered.connect(lambda _checked=False: self.show_column_pmm_dialog())

            if has_node_or_member:
                if hasattr(self, "_on_handoff_clicked"):
                    act_handoff = menu.addAction("节点下传 (导出 Abaqus Handoff)")
                    act_handoff.triggered.connect(
                        lambda _checked=False: self._on_handoff_clicked()
                    )
                if hasattr(self, "_on_run_abaqus_clicked"):
                    act_abaqus = menu.addAction("送 Abaqus 2025 算细部节点...")
                    act_abaqus.triggered.connect(
                        lambda _checked=False: self._on_run_abaqus_clicked()
                    )

            menu.addSeparator()

        if hasattr(self, "show_all_objects"):
            act_all = menu.addAction("显示全部构件")
            act_all.triggered.connect(lambda _checked=False: self.show_all_objects())

        opts = getattr(self, "_options", None)
        act_loads = menu.addAction("显示荷载箭头与数值")
        act_loads.setCheckable(True)
        act_loads.setChecked(bool(getattr(opts, "show_loads", False)))

        def _toggle_show_loads(_checked: bool = False) -> None:
            toggles = getattr(self, "toggle_actions", {}) or {}
            if "show_loads" in toggles:
                toggles["show_loads"].trigger()
            elif opts is not None:
                opts.show_loads = not bool(getattr(opts, "show_loads", False))
                if hasattr(self, "refresh_scene"):
                    self.refresh_scene()

        act_loads.triggered.connect(_toggle_show_loads)

        if hasattr(self, "reset_3d_view"):
            act_reset = menu.addAction("恢复 3D 全楼视图")
            act_reset.triggered.connect(lambda _checked=False: self.reset_3d_view())

        if not getattr(self, "_headless", False) and global_pos is not None:
            menu.exec(global_pos)
        return menu

    def set_selection(
        self,
        items: list[tuple[str, str]],
        *,
        append: bool = False,
        toggle: bool = False,
    ) -> list[tuple[str, str]]:
        """Update the active multi-selection set, 3D highlight, inspector, and table."""
        current: list[tuple[str, str]] = list(self._selected_objects) if (append or toggle) else []
        for pair in items:
            otype, oid = str(pair[0]), str(pair[1])
            if not otype or not oid or otype == "none":
                continue
            key = (otype, oid)
            if toggle and key in current:
                current.remove(key)
            elif key not in current:
                current.append(key)

        self._selected_objects = current
        self._selected_object = current[-1] if current else None
        self._update_selection_badge()

        if not current:
            self.clear_selection()
            return []

        mids = [oid for otype, oid in current if otype == "member"]
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.select_members(mids)

        if len(current) > 1:
            n_m = sum(1 for t, _ in current if t == "member")
            n_n = sum(1 for t, _ in current if t == "node")
            n_a = sum(1 for t, _ in current if t == "area")
            parts = []
            if n_m:
                parts.append(f"{n_m} 杆件")
            if n_n:
                parts.append(f"{n_n} 节点")
            if n_a:
                parts.append(f"{n_a} 面")
            summary = f"已多选 {len(current)} 个对象 ({', '.join(parts)})"
            self.pick_labels["id"].setText(summary)
            self.pick_labels["role"].setText("Multi-Selection")
            self.pick_labels["story"].setText("-")
            self.pick_labels["section"].setText("-")
            self.pick_labels["material"].setText("-")
            self.pick_labels["coords"].setText("-")
            preview = ", ".join(oid for _, oid in current[:8])
            if len(current) > 8:
                preview += f" ... (+{len(current) - 8})"
            self.pick_labels["metrics"].setText(preview)
            self.statusBar().showMessage(summary)

        self._render_selection_highlights()
        if hasattr(self, "_sync_selection_filter_bar"):
            self._sync_selection_filter_bar()
        return list(self._selected_objects)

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
            return
        combined = meshes[0] if len(meshes) == 1 else pv.merge(meshes)
        has_surface = combined.n_cells > 0 and (
            is_extruded_view or any(t in ("node", "area") for t, _ in self._selected_objects)
        )
        mesh_kwargs: dict[str, Any] = {
            "color": "#fde047",
            "line_width": 9.0,
            "pickable": False,
            "name": "focus_highlight",
        }
        if has_surface:
            mesh_kwargs.update({"opacity": 0.65, "show_edges": True, "edge_color": "#f59e0b"})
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
            mesh_kwargs: dict[str, Any] = {
                "color": "#fde047",
                "line_width": 9.0,
                "pickable": False,
                "name": "focus_highlight",
            }
            if is_extruded_view or object_type in ("node", "area"):
                mesh_kwargs.update({"opacity": 0.65, "show_edges": True, "edge_color": "#f59e0b"})
            self.plotter.add_mesh(highlight_mesh, **mesh_kwargs)
            if move_camera and center is not None:
                try:
                    self.plotter.camera.focal_point = center
                    self.plotter.render()
                except Exception:
                    pass
        return center


__all__ = ["ViewportInteractionMixin", "_infer_actor_kind"]
