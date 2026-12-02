"""Hardware-friendly 2D orthographic structural canvas with cached underlay buffer & CAD snaps."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import QWidget

from structai.viewer.layout2d.spatial_index import SnapMode, SnapResult, SpatialSnapIndex
from structai.viewer.layout2d.tools_draw import DrawToolKind, DrawToolStateMachine
from structai.viewer.layout2d.underlay import UnderlayDocument
from structai.viewer.layout2d.working_plane import (
    WorkingPlaneProjection,
)

_ROLE_COLORS: dict[str, str] = {
    "column": "#38bdf8",
    "beam": "#22c55e",
    "brace": "#f97316",
    "truss": "#eab308",
    "other": "#a855f7",
}

_SNAP_SYMBOLS: dict[SnapMode, tuple[str, str]] = {
    SnapMode.ENDPOINT: ("□ 端点", "#facc15"),
    SnapMode.GRID_INTERSECTION: ("⊕ 轴网", "#38bdf8"),
    SnapMode.INTERSECTION: ("× 交点", "#fb7185"),
    SnapMode.MIDPOINT: ("△ 中点", "#34d399"),
    SnapMode.PERPENDICULAR: ("⊥ 垂足", "#c084fc"),
    SnapMode.NEAREST: ("◇ 最近", "#94a3b8"),
}


class Layout2DCanvas(QWidget):
    """Interactive 2D orthographic CAD-feel canvas synchronized with 3D USM."""

    cursorMoved = Signal(float, float, str)
    selectionChanged = Signal(list)  # list[tuple[object_type, object_id]]
    pointCommitted = Signal(float, float)
    polygonFinished = Signal(list)
    memberActionRequested = Signal(str, str, float, float)  # tool, member_id, u, v
    deleteRequested = Signal()
    undoRequested = Signal()
    redoRequested = Signal()
    orthoToggled = Signal(bool)
    toolChanged = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Layout2DCanvas")
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(180, 180)

        self._projection: WorkingPlaneProjection | None = None
        self._underlay: UnderlayDocument | None = None
        self._snap_index = SpatialSnapIndex(cell_size_m=2.0)
        self.snap_modes: SnapMode = SnapMode.ALL
        self.snap_enabled: bool = True
        self.snap_pixel_radius: float = 16.0
        self.show_grid: bool = True
        self.state_machine = DrawToolStateMachine()

        # World-to-screen camera: screen_x = width/2 + (u - center_u) * px_per_m
        self._center_u: float = 6.0
        self._center_v: float = 5.0
        self._px_per_m: float = 42.0

        # Static underlay cache for 60fps pan/zoom over 100k vector lines
        self._underlay_cache: QPixmap | None = None
        self._underlay_cache_key: tuple[Any, ...] | None = None

        # Interaction state
        self._panning: bool = False
        self._pan_last_pos: QPointF | None = None
        self._box_start_px: QPointF | None = None
        self._box_cur_px: QPointF | None = None
        self._active_snap: SnapResult | None = None
        self._selected_items: set[tuple[str, str]] = set()
        self._candidate_proposal: Any | None = None
        self._dark_theme: bool = True

    # ------------------------------------------------------------------
    # Data & Camera API
    # ------------------------------------------------------------------
    def set_theme_dark(self, dark: bool) -> None:
        self._dark_theme = bool(dark)
        self.invalidate_underlay_cache()
        self.update()

    def set_scene_data(
        self,
        projection: WorkingPlaneProjection | None,
        underlay: UnderlayDocument | None = None,
        *,
        fit_view: bool = False,
    ) -> None:
        self._projection = projection
        self._underlay = underlay
        self.rebuild_snap_index()
        self.invalidate_underlay_cache()
        if fit_view:
            self.fit_extents()
        else:
            self.update()

    def rebuild_snap_index(self) -> None:
        segs: list[tuple[tuple[float, float], tuple[float, float], str]] = []
        pts: list[tuple[float, float, str]] = []
        gxs: list[float] = []
        gys: list[float] = []
        if self._projection is not None:
            for n in self._projection.nodes:
                if not n.ghost:
                    pts.append((n.uv[0], n.uv[1], n.id))
            for m in self._projection.members:
                if not m.ghost and not m.is_point_column:
                    segs.append((m.p1_uv, m.p2_uv, m.id))
            for a in self._projection.areas:
                if not a.ghost and len(a.polygon_uv) >= 2:
                    if a.area_type == "wall" and len(a.polygon_uv) == 2:
                        segs.append((a.polygon_uv[0], a.polygon_uv[1], a.id))
                    else:
                        for i in range(len(a.polygon_uv)):
                            p1 = a.polygon_uv[i]
                            p2 = a.polygon_uv[(i + 1) % len(a.polygon_uv)]
                            segs.append((p1, p2, a.id))
            gxs = list(self._projection.grid_xs)
            gys = list(self._projection.grid_ys)
        self._snap_index.rebuild(
            underlay=self._underlay,
            usm_segments=segs,
            usm_points=pts,
            grid_xs=gxs,
            grid_ys=gys,
            projection=self._projection,
        )

    def invalidate_underlay_cache(self) -> None:
        self._underlay_cache = None
        self._underlay_cache_key = None

    def set_selected_items(self, items: list[tuple[str, str]]) -> None:
        self._selected_items = {(t, oid) for t, oid in items if oid}
        self.update()

    def set_candidate_proposal(self, proposal: Any | None) -> None:
        self._candidate_proposal = proposal
        self.update()

    def world_to_screen(self, u: float, v: float) -> QPointF:
        sx = 0.5 * self.width() + (u - self._center_u) * self._px_per_m
        sy = 0.5 * self.height() - (v - self._center_v) * self._px_per_m
        return QPointF(sx, sy)

    def screen_to_world(self, x: float, y: float) -> tuple[float, float]:
        u = self._center_u + (x - 0.5 * self.width()) / self._px_per_m
        v = self._center_v - (y - 0.5 * self.height()) / self._px_per_m
        return (u, v)

    def fit_extents(self) -> None:
        xs: list[float] = []
        ys: list[float] = []
        if self._projection is not None:
            for n in self._projection.nodes:
                xs.append(n.uv[0])
                ys.append(n.uv[1])
            for m in self._projection.members:
                xs.extend([m.p1_uv[0], m.p2_uv[0]])
                ys.extend([m.p1_uv[1], m.p2_uv[1]])
            xs.extend(self._projection.grid_xs)
            ys.extend(self._projection.grid_ys)
            for cg in getattr(self._projection, "custom_line_grids", []):
                xs.extend([cg.p1_uv[0], cg.p2_uv[0]])
                ys.extend([cg.p1_uv[1], cg.p2_uv[1]])
            for ag in getattr(self._projection, "custom_arc_grids", []):
                cx, cy = ag.center_uv
                r = abs(ag.radius_m)
                xs.extend([cx - r, cx + r])
                ys.extend([cy - r, cy + r])
        if self._underlay is not None:
            ub = self._underlay.bounds()
            if ub is not None:
                xs.extend([ub[0], ub[1]])
                ys.extend([ub[2], ub[3]])
        if not xs or not ys:
            self._center_u, self._center_v, self._px_per_m = 6.0, 5.0, 40.0
            self.update()
            return
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        span_u = max(2.0, x1 - x0)
        span_v = max(2.0, y1 - y0)
        self._center_u = 0.5 * (x0 + x1)
        self._center_v = 0.5 * (y0 + y1)
        w = max(240, self.width())
        h = max(180, self.height())
        self._px_per_m = max(4.0, min(500.0, 0.78 * min(w / span_u, h / span_v)))
        self.invalidate_underlay_cache()
        self.update()

    # ------------------------------------------------------------------
    # Hit Testing & Snapping
    # ------------------------------------------------------------------
    def _pick_at_world(self, u: float, v: float) -> tuple[str, str] | None:
        if self._projection is None:
            return None
        tol_m = max(0.18, 10.0 / self._px_per_m)
        best: tuple[float, str, str] | None = None

        for n in self._projection.nodes:
            if n.ghost:
                continue
            d = math.hypot(n.uv[0] - u, n.uv[1] - v)
            if d <= tol_m and (best is None or d < best[0]):
                best = (d, "node", n.id)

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

        for a in self._projection.areas:
            if a.ghost:
                continue
            if a.area_type == "wall" and len(a.polygon_uv) >= 2:
                d = _dist_point_to_seg(
                    u, v, a.polygon_uv[0][0], a.polygon_uv[0][1], a.polygon_uv[1][0], a.polygon_uv[1][1]
                )
                if d <= max(tol_m, a.thickness) and (best is None or d < best[0]):
                    best = (d, "area", a.id)
            elif len(a.polygon_uv) >= 3 and _point_in_poly(u, v, a.polygon_uv):
                if best is None:
                    best = (tol_m, "area", a.id)

        return (best[1], best[2]) if best is not None else None

    def _box_select(self, p1_px: QPointF, p2_px: QPointF) -> list[tuple[str, str]]:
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

        for n in self._projection.nodes:
            if n.ghost:
                continue
            if ux0 <= n.uv[0] <= ux1 and vy0 <= n.uv[1] <= vy1:
                hits.append(("node", n.id))
        return hits

    # ------------------------------------------------------------------
    # Mouse & Keyboard Events
    # ------------------------------------------------------------------
    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.15 if delta > 0 else (1.0 / 1.15)
        pos = event.position()
        before_u, before_v = self.screen_to_world(pos.x(), pos.y())
        self._px_per_m = max(3.0, min(600.0, self._px_per_m * factor))
        after_u, after_v = self.screen_to_world(pos.x(), pos.y())
        self._center_u += before_u - after_u
        self._center_v += before_v - after_v
        self.invalidate_underlay_cache()
        self.update()
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus()
        pos = event.position()
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.RightButton
            and bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        ):
            self._panning = True
            self._pan_last_pos = pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if event.button() == Qt.MouseButton.RightButton:
            if self.state_machine.tool == DrawToolKind.SLAB and len(self.state_machine.points) >= 3:
                pts = list(self.state_machine.points)
                self.state_machine.points.clear()
                self.polygonFinished.emit(pts)
                self.update()
            elif self.state_machine.tool != DrawToolKind.SELECT:
                self.state_machine.cancel()
                self.toolChanged.emit(self.state_machine.tool.value)
                self.update()
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        raw_u, raw_v = self.screen_to_world(pos.x(), pos.y())
        if self.state_machine.tool == DrawToolKind.SELECT:
            self._box_start_px = pos
            self._box_cur_px = pos
            self.update()
            return

        if self.state_machine.tool in (
            DrawToolKind.EXTEND,
            DrawToolKind.TRIM,
            DrawToolKind.OFFSET,
            DrawToolKind.MATCH_PROP,
        ):
            hit = self._pick_at_world(raw_u, raw_v)
            if hit is not None and hit[0] == "member":
                self.memberActionRequested.emit(self.state_machine.tool.value, hit[1], raw_u, raw_v)
            return

        snapped_pt = self._active_snap.point if self._active_snap is not None else (raw_u, raw_v)
        eff_u, eff_v = self.state_machine.effective_point(snapped_pt)
        self.pointCommitted.emit(eff_u, eff_v)
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        if self._panning and self._pan_last_pos is not None:
            dx = pos.x() - self._pan_last_pos.x()
            dy = pos.y() - self._pan_last_pos.y()
            self._center_u -= dx / self._px_per_m
            self._center_v += dy / self._px_per_m
            self._pan_last_pos = pos
            self.invalidate_underlay_cache()
            self.update()
            return

        raw_u, raw_v = self.screen_to_world(pos.x(), pos.y())
        if self._box_start_px is not None:
            self._box_cur_px = pos
            self.update()
            return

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
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning and event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            self._panning = False
            self._pan_last_pos = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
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

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        if key == Qt.Key.Key_F8:
            self.state_machine.ortho_enabled = not self.state_machine.ortho_enabled
            self.orthoToggled.emit(self.state_machine.ortho_enabled)
            self.update()
            return
        if key == Qt.Key.Key_Escape:
            if self.state_machine.points or self.state_machine.tool != DrawToolKind.SELECT:
                self.state_machine.cancel()
                self.toolChanged.emit(self.state_machine.tool.value)
            else:
                self._selected_items.clear()
                self.selectionChanged.emit([])
            self.update()
            return
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.state_machine.tool == DrawToolKind.SLAB and len(self.state_machine.points) >= 3:
                pts = list(self.state_machine.points)
                self.state_machine.points.clear()
                self.polygonFinished.emit(pts)
            elif self.state_machine.tool == DrawToolKind.SELECT:
                kind = self.state_machine.repeat_last()
                self.toolChanged.emit(kind.value)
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

    def resizeEvent(self, event: Any) -> None:
        self.invalidate_underlay_cache()
        super().resizeEvent(event)

    # ------------------------------------------------------------------
    # Painting (Cached Underlay Pixmap + Vector USM + Snap HUD)
    # ------------------------------------------------------------------
    def _ensure_underlay_pixmap(self) -> QPixmap | None:
        if self._underlay is None or self.width() <= 0 or self.height() <= 0:
            return None
        key = (
            id(self._underlay),
            self.width(),
            self.height(),
            round(self._center_u, 6),
            round(self._center_v, 6),
            round(self._px_per_m, 4),
            self._underlay.global_opacity,
            self._underlay.global_dimmed,
            tuple((nm, st.visible, st.dimmed, st.opacity) for nm, st in self._underlay.layers.items()),
            (
                self._underlay.transform.scale,
                self._underlay.transform.rotation_deg,
                self._underlay.transform.dx,
                self._underlay.transform.dy,
            ),
        )
        if self._underlay_cache is not None and self._underlay_cache_key == key:
            return self._underlay_cache

        pm = QPixmap(self.width(), self.height())
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        segs = self._underlay.visible_segments_array()
        if len(segs) > 0:
            layers = self._underlay.visible_segment_layers()
            # Vectorized screen projection + frustum cull
            w, h = float(self.width()), float(self.height())
            sx1 = 0.5 * w + (segs[:, 0] - self._center_u) * self._px_per_m
            sy1 = 0.5 * h - (segs[:, 1] - self._center_v) * self._px_per_m
            sx2 = 0.5 * w + (segs[:, 2] - self._center_u) * self._px_per_m
            sy2 = 0.5 * h - (segs[:, 3] - self._center_v) * self._px_per_m
            in_view = (
                (np.maximum(sx1, sx2) >= -2.0)
                & (np.minimum(sx1, sx2) <= w + 2.0)
                & (np.maximum(sy1, sy2) >= -2.0)
                & (np.minimum(sy1, sy2) <= h + 2.0)
            )
            by_color: dict[str, list[QPointF]] = {}
            for i in np.flatnonzero(in_view):
                st = self._underlay.layers.get(layers[int(i)])
                col = st.effective_color if st is not None else "#64748b"
                alpha = int(round((st.opacity if st is not None else self._underlay.global_opacity) * 255))
                ckey = f"{col}:{alpha}"
                buf = by_color.setdefault(ckey, [])
                buf.append(QPointF(float(sx1[i]), float(sy1[i])))
                buf.append(QPointF(float(sx2[i]), float(sy2[i])))

            for ckey, pts in by_color.items():
                col_hex, alpha_s = ckey.split(":")
                qc = QColor(col_hex)
                qc.setAlpha(int(alpha_s))
                painter.setPen(QPen(qc, 1.0))
                # Draw in batched line pairs via QPolygonF pairs using drawLines
                from PySide6.QtCore import QLineF

                lines = [QLineF(pts[k], pts[k + 1]) for k in range(0, len(pts), 2)]
                painter.drawLines(lines)

        painter.setFont(QFont("Microsoft YaHei UI", 8))
        for txt in self._underlay.visible_texts():
            sp = self.world_to_screen(txt.position[0], txt.position[1])
            if -50 <= sp.x() <= self.width() + 50 and -30 <= sp.y() <= self.height() + 30:
                qc = QColor(txt.color)
                qc.setAlpha(int(round(self._underlay.global_opacity * 230)))
                painter.setPen(qc)
                painter.drawText(sp, txt.text)

        painter.end()
        self._underlay_cache = pm
        self._underlay_cache_key = key
        return pm

    def paintEvent(self, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bg = QColor("#0d131d" if self._dark_theme else "#f8fafc")
        painter.fillRect(self.rect(), bg)

        # 1. Background coordinate grid & USM axis lines
        self._paint_grid_and_axes(painter)

        # 2. Cached vector underlay layer
        underlay_pm = self._ensure_underlay_pixmap()
        if underlay_pm is not None:
            painter.drawPixmap(0, 0, underlay_pm)

        # 3. USM working-plane structural entities
        self._paint_projection(painter)

        # 4. Rubber-band draw preview, selection box, and snap cursor
        self._paint_overlays(painter)
        painter.end()

    def _paint_grid_and_axes(self, painter: QPainter) -> None:
        w, h = self.width(), self.height()
        if self.show_grid:
            step = 1.0 if self._px_per_m >= 24.0 else (2.0 if self._px_per_m >= 10.0 else 5.0)
            u0, v1 = self.screen_to_world(0, 0)
            u1, v0 = self.screen_to_world(w, h)
            minor_pen = QPen(QColor("#1a2333" if self._dark_theme else "#e2e8f0"), 1.0)
            painter.setPen(minor_pen)
            gu = math.floor(u0 / step) * step
            while gu <= u1:
                sp = self.world_to_screen(gu, 0.0)
                painter.drawLine(QPointF(sp.x(), 0.0), QPointF(sp.x(), float(h)))
                gu += step
            gv = math.floor(v0 / step) * step
            while gv <= v1:
                sp = self.world_to_screen(0.0, gv)
                painter.drawLine(QPointF(0.0, sp.y()), QPointF(float(w), sp.y()))
                gv += step

        # Structural grid lines
        if self._projection is not None:
            axis_pen = QPen(
                QColor("#334155" if self._dark_theme else "#94a3b8"), 1.0, Qt.PenStyle.DashDotLine
            )
            painter.setPen(axis_pen)
            for gx in self._projection.grid_xs:
                sp = self.world_to_screen(gx, 0.0)
                painter.drawLine(QPointF(sp.x(), 0.0), QPointF(sp.x(), float(h)))
            for gy in self._projection.grid_ys:
                sp = self.world_to_screen(0.0, gy)
                painter.drawLine(QPointF(0.0, sp.y()), QPointF(float(w), sp.y()))
            self._paint_custom_grids(painter)

        # Origin crosshair
        orig = self.world_to_screen(0.0, 0.0)
        painter.setPen(QPen(QColor("#ef4444"), 1.5))
        painter.drawLine(orig, QPointF(orig.x() + 18.0, orig.y()))
        painter.setPen(QPen(QColor("#22c55e"), 1.5))
        painter.drawLine(orig, QPointF(orig.x(), orig.y() - 18.0))

    def _paint_grid_bubble(
        self,
        painter: QPainter,
        center: QPointF,
        label: str,
        border_col: QColor,
        radius: float = 10.0,
    ) -> None:
        if not label:
            return
        fill_col = QColor("#0d131d" if self._dark_theme else "#f8fafc")
        painter.setBrush(fill_col)
        painter.setPen(QPen(border_col, 1.2))
        painter.drawEllipse(center, radius, radius)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        painter.setPen(border_col)
        painter.drawText(
            QRectF(center.x() - radius, center.y() - radius, 2.0 * radius, 2.0 * radius),
            Qt.AlignmentFlag.AlignCenter,
            label,
        )

    def _paint_custom_grids(self, painter: QPainter) -> None:
        if self._projection is None:
            return
        custom_line_grids = getattr(self._projection, "custom_line_grids", [])
        custom_arc_grids = getattr(self._projection, "custom_arc_grids", [])
        if not custom_line_grids and not custom_arc_grids:
            return

        line_col = QColor("#38bdf8" if self._dark_theme else "#0284c7")
        line_col.setAlpha(170)
        bubble_col = QColor("#38bdf8" if self._dark_theme else "#0369a1")
        custom_pen = QPen(line_col, 1.2, Qt.PenStyle.DashDotLine)

        for grid in custom_line_grids:
            sp1 = self.world_to_screen(*grid.p1_uv)
            sp2 = self.world_to_screen(*grid.p2_uv)
            dx = sp2.x() - sp1.x()
            dy = sp2.y() - sp1.y()
            seg_len = math.hypot(dx, dy)
            if seg_len <= 1e-3:
                continue
            ux, uy = dx / seg_len, dy / seg_len
            ext = 16.0
            ep1 = QPointF(sp1.x() - ux * ext, sp1.y() - uy * ext)
            ep2 = QPointF(sp2.x() + ux * ext, sp2.y() + uy * ext)
            painter.setPen(custom_pen)
            painter.drawLine(ep1, ep2)
            label = getattr(grid, "label", "")
            if label:
                bub_r = 10.0
                self._paint_grid_bubble(
                    painter,
                    QPointF(ep1.x() - ux * bub_r, ep1.y() - uy * bub_r),
                    label,
                    bubble_col,
                    bub_r,
                )
                if seg_len >= 60.0:
                    self._paint_grid_bubble(
                        painter,
                        QPointF(ep2.x() + ux * bub_r, ep2.y() + uy * bub_r),
                        label,
                        bubble_col,
                        bub_r,
                    )

        for arc in custom_arc_grids:
            c_px = self.world_to_screen(*arc.center_uv)
            r_px = arc.radius_m * self._px_per_m
            if r_px <= 1.0:
                continue
            arc_rect = QRectF(c_px.x() - r_px, c_px.y() - r_px, 2.0 * r_px, 2.0 * r_px)
            painter.setPen(custom_pen)
            painter.drawArc(
                arc_rect,
                int(round(arc.start_deg * 16.0)),
                int(round(arc.sweep_deg * 16.0)),
            )
            label = getattr(arc, "label", "")
            if label:
                ang_rad = math.radians(arc.start_deg)
                su = arc.center_uv[0] + arc.radius_m * math.cos(ang_rad)
                sv = arc.center_uv[1] + arc.radius_m * math.sin(ang_rad)
                sp_start = self.world_to_screen(su, sv)
                # Screen Y is inverted vs world V, so radial outward unit vector is (cos, -sin).
                rx, ry = math.cos(ang_rad), -math.sin(ang_rad)
                bub_center = QPointF(sp_start.x() + rx * 14.0, sp_start.y() + ry * 14.0)
                painter.setPen(custom_pen)
                painter.drawLine(sp_start, bub_center)
                self._paint_grid_bubble(painter, bub_center, label, bubble_col, 10.0)

    def _paint_projection(self, painter: QPainter) -> None:
        if self._projection is None:
            return
        # Areas first (slabs then walls)
        for a in self._projection.areas:
            selected = ("area", a.id) in self._selected_items
            if a.area_type == "wall" and len(a.polygon_uv) >= 2:
                p1 = self.world_to_screen(*a.polygon_uv[0])
                p2 = self.world_to_screen(*a.polygon_uv[1])
                col = QColor("#f59e0b" if selected else ("#64748b" if a.ghost else "#e11d48"))
                if a.ghost:
                    col.setAlpha(110)
                px_w = max(4.0, a.thickness * self._px_per_m)
                pen = QPen(col, px_w, Qt.PenStyle.DashLine if a.ghost else Qt.PenStyle.SolidLine)
                painter.setPen(pen)
                painter.drawLine(p1, p2)
            elif len(a.polygon_uv) >= 3:
                poly = QPolygonF([self.world_to_screen(u, v) for u, v in a.polygon_uv])
                fill = QColor("#38bdf8" if selected else "#0ea5e9")
                fill.setAlpha(65 if selected else 32)
                painter.setBrush(fill)
                painter.setPen(QPen(QColor("#38bdf8" if selected else "#0284c7"), 1.4))
                painter.drawPolygon(poly)
                painter.setBrush(Qt.BrushStyle.NoBrush)

        # Members
        for m in self._projection.members:
            selected = ("member", m.id) in self._selected_items
            base_col = QColor("#facc15" if selected else _ROLE_COLORS.get(m.role, "#94a3b8"))
            if m.ghost:
                base_col.setAlpha(95)
            if m.is_point_column:
                c = self.world_to_screen(*m.p1_uv)
                pw = max(6.0, m.width_m * self._px_per_m)
                pd = max(6.0, m.depth_m * self._px_per_m)
                rect = QRectF(c.x() - 0.5 * pw, c.y() - 0.5 * pd, pw, pd)
                fill = QColor(base_col)
                fill.setAlpha(70 if m.ghost else 160)
                painter.setBrush(fill)
                painter.setPen(
                    QPen(base_col, 1.5, Qt.PenStyle.DashLine if m.ghost else Qt.PenStyle.SolidLine)
                )
                painter.drawRect(rect)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            else:
                p1 = self.world_to_screen(*m.p1_uv)
                p2 = self.world_to_screen(*m.p2_uv)
                width = 3.2 if selected else (2.4 if m.role == "beam" else 2.0)
                painter.setPen(
                    QPen(base_col, width, Qt.PenStyle.DashLine if m.ghost else Qt.PenStyle.SolidLine)
                )
                painter.drawLine(p1, p2)
                if not m.ghost and self._px_per_m >= 18.0:
                    mid = QPointF(0.5 * (p1.x() + p2.x()), 0.5 * (p1.y() + p2.y()))
                    painter.setFont(QFont("Consolas", 7))
                    painter.drawText(QPointF(mid.x() + 4, mid.y() - 4), m.section_id)

        # Nodes & supports
        for n in self._projection.nodes:
            selected = ("node", n.id) in self._selected_items
            sp = self.world_to_screen(*n.uv)
            if n.is_restrained:
                col = QColor("#f97316")
                if n.ghost:
                    col.setAlpha(120)
                painter.setPen(QPen(col, 1.6))
                sz = 6.0
                poly = QPolygonF(
                    [
                        QPointF(sp.x(), sp.y() - sz),
                        QPointF(sp.x() - sz, sp.y() + sz),
                        QPointF(sp.x() + sz, sp.y() + sz),
                    ]
                )
                painter.drawPolygon(poly)
            elif selected:
                painter.setPen(QPen(QColor("#facc15"), 2.0))
                painter.drawEllipse(sp, 5.0, 5.0)

    def _paint_overlays(self, painter: QPainter) -> None:
        # AI / heuristic candidate preview layer (pending confirmation)
        if self._candidate_proposal is not None:
            cand_pen = QPen(QColor("#22d3ee"), 2.0, Qt.PenStyle.DashLine)
            cand_fill = QColor("#06b6d4")
            cand_fill.setAlpha(60)
            painter.setPen(cand_pen)
            painter.setBrush(cand_fill)
            for col in getattr(self._candidate_proposal, "columns", ()):
                c = self.world_to_screen(*col.xy)
                pw = max(8.0, col.width_m * self._px_per_m)
                pd = max(8.0, col.depth_m * self._px_per_m)
                painter.drawRect(QRectF(c.x() - 0.5 * pw, c.y() - 0.5 * pd, pw, pd))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for wall in getattr(self._candidate_proposal, "walls", ()):
                w_pen = QPen(
                    QColor("#22d3ee"), max(4.0, wall.thickness_m * self._px_per_m), Qt.PenStyle.DashLine
                )
                painter.setPen(w_pen)
                painter.drawLine(self.world_to_screen(*wall.p1_xy), self.world_to_screen(*wall.p2_xy))

        # Rubber-band draw preview
        preview = self.state_machine.build_preview()
        if preview.segments:
            painter.setPen(QPen(QColor("#facc15"), 2.0, Qt.PenStyle.DashLine))
            for a, b in preview.segments:
                painter.drawLine(self.world_to_screen(*a), self.world_to_screen(*b))
        if preview.arcs:
            painter.setPen(QPen(QColor("#facc15"), 2.0, Qt.PenStyle.DashLine))
            for center_uv, radius_m, start_deg, sweep_deg in preview.arcs:
                c_px = self.world_to_screen(*center_uv)
                r_px = radius_m * self._px_per_m
                if r_px > 1.0:
                    arc_rect = QRectF(c_px.x() - r_px, c_px.y() - r_px, 2.0 * r_px, 2.0 * r_px)
                    painter.drawArc(
                        arc_rect,
                        int(round(start_deg * 16.0)),
                        int(round(sweep_deg * 16.0)),
                    )
        if preview.centers:
            painter.setPen(QPen(QColor("#38bdf8"), 1.5))
            for cu, cv in preview.centers:
                cp = self.world_to_screen(cu, cv)
                painter.drawLine(QPointF(cp.x() - 6.0, cp.y()), QPointF(cp.x() + 6.0, cp.y()))
                painter.drawLine(QPointF(cp.x(), cp.y() - 6.0), QPointF(cp.x(), cp.y() + 6.0))
        if preview.rect is not None:
            pa = self.world_to_screen(*preview.rect[0])
            pb = self.world_to_screen(*preview.rect[1])
            rect = QRectF(pa, pb).normalized()
            fill = QColor("#ef4444")
            fill.setAlpha(45)
            painter.setBrush(fill)
            painter.setPen(QPen(QColor("#f87171"), 1.8, Qt.PenStyle.DashLine))
            painter.drawRect(rect)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        if preview.dimension_label:
            cp = self.world_to_screen(*self.state_machine.effective_point(self.state_machine.cursor_uv))
            painter.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
            painter.setPen(QColor("#f8fafc" if self._dark_theme else "#0f172a"))
            painter.drawText(QPointF(cp.x() + 14.0, cp.y() - 12.0), preview.dimension_label)

        # Window / Crossing box selection
        if self._box_start_px is not None and self._box_cur_px is not None:
            rect = QRectF(self._box_start_px, self._box_cur_px).normalized()
            crossing = self._box_cur_px.x() < self._box_start_px.x()
            col = QColor("#22c55e" if crossing else "#3b82f6")
            fill = QColor(col)
            fill.setAlpha(40)
            painter.setBrush(fill)
            painter.setPen(QPen(col, 1.5, Qt.PenStyle.DashLine if crossing else Qt.PenStyle.SolidLine))
            painter.drawRect(rect)
            painter.setBrush(Qt.BrushStyle.NoBrush)

        # Object snap marker
        if self._active_snap is not None:
            sp = self.world_to_screen(*self._active_snap.point)
            label, col_hex = _SNAP_SYMBOLS.get(self._active_snap.mode, ("●", "#facc15"))
            painter.setPen(QPen(QColor(col_hex), 2.0))
            painter.drawRect(QRectF(sp.x() - 6.0, sp.y() - 6.0, 12.0, 12.0))
            painter.setFont(QFont("Microsoft YaHei UI", 8))
            painter.drawText(QPointF(sp.x() + 10.0, sp.y() + 14.0), label)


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


__all__ = ["Layout2DCanvas"]
