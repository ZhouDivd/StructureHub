"""Mouse event remapping, VTK observers, and 3D scene-asset drag-move."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QFrame


def _unproject_display(
    renderer: Any, disp_x: float, disp_y: float, z_ndc: float
) -> np.ndarray:
    renderer.SetDisplayPoint(float(disp_x), float(disp_y), float(z_ndc))
    renderer.DisplayToWorld()
    wp = renderer.GetWorldPoint()
    w = float(wp[3]) if abs(float(wp[3])) > 1e-12 else 1.0
    return np.array([float(wp[0]) / w, float(wp[1]) / w, float(wp[2]) / w], dtype=np.float64)


class SceneDragMixin:
    """CAD/ETABS mouse remapping, VTK pick observers, and 3D scene-asset drag-move."""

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

    def _scene_asset_world_bounds(
        self, asset_id: str
    ) -> tuple[float, float, float, float, float, float] | None:
        cached = getattr(self, "_scene_asset_bounds", {}).get(asset_id)
        if cached is not None and len(cached) == 6:
            return tuple(float(v) for v in cached)  # type: ignore[return-value]
        model = getattr(self, "_model", None)
        if model is None:
            return None
        asset = next((a for a in model.scene_assets if a.id == asset_id), None)
        if asset is None or not asset.bounds_m or len(asset.bounds_m) != 6:
            return None
        x0, y0, z0, x1, y1, z1 = [float(v) for v in asset.bounds_m]
        ox, oy, oz = [float(v) for v in asset.offset_xyz]
        scale = float(asset.scale)
        rad = math.radians(float(asset.rotation_z_deg))
        c, s = math.cos(rad), math.sin(rad)
        xs: list[float] = []
        ys: list[float] = []
        for lx in (x0, x1):
            for ly in (y0, y1):
                xs.append((lx * scale) * c - (ly * scale) * s + ox)
                ys.append((lx * scale) * s + (ly * scale) * c + oy)
        zs = [z0 * scale + oz, z1 * scale + oz]
        return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))

    def _display_to_plane_xy(
        self, disp_x: float, disp_y: float, z_plane: float
    ) -> tuple[float, float, float] | None:
        renderer = getattr(getattr(self, "plotter", None), "renderer", None)
        if renderer is None:
            return None
        p0 = _unproject_display(renderer, disp_x, disp_y, 0.0)
        p1 = _unproject_display(renderer, disp_x, disp_y, 1.0)
        d = p1 - p0
        if abs(float(d[2])) < 1e-8:
            return None
        t = (float(z_plane) - float(p0[2])) / float(d[2])
        pt = p0 + t * d
        return (float(pt[0]), float(pt[1]), float(pt[2]))

    def _display_to_vertical_z(
        self,
        disp_x: float,
        disp_y: float,
        anchor_xyz: tuple[float, float, float],
    ) -> float | None:
        renderer = getattr(getattr(self, "plotter", None), "renderer", None)
        if renderer is None:
            return None
        cam = renderer.GetActiveCamera() if hasattr(renderer, "GetActiveCamera") else None
        if cam is None:
            return None
        p0 = _unproject_display(renderer, disp_x, disp_y, 0.0)
        p1 = _unproject_display(renderer, disp_x, disp_y, 1.0)
        d = p1 - p0
        cpos = cam.GetPosition()
        cfp = cam.GetFocalPoint()
        nx = float(cpos[0]) - float(cfp[0])
        ny = float(cpos[1]) - float(cfp[1])
        norm = math.hypot(nx, ny)
        if norm < 1e-8:
            return None
        nx /= norm
        ny /= norm
        denom = float(d[0]) * nx + float(d[1]) * ny
        if abs(denom) < 1e-8:
            return None
        rhs = (float(anchor_xyz[0]) - float(p0[0])) * nx + (float(anchor_xyz[1]) - float(p0[1])) * ny
        t = rhs / denom
        return float(p0[2] + t * float(d[2]))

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

        # Left button -> Interactive 3D drag-move for selected scene assets (drag mode or Shift+drag)
        if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            drag_mode = bool(getattr(self, "_scene_drag_mode", False))
            shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if (drag_mode or shift_held) and self._model is not None and self._model.scene_assets:
                dpr = float(widget.devicePixelRatioF()) if hasattr(widget, "devicePixelRatioF") else 1.0
                h_qt = float(widget.height())
                disp_x = float(pos.x()) * dpr
                disp_y = (h_qt - float(pos.y())) * dpr
                sa_ids = [
                    oid for otype, oid in getattr(self, "_selected_objects", []) if otype == "scene_asset"
                ]
                hit_sa = self._pick_scene_asset_at_display_pos(disp_x, disp_y)
                if hit_sa is not None and (drag_mode or not sa_ids):
                    hit_asset, hit_pt = hit_sa
                    if hit_asset.id not in sa_ids:
                        evt = self._build_scene_asset_pick_event(hit_asset, hit_pt)
                        self.handle_pick_event(evt, multi=False)
                        self._render_selection_highlights()
                        sa_ids = [hit_asset.id]
                if sa_ids:
                    b0 = self._scene_asset_world_bounds(sa_ids[0])
                    z_plane = float(b0[4]) if b0 is not None else 0.0
                    anchor_pt = (
                        hit_sa[1]
                        if (hit_sa is not None and hit_sa[0].id in sa_ids)
                        else self._display_to_plane_xy(disp_x, disp_y, z_plane)
                    )
                    if anchor_pt is not None:
                        z_mode = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                        self._scene_drag_active = True
                        self._scene_drag_ids = list(sa_ids)
                        self._scene_drag_z_mode = z_mode
                        self._scene_drag_plane_z = float(anchor_pt[2])
                        self._scene_drag_anchor = anchor_pt
                        self._scene_drag_delta = (0.0, 0.0, 0.0)
                        self._scene_drag_press_qt = (float(pos.x()), float(pos.y()))
                        return True

            self._box_start_qt = (float(pos.x()), float(pos.y()))
            self._box_dragging = False
            return True

        if (
            etype == QEvent.Type.MouseMove
            and getattr(self, "_scene_drag_active", False)
            and (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            dpr = float(widget.devicePixelRatioF()) if hasattr(widget, "devicePixelRatioF") else 1.0
            h_qt = float(widget.height())
            disp_x = float(pos.x()) * dpr
            disp_y = (h_qt - float(pos.y())) * dpr
            anchor = getattr(self, "_scene_drag_anchor", (0.0, 0.0, 0.0))
            dx, dy, dz = 0.0, 0.0, 0.0
            if getattr(self, "_scene_drag_z_mode", False):
                cur_z = self._display_to_vertical_z(disp_x, disp_y, anchor)
                if cur_z is not None:
                    dz = float(cur_z) - float(anchor[2])
            else:
                cur_xy = self._display_to_plane_xy(
                    disp_x, disp_y, float(getattr(self, "_scene_drag_plane_z", anchor[2]))
                )
                if cur_xy is not None:
                    dx = float(cur_xy[0]) - float(anchor[0])
                    dy = float(cur_xy[1]) - float(anchor[1])
            self._scene_drag_delta = (dx, dy, dz)
            actors = getattr(getattr(self.plotter, "renderer", None), "actors", {}) or {}
            for aid in getattr(self, "_scene_drag_ids", []):
                act = actors.get(f"scene_asset_{aid}")
                if act is not None and hasattr(act, "SetPosition"):
                    act.SetPosition(dx, dy, dz)
            hl_act = actors.get("focus_highlight")
            if hl_act is not None and hasattr(hl_act, "SetPosition"):
                hl_act.SetPosition(dx, dy, dz)
            try:
                self.plotter.render()
            except Exception:
                pass
            if hasattr(self, "statusBar"):
                self.statusBar().showMessage(
                    f"拖拽移动体块: ΔX={dx:+.2f}m, ΔY={dy:+.2f}m, ΔZ={dz:+.2f}m (松开左键确认)"
                )
            return True

        if (
            etype == QEvent.Type.MouseMove
            and getattr(self, "_box_start_qt", None) is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            sx, sy = self._box_start_qt
            ex, ey = float(pos.x()), float(pos.y())
            if abs(ex - sx) > 5.0 or abs(ey - sy) > 5.0:
                self._box_dragging = True
                if getattr(self, "_box_overlay", None) is not None:
                    crossing = ex < sx
                    if crossing:
                        self._box_overlay.setStyleSheet(
                            "border: 1.5px dashed #22c55e; "
                            "background-color: rgba(34, 197, 94, 0.16);"
                        )
                    else:
                        self._box_overlay.setStyleSheet(
                            "border: 1.5px solid #38bdf8; "
                            "background-color: rgba(56, 189, 248, 0.16);"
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
            if getattr(self, "_scene_drag_active", False):
                self._scene_drag_active = False
                drag_ids = list(getattr(self, "_scene_drag_ids", []))
                dx, dy, dz = getattr(self, "_scene_drag_delta", (0.0, 0.0, 0.0))
                actors = getattr(getattr(self.plotter, "renderer", None), "actors", {}) or {}
                for aid in drag_ids:
                    act = actors.get(f"scene_asset_{aid}")
                    if act is not None and hasattr(act, "SetPosition"):
                        act.SetPosition(0.0, 0.0, 0.0)
                hl_act = actors.get("focus_highlight")
                if hl_act is not None and hasattr(hl_act, "SetPosition"):
                    hl_act.SetPosition(0.0, 0.0, 0.0)
                if (
                    (math.hypot(dx, dy) > 1e-3 or abs(dz) > 1e-3)
                    and drag_ids
                    and hasattr(self, "move_selected_scene_assets")
                ):
                    self.move_selected_scene_assets(dx, dy, dz, asset_ids=drag_ids)
                else:
                    try:
                        self.plotter.render()
                    except Exception:
                        pass
                return True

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
