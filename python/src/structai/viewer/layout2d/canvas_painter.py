"""QPainter rendering mixin and cached pixmap helpers for Layout2DCanvas."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np
from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPixmap, QPolygonF

from structai.viewer.layout2d.spatial_index import SnapMode
from structai.viewer.themes import get_theme_tokens

if TYPE_CHECKING:
    from structai.viewer.layout2d.canvas_widget import Layout2DCanvas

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


def _member_label_angle_deg(dx: float, dy: float) -> float:
    """Return screen-space label rotation in [-90, 90) deg aligned with a member."""
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return 0.0
    angle = math.degrees(math.atan2(dy, dx))
    if angle >= 89.999:
        angle -= 180.0
    elif angle < -90.001:
        angle += 180.0
    return angle


class CanvasPainterMixin:
    """Mixin implementing QPainter rendering for grid, underlay, USM entities, and overlays."""

    def _ensure_underlay_pixmap(self: Layout2DCanvas) -> QPixmap | None:
        if self._underlay is None or self.width() <= 0 or self.height() <= 0:
            return None
        if self._zooming_underlay:
            return self._underlay_cache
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
        self._underlay_cache_view = (self._center_u, self._center_v, self._px_per_m)
        return pm

    def _draw_scaled_pixmap(
        self: Layout2DCanvas,
        painter: QPainter,
        cache: QPixmap | None,
        cache_view: tuple[float, float, float] | None,
    ) -> None:
        if cache is None or cache_view is None:
            return
        cu0, cv0, ppm0 = cache_view
        w_pm = float(cache.width())
        h_pm = float(cache.height())
        if w_pm <= 0 or h_pm <= 0 or ppm0 <= 0:
            return
        u_left = cu0 - 0.5 * w_pm / ppm0
        v_top = cv0 + 0.5 * h_pm / ppm0
        u_right = cu0 + 0.5 * w_pm / ppm0
        v_bot = cv0 - 0.5 * h_pm / ppm0
        tl = self.world_to_screen(u_left, v_top)
        br = self.world_to_screen(u_right, v_bot)
        painter.drawPixmap(QRectF(tl, br), cache, QRectF(0.0, 0.0, w_pm, h_pm))

    def _ensure_projection_pixmap(self: Layout2DCanvas) -> QPixmap | None:
        if self._projection is None or self.width() <= 0 or self.height() <= 0:
            return None
        if self._zooming_underlay:
            return self._projection_cache
        key = (
            id(self._projection),
            self.width(),
            self.height(),
            round(self._center_u, 6),
            round(self._center_v, 6),
            round(self._px_per_m, 4),
            self._light_theme,
            self.show_supports,
        )
        if self._projection_cache is not None and self._projection_cache_key == key:
            return self._projection_cache

        pm = QPixmap(self.width(), self.height())
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        use_aa = len(self._projection.members) < 800 or self._px_per_m >= 15.0
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, use_aa)
        self._paint_projection_entities(painter, selected_only=False)
        painter.end()

        self._projection_cache = pm
        self._projection_cache_key = key
        self._projection_cache_view = (self._center_u, self._center_v, self._px_per_m)
        return pm

    def paintEvent(self: Layout2DCanvas, _event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tokens = get_theme_tokens(self._light_theme)
        painter.fillRect(self.rect(), QColor(tokens["bg_canvas"]))

        # 1. Background coordinate grid & USM axis lines
        self._paint_grid_and_axes(painter)

        # 2. Cached vector underlay + structural base layer (60fps pan & debounced zoom)
        if self._panning:
            ox, oy = self._pan_offset_px
            ix, iy = int(round(ox)), int(round(oy))
            if self._underlay_cache is not None:
                painter.drawPixmap(ix, iy, self._underlay_cache)
            if self._projection_cache is not None:
                painter.drawPixmap(ix, iy, self._projection_cache)
        elif self._zooming_underlay:
            if self._underlay_cache is not None:
                self._draw_scaled_pixmap(painter, self._underlay_cache, self._underlay_cache_view)
            if self._projection_cache is not None:
                self._draw_scaled_pixmap(painter, self._projection_cache, self._projection_cache_view)
        else:
            underlay_pm = self._ensure_underlay_pixmap()
            if underlay_pm is not None:
                painter.drawPixmap(0, 0, underlay_pm)
            proj_pm = self._ensure_projection_pixmap()
            if proj_pm is not None:
                painter.drawPixmap(0, 0, proj_pm)
            if self._selected_items and self._projection is not None:
                self._paint_projection_entities(painter, selected_only=True)

        # 3. Rubber-band draw preview, selection box, and snap cursor
        self._paint_overlays(painter)
        painter.end()

    def _paint_grid_and_axes(self: Layout2DCanvas, painter: QPainter) -> None:
        w, h = self.width(), self.height()
        tokens = get_theme_tokens(self._light_theme)
        if self.show_grid:
            raw_step = 32.0 / max(self._px_per_m, 1e-4)
            mag = 10.0 ** math.floor(math.log10(max(raw_step, 1e-6)))
            norm = raw_step / mag
            mult = 1.0 if norm <= 1.5 else (2.0 if norm <= 3.5 else (5.0 if norm <= 7.0 else 10.0))
            step = max(0.5, mult * mag)
            u0, v1 = self.screen_to_world(0, 0)
            u1, v0 = self.screen_to_world(w, h)
            minor_pen = QPen(QColor(tokens["grid_minor"]), 1.0)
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
            if self.show_inferred_grids:
                axis_pen = QPen(QColor(tokens["axis_line"]), 1.0, Qt.PenStyle.DashDotLine)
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
        self: Layout2DCanvas,
        painter: QPainter,
        center: QPointF,
        label: str,
        border_col: QColor,
        radius: float = 10.0,
    ) -> None:
        if not label:
            return
        tokens = get_theme_tokens(self._light_theme)
        fill_col = QColor(tokens["bg_canvas"])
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

    def _paint_custom_grids(self: Layout2DCanvas, painter: QPainter) -> None:
        if self._projection is None:
            return
        custom_line_grids = getattr(self._projection, "custom_line_grids", [])
        custom_arc_grids = getattr(self._projection, "custom_arc_grids", [])
        if not custom_line_grids and not custom_arc_grids:
            return

        tokens = get_theme_tokens(self._light_theme)
        line_col = QColor(tokens["accent"])
        line_col.setAlpha(170)
        bubble_col = QColor(tokens["accent"])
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

    def _paint_projection(self: Layout2DCanvas, painter: QPainter) -> None:
        """Render all projection entities directly (also kept for external/test callers)."""
        self._paint_projection_entities(painter, selected_only=False)
        if self._selected_items:
            self._paint_projection_entities(painter, selected_only=True)

    def _paint_projection_entities(
        self: Layout2DCanvas,
        painter: QPainter,
        *,
        selected_only: bool,
    ) -> None:
        if self._projection is None or self.width() <= 0 or self.height() <= 0:
            return
        tokens = get_theme_tokens(self._light_theme)
        w_px, h_px = float(self.width()), float(self.height())
        half_w, half_h = 0.5 * w_px, 0.5 * h_px
        cu, cv, ppm = self._center_u, self._center_v, self._px_per_m
        # World-space viewport frustum with generous 24 px margin
        u_min, v_max = self.screen_to_world(-24.0, -24.0)
        u_max, v_min = self.screen_to_world(w_px + 24.0, h_px + 24.0)

        # Areas first (slabs then walls)
        slab_pen = QPen(QColor(tokens["accent"] if selected_only else "#0284c7"), 1.4)
        slab_fill = QColor(tokens["accent"] if selected_only else "#0ea5e9")
        slab_fill.setAlpha(65 if selected_only else 32)
        wall_col_norm = QColor("#f59e0b" if selected_only else "#e11d48")
        wall_col_ghost = QColor(tokens["text_muted"])
        wall_col_ghost.setAlpha(110)

        for a in self._projection.areas:
            is_sel = ("area", a.id) in self._selected_items
            if selected_only and not is_sel:
                continue
            if not selected_only and is_sel:
                continue
            if a.area_type == "wall" and len(a.polygon_uv) >= 2:
                u1, v1 = a.polygon_uv[0]
                u2, v2 = a.polygon_uv[1]
                if max(u1, u2) < u_min or min(u1, u2) > u_max or max(v1, v2) < v_min or min(v1, v2) > v_max:
                    continue
                p1 = QPointF(half_w + (u1 - cu) * ppm, half_h - (v1 - cv) * ppm)
                p2 = QPointF(half_w + (u2 - cu) * ppm, half_h - (v2 - cv) * ppm)
                col = wall_col_norm if (selected_only or not a.ghost) else wall_col_ghost
                px_w = max(4.0, a.thickness * ppm)
                painter.setPen(QPen(col, px_w, Qt.PenStyle.DashLine if a.ghost else Qt.PenStyle.SolidLine))
                painter.drawLine(p1, p2)
            elif len(a.polygon_uv) >= 3:
                xs = [pt[0] for pt in a.polygon_uv]
                ys = [pt[1] for pt in a.polygon_uv]
                if max(xs) < u_min or min(xs) > u_max or max(ys) < v_min or min(ys) > v_max:
                    continue
                poly = QPolygonF(
                    [QPointF(half_w + (u - cu) * ppm, half_h - (v - cv) * ppm) for u, v in a.polygon_uv]
                )
                painter.setBrush(slab_fill)
                painter.setPen(slab_pen)
                painter.drawPolygon(poly)
                painter.setBrush(Qt.BrushStyle.NoBrush)

        # Members (pre-allocated pens + batched drawLines for solid beams/lines)
        draw_labels = ppm >= 18.0
        label_font = QFont("Consolas", 7) if draw_labels else None
        label_metrics = QFontMetricsF(label_font) if label_font is not None else None
        text_w_cache: dict[str, float] = {}
        line_batches: dict[tuple[str, bool], list[QLineF]] = {}
        label_items: list[tuple[QPointF, float, str, float]] = []

        col_pens: dict[tuple[str, bool], QPen] = {}
        col_brushes: dict[tuple[str, bool], QColor] = {}
        for m in self._projection.members:
            is_sel = ("member", m.id) in self._selected_items
            if selected_only and not is_sel:
                continue
            if not selected_only and is_sel:
                continue
            if m.is_point_column:
                cu_m, cv_m = m.p1_uv
                hw_m = 0.5 * max(m.width_m, 0.2)
                hd_m = 0.5 * max(m.depth_m, 0.2)
                if cu_m + hw_m < u_min or cu_m - hw_m > u_max or cv_m + hd_m < v_min or cv_m - hd_m > v_max:
                    continue
                cx = half_w + (cu_m - cu) * ppm
                cy = half_h - (cv_m - cv) * ppm
                pw = max(6.0, m.width_m * ppm)
                pd = max(6.0, m.depth_m * ppm)
                rect = QRectF(cx - 0.5 * pw, cy - 0.5 * pd, pw, pd)
                col_hex = "#facc15" if selected_only else _ROLE_COLORS.get(m.role, tokens["text_muted"])
                bkey = (col_hex, bool(m.ghost))
                if bkey not in col_brushes:
                    base_col = QColor(col_hex)
                    if m.ghost:
                        base_col.setAlpha(95)
                    fill = QColor(base_col)
                    fill.setAlpha(70 if m.ghost else 160)
                    col_brushes[bkey] = fill
                    col_pens[bkey] = QPen(
                        base_col, 1.5, Qt.PenStyle.DashLine if m.ghost else Qt.PenStyle.SolidLine
                    )
                painter.setBrush(col_brushes[bkey])
                painter.setPen(col_pens[bkey])
                painter.drawRect(rect)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            else:
                u1, v1 = m.p1_uv
                u2, v2 = m.p2_uv
                if max(u1, u2) < u_min or min(u1, u2) > u_max or max(v1, v2) < v_min or min(v1, v2) > v_max:
                    continue
                x1 = half_w + (u1 - cu) * ppm
                y1 = half_h - (v1 - cv) * ppm
                x2 = half_w + (u2 - cu) * ppm
                y2 = half_h - (v2 - cv) * ppm
                role_key = "selected" if selected_only else m.role
                line_batches.setdefault((role_key, bool(m.ghost)), []).append(QLineF(x1, y1, x2, y2))

                if draw_labels and not m.ghost and m.section_id and label_metrics is not None:
                    dx_px = x2 - x1
                    dy_px = y2 - y1
                    if dx_px * dx_px + dy_px * dy_px >= 784.0:  # >= 28 px on screen
                        mid = QPointF(0.5 * (x1 + x2), 0.5 * (y1 + y2))
                        angle = _member_label_angle_deg(dx_px, dy_px)
                        tw = text_w_cache.get(m.section_id)
                        if tw is None:
                            tw = label_metrics.horizontalAdvance(m.section_id)
                            text_w_cache[m.section_id] = tw
                        label_items.append((mid, angle, m.section_id, tw))

        for (role_key, is_ghost), lines in line_batches.items():
            if role_key == "selected":
                hex_c, width = "#facc15", 3.2
            else:
                hex_c = _ROLE_COLORS.get(role_key, tokens["text_muted"])
                width = 2.4 if role_key == "beam" else 2.0
            qcol = QColor(hex_c)
            if is_ghost:
                qcol.setAlpha(95)
            painter.setPen(QPen(qcol, width, Qt.PenStyle.DashLine if is_ghost else Qt.PenStyle.SolidLine))
            painter.drawLines(lines)

        if label_items and label_font is not None:
            painter.setFont(label_font)
            painter.setPen(QPen(QColor(_ROLE_COLORS["beam"] if not selected_only else "#facc15"), 1.0))
            for mid, angle, sec_id, tw in label_items:
                painter.save()
                painter.translate(mid)
                if abs(angle) > 1e-3:
                    painter.rotate(angle)
                painter.drawText(QPointF(-0.5 * tw, -4.0), sec_id)
                painter.restore()

        # Nodes & supports (supports only when show_supports is enabled)
        sup_pen_norm = QPen(QColor("#f97316"), 1.6)
        sup_ghost_col = QColor("#f97316")
        sup_ghost_col.setAlpha(120)
        sup_pen_ghost = QPen(sup_ghost_col, 1.6)
        sel_node_pen = QPen(QColor("#facc15"), 2.0)

        for n in self._projection.nodes:
            is_sel = ("node", n.id) in self._selected_items
            if selected_only and not is_sel:
                continue
            if not selected_only and is_sel:
                continue
            show_sup = n.is_restrained and self.show_supports
            if not (show_sup or is_sel):
                continue
            nu, nv = n.uv
            if nu < u_min or nu > u_max or nv < v_min or nv > v_max:
                continue
            sp = QPointF(half_w + (nu - cu) * ppm, half_h - (nv - cv) * ppm)
            if show_sup:
                painter.setPen(sup_pen_ghost if n.ghost else sup_pen_norm)
                sz = 6.0
                poly = QPolygonF(
                    [
                        QPointF(sp.x(), sp.y() - sz),
                        QPointF(sp.x() - sz, sp.y() + sz),
                        QPointF(sp.x() + sz, sp.y() + sz),
                    ]
                )
                painter.drawPolygon(poly)
            elif is_sel:
                painter.setPen(sel_node_pen)
                painter.drawEllipse(sp, 5.0, 5.0)

        # Applied slab-interior line loads (drawn on base pass)
        if not selected_only and getattr(self._projection, "slab_line_loads", None):
            sl_font = QFont("Consolas", 7)
            for sll in self._projection.slab_line_loads:
                u1, v1 = sll.p1_uv
                u2, v2 = sll.p2_uv
                if max(u1, u2) < u_min or min(u1, u2) > u_max or max(v1, v2) < v_min or min(v1, v2) > v_max:
                    continue
                sp1 = QPointF(half_w + (u1 - cu) * ppm, half_h - (v1 - cv) * ppm)
                sp2 = QPointF(half_w + (u2 - cu) * ppm, half_h - (v2 - cv) * ppm)
                sl_pen = QPen(QColor("#fb7185"), max(2.0, min(5.0, sll.width_m * ppm)), Qt.PenStyle.DashLine)
                painter.setPen(sl_pen)
                painter.drawLine(sp1, sp2)
                if ppm >= 16.0 and abs(sll.val_kn_m) > 1e-6:
                    mid = QPointF(0.5 * (sp1.x() + sp2.x()), 0.5 * (sp1.y() + sp2.y()))
                    painter.setFont(sl_font)
                    painter.setPen(QColor("#fda4af" if not self._light_theme else "#be123c"))
                    painter.drawText(QPointF(mid.x() + 4.0, mid.y() - 3.0), f"{sll.val_kn_m:.1f}kN/m")

    def _paint_overlays(self: Layout2DCanvas, painter: QPainter) -> None:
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

        # Architectural wall auto-load assignment preview overlay
        if getattr(self, "_wall_load_preview", None) is not None:
            color_map = {
                "beam": "#22c55e",
                "slab": "#f97316",
                "skip_shear_wall": "#94a3b8",
                "unmatched": "#64748b",
            }
            lbl_font = QFont("Consolas", 7, QFont.Weight.Bold)
            painter.setFont(lbl_font)
            for seg in getattr(self._wall_load_preview, "segments", ()):
                hex_c = color_map.get(getattr(seg, "assignment", "unmatched"), "#94a3b8")
                is_skip = getattr(seg, "assignment", "") in ("skip_shear_wall", "unmatched")
                style = Qt.PenStyle.DotLine if is_skip else Qt.PenStyle.DashLine
                pw = max(2.5, min(7.0, float(getattr(seg, "thickness_m", 0.2)) * self._px_per_m))
                painter.setPen(QPen(QColor(hex_c), pw, style))
                sp1 = self.world_to_screen(*seg.p1_xy)
                sp2 = self.world_to_screen(*seg.p2_xy)
                painter.drawLine(sp1, sp2)
                if not is_skip and getattr(seg, "load_kn_m", 0.0) > 1e-6 and self._px_per_m >= 14.0:
                    mid = QPointF(0.5 * (sp1.x() + sp2.x()), 0.5 * (sp1.y() + sp2.y()))
                    tag = f"{seg.target_id or ''}:{seg.load_kn_m:.1f}"
                    painter.drawText(QPointF(mid.x() + 4.0, mid.y() - 4.0), tag)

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
            tokens = get_theme_tokens(self._light_theme)
            painter.setPen(QPen(QColor(tokens["accent"]), 1.5))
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
            tokens = get_theme_tokens(self._light_theme)
            cp = self.world_to_screen(*self.state_machine.effective_point(self.state_machine.cursor_uv))
            painter.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
            painter.setPen(QColor(tokens["text_primary"]))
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
