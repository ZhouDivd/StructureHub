"""Mouse, keyboard, hit-testing, box-selection, and snap-input mixin for Layout2DCanvas."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QComboBox, QLineEdit, QMenu

from structai.viewer.layout2d.canvas_painter import _SNAP_SYMBOLS
from structai.viewer.layout2d.tools_draw import DrawToolKind

if TYPE_CHECKING:
    from structai.viewer.layout2d.canvas_widget import Layout2DCanvas


def _dist_point_to_seg(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    lsq = dx * dx + dy * dy
    if lsq <= 1e-18:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / lsq))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _point_in_poly(u: float, v: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > v) != (yj > v)) and (u < (xj - xi) * (v - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _seg_intersects_box(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    ux0: float,
    ux1: float,
    vy0: float,
    vy1: float,
) -> bool:
    if max(x1, x2) < ux0 or min(x1, x2) > ux1 or max(y1, y2) < vy0 or min(y1, y2) > vy1:
        return False
    # Sample 5 points + endpoints; sufficient for crossing selection hit-testing
    for k in range(6):
        t = k / 5.0
        px = x1 + t * (x2 - x1)
        py = y1 + t * (y2 - y1)
        if ux0 <= px <= ux1 and vy0 <= py <= vy1:
            return True
    return False


class CanvasInputMixin:
    """Mixin handling hit-testing, box selection, snapping, and Qt mouse/key/wheel events."""

    def _pick_at_world(
        self: Layout2DCanvas,
        u: float,
        v: float,
        *,
        allowed_types: set[str] | None = None,
    ) -> tuple[str, str] | None:
        if self._projection is None:
            return None
        tol_m = max(0.18, 10.0 / self._px_per_m)
        best: tuple[float, str, str] | None = None

        if allowed_types is None or "member" in allowed_types:
            for m in self._projection.members:
                if m.ghost:
                    continue
                if m.is_point_column:
                    d = math.hypot(m.p1_uv[0] - u, m.p1_uv[1] - v)
                    hit_tol = max(tol_m, 0.5 * max(m.width_m, m.depth_m))
                else:
                    d = _dist_point_to_seg(u, v, m.p1_uv[0], m.p1_uv[1], m.p2_uv[0], m.p2_uv[1])
                    hit_tol = tol_m
                if d <= hit_tol and (best is None or d < best[0]):
                    best = (d, "member", m.id)

        if allowed_types is None or "area" in allowed_types:
            for a in self._projection.areas:
                if a.ghost:
                    continue
                if a.area_type == "wall" and len(a.polygon_uv) >= 2:
                    d = _dist_point_to_seg(
                        u, v, a.polygon_uv[0][0], a.polygon_uv[0][1], a.polygon_uv[1][0], a.polygon_uv[1][1]
                    )
                    if d <= max(tol_m, a.thickness) and (best is None or d < best[0]):
                        best = (d, "area", a.id)

        # Standalone nodes only win when nothing else was hit, or when nodes are explicitly requested.
        if (allowed_types is not None and "node" in allowed_types) or (
            allowed_types is None and best is None
        ):
            best_node: tuple[float, str, str] | None = None
            for n in self._projection.nodes:
                if n.ghost:
                    continue
                d = math.hypot(n.uv[0] - u, n.uv[1] - v)
                if d <= tol_m and (best_node is None or d < best_node[0]):
                    best_node = (d, "node", n.id)
            if best_node is not None and (best is None or best_node[0] < best[0]):
                best = best_node

        if best is None and (allowed_types is None or "area" in allowed_types):
            for a in self._projection.areas:
                if a.ghost or a.area_type == "wall":
                    continue
                if len(a.polygon_uv) >= 3 and _point_in_poly(u, v, a.polygon_uv):
                    best = (tol_m, "area", a.id)
                    break

        return (best[1], best[2]) if best is not None else None

    def _box_select(self: Layout2DCanvas, p1_px: QPointF, p2_px: QPointF) -> list[tuple[str, str]]:
        if self._projection is None:
            return []
        u1, v1 = self.screen_to_world(p1_px.x(), p1_px.y())
        u2, v2 = self.screen_to_world(p2_px.x(), p2_px.y())
        ux0, ux1 = min(u1, u2), max(u1, u2)
        vy0, vy1 = min(v1, v2), max(v1, v2)
        crossing = p2_px.x() < p1_px.x()  # Right-to-left = Crossing (绿虚框); Left-to-right = Window (蓝实框)
        hits: list[tuple[str, str]] = []

        for m in self._projection.members:
            if m.ghost:
                continue
            x1, y1 = m.p1_uv
            x2, y2 = m.p2_uv
            inside_1 = ux0 <= x1 <= ux1 and vy0 <= y1 <= vy1
            inside_2 = ux0 <= x2 <= ux1 and vy0 <= y2 <= vy1
            if (inside_1 and inside_2) or (
                crossing and _seg_intersects_box(x1, y1, x2, y2, ux0, ux1, vy0, vy1)
            ):
                hits.append(("member", m.id))

        for a in self._projection.areas:
            if a.ghost:
                continue
            if a.area_type == "wall" and len(a.polygon_uv) >= 2:
                x1, y1 = a.polygon_uv[0]
                x2, y2 = a.polygon_uv[1]
                in1 = ux0 <= x1 <= ux1 and vy0 <= y1 <= vy1
                in2 = ux0 <= x2 <= ux1 and vy0 <= y2 <= vy1
                if (in1 and in2) or (
                    crossing and _seg_intersects_box(x1, y1, x2, y2, ux0, ux1, vy0, vy1)
                ):
                    hits.append(("area", a.id))
            elif len(a.polygon_uv) >= 3:
                pts = a.polygon_uv
                all_in = all(ux0 <= x <= ux1 and vy0 <= y <= vy1 for x, y in pts)
                if all_in or (
                    crossing
                    and (
                        any(ux0 <= x <= ux1 and vy0 <= y <= vy1 for x, y in pts)
                        or any(
                            _seg_intersects_box(
                                pts[i][0],
                                pts[i][1],
                                pts[(i + 1) % len(pts)][0],
                                pts[(i + 1) % len(pts)][1],
                                ux0,
                                ux1,
                                vy0,
                                vy1,
                            )
                            for i in range(len(pts))
                        )
                    )
                ):
                    hits.append(("area", a.id))

        for n in self._projection.nodes:
            if n.ghost:
                continue
            if ux0 <= n.uv[0] <= ux1 and vy0 <= n.uv[1] <= vy1:
                hits.append(("node", n.id))
        return hits

    def wheelEvent(self: Layout2DCanvas, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.15 if delta > 0 else (1.0 / 1.15)
        pos = event.position()
        before_u, before_v = self.screen_to_world(pos.x(), pos.y())
        self._px_per_m = max(0.05, min(800.0, self._px_per_m * factor))
        after_u, after_v = self.screen_to_world(pos.x(), pos.y())
        self._center_u += before_u - after_u
        self._center_v += before_v - after_v
        self._zooming_underlay = True
        self._zoom_debounce_timer.start()
        self.update()
        event.accept()

    def mousePressEvent(self: Layout2DCanvas, event: QMouseEvent) -> None:
        self.setFocus()
        pos = event.position()
        if event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            self._panning = True
            self._pan_button = event.button()
            self._pan_last_pos = pos
            self._pan_offset_px = (0.0, 0.0)
            self._panning_cache_origin_uv = (self._center_u, self._center_v)
            if event.button() == Qt.MouseButton.MiddleButton or bool(
                event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            ):
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        raw_u, raw_v = self.screen_to_world(pos.x(), pos.y())
        if self.state_machine.tool == DrawToolKind.SELECT:
            self._box_start_px = pos
            self._box_cur_px = pos
            self.update()
            return

        if self.state_machine.tool == DrawToolKind.OFFSET:
            hit = self._pick_at_world(raw_u, raw_v, allowed_types={"member", "area"})
            hit_token = f"{hit[0]}:{hit[1]}" if hit is not None else ""
            self.memberActionRequested.emit("offset", hit_token, raw_u, raw_v)
            return

        if self.state_machine.tool in (
            DrawToolKind.EXTEND,
            DrawToolKind.TRIM,
            DrawToolKind.MATCH_PROP,
        ):
            hit = self._pick_at_world(raw_u, raw_v, allowed_types={"member"})
            self.memberActionRequested.emit(
                self.state_machine.tool.value,
                hit[1] if hit is not None else "",
                raw_u,
                raw_v,
            )
            return

        snapped_pt = self._active_snap.point if self._active_snap is not None else (raw_u, raw_v)
        eff_u, eff_v = self.state_machine.effective_point(snapped_pt)
        self.pointCommitted.emit(eff_u, eff_v)
        self.update()

    def mouseMoveEvent(self: Layout2DCanvas, event: QMouseEvent) -> None:
        pos = event.position()
        if self._panning and self._pan_last_pos is not None:
            dx = pos.x() - self._pan_last_pos.x()
            dy = pos.y() - self._pan_last_pos.y()
            ox, oy = self._pan_offset_px
            new_ox, new_oy = ox + dx, oy + dy
            self._pan_offset_px = (new_ox, new_oy)
            self._center_u -= dx / self._px_per_m
            self._center_v += dy / self._px_per_m
            self._pan_last_pos = pos
            if math.hypot(new_ox, new_oy) >= 4.0:
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.update()
            return

        raw_u, raw_v = self.screen_to_world(pos.x(), pos.y())
        if self._box_start_px is not None:
            self._box_cur_px = pos
            self.update()
            return

        had_snap = self._active_snap is not None
        if self.snap_enabled and self.state_machine.tool != DrawToolKind.SELECT:
            r_m = max(0.08, self.snap_pixel_radius / self._px_per_m)
            base_pt = self.state_machine.points[-1] if self.state_machine.points else None
            self._active_snap = self._snap_index.query(
                (raw_u, raw_v), radius_m=r_m, modes=self.snap_modes, base_point_xy=base_pt
            )
        else:
            self._active_snap = None

        eff_pt = self._active_snap.point if self._active_snap is not None else (raw_u, raw_v)
        eff_pt = self.state_machine.effective_point(eff_pt)
        self.state_machine.cursor_uv = eff_pt
        snap_label = _SNAP_SYMBOLS[self._active_snap.mode][0] if self._active_snap is not None else ""
        self.cursorMoved.emit(eff_pt[0], eff_pt[1], snap_label)
        if self.state_machine.tool != DrawToolKind.SELECT or had_snap or self.state_machine.points:
            self.update()

    def mouseReleaseEvent(self: Layout2DCanvas, event: QMouseEvent) -> None:
        if self._panning and event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            drag_dist = math.hypot(self._pan_offset_px[0], self._pan_offset_px[1])
            was_right = event.button() == Qt.MouseButton.RightButton
            if was_right and drag_dist < 4.0 and self._panning_cache_origin_uv is not None:
                self._center_u, self._center_v = self._panning_cache_origin_uv
            self._panning = False
            self._pan_button = None
            self._pan_last_pos = None
            self._pan_offset_px = (0.0, 0.0)
            self._panning_cache_origin_uv = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.invalidate_underlay_cache()
            self.invalidate_projection_cache()
            self.update()
            if was_right and drag_dist < 4.0:
                if self.state_machine.tool == DrawToolKind.SLAB and len(self.state_machine.points) >= 3:
                    pts = list(self.state_machine.points)
                    self.state_machine.points.clear()
                    self.polygonFinished.emit(pts)
                    self.update()
                else:
                    self._show_context_menu(event.globalPosition().toPoint())
            return

        if event.button() == Qt.MouseButton.LeftButton and self._box_start_px is not None:
            start = self._box_start_px
            end = event.position()
            self._box_start_px = None
            self._box_cur_px = None
            drag_dist = math.hypot(end.x() - start.x(), end.y() - start.y())
            ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            if drag_dist < 5.0:
                u, v = self.screen_to_world(end.x(), end.y())
                hit = self._pick_at_world(u, v)
                if hit is not None:
                    if ctrl:
                        if hit in self._selected_items:
                            self._selected_items.remove(hit)
                        else:
                            self._selected_items.add(hit)
                    else:
                        self._selected_items = {hit}
                elif not ctrl:
                    self._selected_items.clear()
            else:
                hits = self._box_select(start, end)
                if ctrl:
                    self._selected_items.update(hits)
                else:
                    self._selected_items = set(hits)
            self.selectionChanged.emit(sorted(self._selected_items))
            self.update()

    def _show_context_menu(self: Layout2DCanvas, global_pos: QPoint) -> None:
        menu = QMenu(self)
        act_cancel = menu.addAction("结束当前命令 (Esc)")
        act_fit = menu.addAction("全图适配")
        menu.addSeparator()
        act_undo = menu.addAction("撤销")
        act_redo = menu.addAction("重做")
        act_del = menu.addAction("删除选中")
        act_del.setEnabled(bool(self._selected_items))
        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen is act_cancel:
            self._cancel_active_command()
        elif chosen is act_fit:
            self.fit_extents()
            self.fitRequested.emit()
        elif chosen is act_undo:
            self.undoRequested.emit()
        elif chosen is act_redo:
            self.redoRequested.emit()
        elif chosen is act_del:
            self.deleteRequested.emit()

    def _cancel_active_command(self: Layout2DCanvas) -> None:
        if self.state_machine.points or self.state_machine.tool != DrawToolKind.SELECT:
            self.state_machine.cancel()
            self.toolChanged.emit(self.state_machine.tool.value)
        else:
            self._selected_items.clear()
            self.selectionChanged.emit([])
        self.cancelToolRequested.emit()
        self.escapeRequested.emit()
        self.update()

    def keyPressEvent(self: Layout2DCanvas, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        if key == Qt.Key.Key_F8:
            self.state_machine.ortho_enabled = not self.state_machine.ortho_enabled
            self.orthoToggled.emit(self.state_machine.ortho_enabled)
            self.update()
            return
        if key == Qt.Key.Key_Escape:
            self._cancel_active_command()
            return
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            focus_w = QApplication.focusWidget()
            if key == Qt.Key.Key_Space and isinstance(
                focus_w, (QLineEdit, QAbstractSpinBox, QComboBox)
            ):
                super().keyPressEvent(event)
                return
            if self.state_machine.tool == DrawToolKind.SLAB and len(self.state_machine.points) >= 3:
                pts = list(self.state_machine.points)
                self.state_machine.points.clear()
                self.polygonFinished.emit(pts)
            elif self.state_machine.tool == DrawToolKind.SELECT:
                self.state_machine.last_command = self._last_draw_tool
                kind = self.state_machine.repeat_last()
                self.toolChanged.emit(kind.value)
                self.repeatLastToolRequested.emit()
            elif key == Qt.Key.Key_Space:
                self.repeatLastToolRequested.emit()
            self.update()
            return
        if key == Qt.Key.Key_Delete:
            self.deleteRequested.emit()
            return
        if (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_Z:
            self.undoRequested.emit()
            return
        if (mods & Qt.KeyboardModifier.ControlModifier) and key == Qt.Key.Key_Y:
            self.redoRequested.emit()
            return
        super().keyPressEvent(event)

    def resizeEvent(self: Layout2DCanvas, event: Any) -> None:
        self.invalidate_underlay_cache()
        self.invalidate_projection_cache()
        super().resizeEvent(event)
