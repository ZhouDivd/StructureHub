"""Hardware-friendly 2D orthographic structural canvas with cached underlay buffer & CAD snaps."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QWidget

from structai.viewer.layout2d.canvas_input import (
    CanvasInputMixin,
    _dist_point_to_seg,
    _point_in_poly,
    _seg_intersects_box,
)
from structai.viewer.layout2d.canvas_painter import (
    _ROLE_COLORS,
    _SNAP_SYMBOLS,
    CanvasPainterMixin,
    _member_label_angle_deg,
)
from structai.viewer.layout2d.spatial_index import SnapMode, SnapResult, SpatialSnapIndex
from structai.viewer.layout2d.tools_draw import DrawToolKind, DrawToolStateMachine
from structai.viewer.layout2d.underlay import UnderlayDocument
from structai.viewer.layout2d.working_plane import WorkingPlaneProjection


class Layout2DCanvas(CanvasPainterMixin, CanvasInputMixin, QWidget):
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
    repeatLastToolRequested = Signal()
    cancelToolRequested = Signal()
    escapeRequested = Signal()
    fitRequested = Signal()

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
        self.show_grid: bool = False
        self.show_inferred_grids: bool = False
        self.show_supports: bool = False
        self.state_machine = DrawToolStateMachine()

        # World-to-screen camera: screen_x = width/2 + (u - center_u) * px_per_m
        self._center_u: float = 6.0
        self._center_v: float = 5.0
        self._px_per_m: float = 42.0

        # Static caches for 60fps pan/zoom over large DXF underlays & dense floor plans
        self._underlay_cache: QPixmap | None = None
        self._underlay_cache_key: tuple[Any, ...] | None = None
        self._underlay_cache_view: tuple[float, float, float] | None = None
        self._projection_cache: QPixmap | None = None
        self._projection_cache_key: tuple[Any, ...] | None = None
        self._projection_cache_view: tuple[float, float, float] | None = None

        # Interaction state
        self._panning: bool = False
        self._pan_button: Qt.MouseButton | None = None
        self._pan_last_pos: QPointF | None = None
        self._pan_offset_px: tuple[float, float] = (0.0, 0.0)
        self._panning_cache_origin_uv: tuple[float, float] | None = None
        self._zooming_underlay: bool = False
        self._zoom_debounce_timer = QTimer(self)
        self._zoom_debounce_timer.setSingleShot(True)
        self._zoom_debounce_timer.setInterval(75)
        self._zoom_debounce_timer.timeout.connect(self._finish_zoom_rebuild)
        self._box_start_px: QPointF | None = None
        self._box_cur_px: QPointF | None = None
        self._active_snap: SnapResult | None = None
        self._selected_items: set[tuple[str, str]] = set()
        self._candidate_proposal: Any | None = None
        self._wall_load_preview: Any | None = None
        self._light_theme: bool = False
        self._dark_theme: bool = True
        self._last_draw_tool: DrawToolKind = DrawToolKind.BEAM

    # ------------------------------------------------------------------
    # Data & Camera API
    # ------------------------------------------------------------------
    def apply_theme(self, light: bool) -> None:
        self._light_theme = bool(light)
        self._dark_theme = not self._light_theme
        self.invalidate_underlay_cache()
        self.invalidate_projection_cache()
        self.update()

    def set_show_supports(self, show: bool) -> None:
        val = bool(show)
        if self.show_supports != val:
            self.show_supports = val
            self.invalidate_projection_cache()
            self.update()

    def set_theme_dark(self, dark: bool) -> None:
        self.apply_theme(not bool(dark))

    def set_last_draw_tool(self, tool: DrawToolKind | str) -> None:
        resolved = DrawToolKind(tool)
        if resolved != DrawToolKind.SELECT:
            self._last_draw_tool = resolved
            self.state_machine.last_command = resolved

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
        self.invalidate_projection_cache()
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
            gxs = list(self._projection.grid_xs) if self.show_inferred_grids else []
            gys = list(self._projection.grid_ys) if self.show_inferred_grids else []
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
        self._underlay_cache_view = None

    def invalidate_projection_cache(self) -> None:
        self._projection_cache = None
        self._projection_cache_key = None
        self._projection_cache_view = None

    def _finish_zoom_rebuild(self) -> None:
        self._zooming_underlay = False
        self.invalidate_underlay_cache()
        self.invalidate_projection_cache()
        self.update()

    def set_selected_items(self, items: list[tuple[str, str]]) -> None:
        self._selected_items = {(t, oid) for t, oid in items if oid}
        self.update()

    def set_candidate_proposal(self, proposal: Any | None) -> None:
        self._candidate_proposal = proposal
        self.update()

    def set_wall_load_preview(self, plan: Any | None) -> None:
        self._wall_load_preview = plan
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
            for a in getattr(self._projection, "areas", []):
                for pt in getattr(a, "polygon_uv", ()):
                    xs.append(pt[0])
                    ys.append(pt[1])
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
        self._px_per_m = max(0.05, min(500.0, 0.72 * min(w / span_u, h / span_v)))
        self.invalidate_underlay_cache()
        self.update()


__all__ = [
    "Layout2DCanvas",
    "_ROLE_COLORS",
    "_SNAP_SYMBOLS",
    "_dist_point_to_seg",
    "_member_label_angle_deg",
    "_point_in_poly",
    "_seg_intersects_box",
]
