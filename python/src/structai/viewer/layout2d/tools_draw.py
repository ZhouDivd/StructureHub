"""Interactive CAD drawing state machine, ortho constraint (F8), and dynamic coordinate input."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from enum import Enum


class DrawToolKind(str, Enum):
    """Active 2D semantic modeling / CAD modify tool."""

    SELECT = "select"
    COLUMN = "column"
    BEAM = "beam"
    SECONDARY_BEAM = "secondary_beam"
    WALL = "wall"
    SLAB = "slab"
    OPENING = "opening"
    BRACE = "brace"
    SUPPORT = "support"
    GRID_LINE = "grid_line"
    GRID_ARC = "grid_arc"
    ARC_BEAM = "arc_beam"
    ARC_WALL = "arc_wall"
    BAY_INFILL = "bay_infill"
    MOVE = "move"
    COPY = "copy"
    MIRROR = "mirror"
    OFFSET = "offset"
    EXTEND = "extend"
    TRIM = "trim"
    MATCH_PROP = "match_prop"


_REL_CART_RE = re.compile(r"^@\s*([+-]?\d+(?:\.\d+)?)\s*[,，\s]\s*([+-]?\d+(?:\.\d+)?)$")
_POLAR_RE = re.compile(r"^@?\s*([+-]?\d+(?:\.\d+)?)\s*<\s*([+-]?\d+(?:\.\d+)?)$")
_ABS_CART_RE = re.compile(r"^([+-]?\d+(?:\.\d+)?)\s*[,，\s]\s*([+-]?\d+(?:\.\d+)?)$")


def parse_cad_coordinate(
    text: str,
    base_uv: tuple[float, float] | None = None,
) -> tuple[float, float]:
    """Parse CAD coordinate input: ``@dx,dy``, ``len<angle_deg``, or ``x,y``."""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Empty coordinate input.")
    if m := _REL_CART_RE.match(raw):
        bx, by = base_uv if base_uv is not None else (0.0, 0.0)
        return (bx + float(m.group(1)), by + float(m.group(2)))
    if m := _POLAR_RE.match(raw):
        length = float(m.group(1))
        ang_rad = math.radians(float(m.group(2)))
        bx, by = base_uv if base_uv is not None else (0.0, 0.0)
        return (bx + length * math.cos(ang_rad), by + length * math.sin(ang_rad))
    if m := _ABS_CART_RE.match(raw):
        return (float(m.group(1)), float(m.group(2)))
    raise ValueError(f"Unrecognized coordinate '{raw}'. Use 'x,y', '@dx,dy', or 'len<angle'.")


def apply_ortho_constraint(
    base_uv: tuple[float, float],
    cursor_uv: tuple[float, float],
) -> tuple[float, float]:
    """Lock ``cursor_uv`` horizontally or vertically relative to ``base_uv`` (F8 Ortho)."""
    dx = cursor_uv[0] - base_uv[0]
    dy = cursor_uv[1] - base_uv[1]
    if abs(dx) >= abs(dy):
        return (cursor_uv[0], base_uv[1])
    return (base_uv[0], cursor_uv[1])


def circumcircle_3pt(
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
) -> tuple[tuple[float, float], float, float, float] | None:
    """Compute circle arc ``(center_uv, radius_m, start_deg, sweep_deg)`` through 3 points.

    Positive ``sweep_deg`` indicates counter-clockwise sweep from ``p1`` through ``p2`` to ``p3``;
    negative ``sweep_deg`` indicates clockwise sweep. Returns ``None`` when points are
    coincident, collinear, or numerically degenerate.
    """
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    ax, ay = x2 - x1, y2 - y1
    bx, by = x3 - x1, y3 - y1
    cx, cy = x3 - x2, y3 - y2
    a2 = ax * ax + ay * ay
    b2 = bx * bx + by * by
    c2 = cx * cx + cy * cy
    if a2 < 1e-12 or b2 < 1e-12 or c2 < 1e-12:
        return None

    d = 2.0 * (ax * by - ay * bx)
    if abs(d) <= 1e-8 * math.sqrt(a2 * b2) or abs(d) <= 1e-12:
        return None

    ux = (by * a2 - ay * b2) / d
    uy = (ax * b2 - bx * a2) / d
    radius = math.hypot(ux, uy)
    if not math.isfinite(radius) or radius <= 1e-6 or radius > 1e5:
        return None

    center = (x1 + ux, y1 + uy)
    start_deg = math.degrees(math.atan2(y1 - center[1], x1 - center[0]))
    end_deg = math.degrees(math.atan2(y3 - center[1], x3 - center[0]))
    ccw_span = (end_deg - start_deg) % 360.0
    if d > 0.0:
        sweep_deg = ccw_span if ccw_span > 1e-9 else 360.0
    else:
        cw_span = ccw_span - 360.0
        sweep_deg = cw_span if cw_span < -1e-9 else -360.0
    return (center, radius, start_deg, sweep_deg)


@dataclass
class DrawPreview:
    """Transient rubber-band overlay rendered on top of the 2D canvas."""

    segments: list[tuple[tuple[float, float], tuple[float, float]]] = field(default_factory=list)
    polygons: list[list[tuple[float, float]]] = field(default_factory=list)
    rect: tuple[tuple[float, float], tuple[float, float]] | None = None
    arcs: list[tuple[tuple[float, float], float, float, float]] = field(default_factory=list)
    centers: list[tuple[float, float]] = field(default_factory=list)
    dimension_label: str = ""


_NON_ORTHO_TOOLS = frozenset(
    {
        DrawToolKind.GRID_ARC,
        DrawToolKind.ARC_BEAM,
        DrawToolKind.ARC_WALL,
        DrawToolKind.BAY_INFILL,
    }
)
_ARC_TOOLS = frozenset(
    {
        DrawToolKind.GRID_ARC,
        DrawToolKind.ARC_BEAM,
        DrawToolKind.ARC_WALL,
    }
)


class DrawToolStateMachine:
    """Multi-click state machine for 2D drawing and CAD modify commands."""

    def __init__(self) -> None:
        self.tool: DrawToolKind = DrawToolKind.SELECT
        self.last_command: DrawToolKind = DrawToolKind.BEAM
        self.ortho_enabled: bool = False
        self.points: list[tuple[float, float]] = []
        self.source_member_id: str | None = None
        self.cursor_uv: tuple[float, float] = (0.0, 0.0)
        self.infill_divisions: int = 3
        self.infill_along_short: bool = True

    def set_tool(self, tool: DrawToolKind | str) -> None:
        resolved = DrawToolKind(tool)
        if resolved != DrawToolKind.SELECT:
            self.last_command = resolved
        self.tool = resolved
        self.points.clear()
        self.source_member_id = None

    def cancel(self) -> None:
        self.points.clear()
        self.source_member_id = None
        self.tool = DrawToolKind.SELECT

    def repeat_last(self) -> DrawToolKind:
        self.set_tool(self.last_command)
        return self.tool

    def effective_point(self, raw_uv: tuple[float, float]) -> tuple[float, float]:
        if self.tool in _NON_ORTHO_TOOLS:
            return raw_uv
        if self.ortho_enabled and self.points:
            return apply_ortho_constraint(self.points[-1], raw_uv)
        return raw_uv

    def build_preview(self) -> DrawPreview:
        preview = DrawPreview()
        if not self.points:
            return preview
        cur = self.effective_point(self.cursor_uv)
        p0 = self.points[-1]
        dx = cur[0] - p0[0]
        dy = cur[1] - p0[1]
        dist = math.hypot(dx, dy)
        ang = math.degrees(math.atan2(dy, dx)) if dist > 1e-9 else 0.0
        dim = f"L={dist:.3f} m  ∠{ang:.1f}°"

        if self.tool in (
            DrawToolKind.BEAM,
            DrawToolKind.SECONDARY_BEAM,
            DrawToolKind.WALL,
            DrawToolKind.BRACE,
            DrawToolKind.GRID_LINE,
            DrawToolKind.MOVE,
            DrawToolKind.COPY,
            DrawToolKind.MIRROR,
        ):
            preview.segments.append((p0, cur))
            preview.dimension_label = dim
        elif self.tool in _ARC_TOOLS:
            if len(self.points) == 1:
                preview.segments.append((p0, cur))
                preview.dimension_label = f"第2点: 弧上经过点 (L={dist:.3f} m)"
            else:
                arc_res = circumcircle_3pt(self.points[0], self.points[1], cur)
                if arc_res is not None:
                    center, radius, start_deg, sweep_deg = arc_res
                    preview.arcs.append((center, radius, start_deg, sweep_deg))
                    preview.centers.append(center)
                    preview.dimension_label = f"R={radius:.3f} m  Δθ={abs(sweep_deg):.1f}°"
                else:
                    chord_len = math.hypot(cur[0] - self.points[0][0], cur[1] - self.points[0][1])
                    preview.segments.append((self.points[0], cur))
                    preview.dimension_label = f"L={chord_len:.3f} m"
        elif self.tool == DrawToolKind.OPENING:
            preview.rect = (self.points[0], cur)
            w = abs(cur[0] - self.points[0][0])
            h = abs(cur[1] - self.points[0][1])
            preview.dimension_label = f"{w:.2f} × {h:.2f} m"
        elif self.tool == DrawToolKind.BAY_INFILL:
            pa = self.points[0]
            preview.rect = (pa, cur)
            u_min, u_max = min(pa[0], cur[0]), max(pa[0], cur[0])
            v_min, v_max = min(pa[1], cur[1]), max(pa[1], cur[1])
            w = u_max - u_min
            h = v_max - v_min
            n_div = max(2, int(self.infill_divisions))
            if w > 1e-6 and h > 1e-6:
                divide_u = (w >= h) if self.infill_along_short else (w < h)
                for k in range(1, n_div):
                    t = k / n_div
                    if divide_u:
                        uk = u_min + t * w
                        preview.segments.append(((uk, v_min), (uk, v_max)))
                    else:
                        vk = v_min + t * h
                        preview.segments.append(((u_min, vk), (u_max, vk)))
            preview.dimension_label = f"{w:.2f} × {h:.2f} m ({n_div} 等分次梁)"
        elif self.tool == DrawToolKind.SLAB:
            pts = list(self.points)
            for i in range(len(pts) - 1):
                preview.segments.append((pts[i], pts[i + 1]))
            preview.segments.append((pts[-1], cur))
            if len(pts) >= 2:
                preview.segments.append((cur, pts[0]))
            preview.dimension_label = f"{dim} ({len(pts)} pts, 右键/Enter闭合)"
        return preview


__all__ = [
    "DrawPreview",
    "DrawToolKind",
    "DrawToolStateMachine",
    "apply_ortho_constraint",
    "circumcircle_3pt",
    "parse_cad_coordinate",
]
