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


@dataclass
class DrawPreview:
    """Transient rubber-band overlay rendered on top of the 2D canvas."""

    segments: list[tuple[tuple[float, float], tuple[float, float]]] = field(default_factory=list)
    polygons: list[list[tuple[float, float]]] = field(default_factory=list)
    rect: tuple[tuple[float, float], tuple[float, float]] | None = None
    dimension_label: str = ""


class DrawToolStateMachine:
    """Multi-click state machine for 2D drawing and CAD modify commands."""

    def __init__(self) -> None:
        self.tool: DrawToolKind = DrawToolKind.SELECT
        self.last_command: DrawToolKind = DrawToolKind.BEAM
        self.ortho_enabled: bool = False
        self.points: list[tuple[float, float]] = []
        self.source_member_id: str | None = None
        self.cursor_uv: tuple[float, float] = (0.0, 0.0)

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
            DrawToolKind.MOVE,
            DrawToolKind.COPY,
            DrawToolKind.MIRROR,
        ):
            preview.segments.append((p0, cur))
            preview.dimension_label = dim
        elif self.tool == DrawToolKind.OPENING:
            preview.rect = (self.points[0], cur)
            w = abs(cur[0] - self.points[0][0])
            h = abs(cur[1] - self.points[0][1])
            preview.dimension_label = f"{w:.2f} × {h:.2f} m"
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
    "parse_cad_coordinate",
]
