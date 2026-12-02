"""Custom arbitrary-angle line grids, circular arc/polar grids, and 2D intersection math."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

_SPAN_REPEAT_MUL_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*[*×]\s*([+-]?\d+(?:\.\d+)?)\s*$")
_SPAN_REPEAT_AT_RE = re.compile(r"^\s*(\d+)\s*@\s*([+-]?\d+(?:\.\d+)?)\s*$")


def _is_int_like(val: float) -> bool:
    return abs(val - round(val)) < 1e-9


def parse_span_expression(text: str, *, allow_non_positive: bool = False) -> list[float]:
    """Parse span/spacing shorthand such as ``10.5*20``, ``20@10.5``, or ``6.0*3, 8.4``."""
    raw = (text or "").replace("，", ",").replace("；", ",").replace(";", ",").strip()
    if not raw:
        return []
    tokens = [tok.strip() for tok in re.split(r"[,]+", raw) if tok.strip()]
    out: list[float] = []
    for tok in tokens:
        # Support space-separated plain numbers if user omitted commas
        if "*" not in tok and "×" not in tok and "@" not in tok and any(ch.isspace() for ch in tok):
            for sub in tok.split():
                val = float(sub)
                if not allow_non_positive and val <= 0.0:
                    raise ValueError(f"跨度/层高必须大于 0（收到 '{sub}'）。")
                out.append(val)
            continue

        if m := _SPAN_REPEAT_AT_RE.match(tok):
            cnt = int(m.group(1))
            val = float(m.group(2))
            if cnt <= 0 or cnt > 500:
                raise ValueError(f"重复跨数须在 1~500 之间（收到 '{tok}'）。")
            if not allow_non_positive and val <= 0.0:
                raise ValueError(f"跨度/层高必须大于 0（收到 '{tok}'）。")
            out.extend([val] * cnt)
            continue

        if m := _SPAN_REPEAT_MUL_RE.match(tok):
            raw_a, raw_b = m.group(1), m.group(2)
            a, b = float(raw_a), float(raw_b)
            # Prefer PKPM/YJK "span*count" (e.g. 10.5*20, 6.0*3, 6*4); treat left as
            # count when only the right token has a decimal point (e.g. 2*6.0, 20*10.5).
            if ("." in raw_b) and ("." not in raw_a) and _is_int_like(a) and 1 <= int(round(a)) <= 500:
                cnt, val = int(round(a)), b
            elif _is_int_like(b) and 1 <= int(round(b)) <= 500:
                val, cnt = a, int(round(b))
            elif _is_int_like(a) and 1 <= int(round(a)) <= 500:
                cnt, val = int(round(a)), b
            else:
                raise ValueError(f"无法解析重复跨格式 '{tok}'，请使用如 '10.5*20' 或 '20@10.5'。")
            if not allow_non_positive and val <= 0.0:
                raise ValueError(f"跨度/层高必须大于 0（收到 '{tok}'）。")
            out.extend([val] * cnt)
            continue

        val = float(tok)
        if not allow_non_positive and val <= 0.0:
            raise ValueError(f"跨度/层高必须大于 0（收到 '{tok}'）。")
        out.append(val)
    return out


@dataclass(frozen=True)
class CustomGridLine:
    """Arbitrary-angle 2D axis grid line segment on a working plane."""

    id: str
    label: str
    p1_uv: tuple[float, float]
    p2_uv: tuple[float, float]


@dataclass(frozen=True)
class CustomGridArc:
    """Circular arc or full-ring 2D axis grid on a working plane.

    ``sweep_deg > 0`` denotes counter-clockwise (CCW) sweep; ``sweep_deg < 0``
    denotes clockwise (CW) sweep. ``abs(sweep_deg) >= 360.0`` represents a full ring.
    """

    id: str
    label: str
    center_uv: tuple[float, float]
    radius_m: float
    start_deg: float
    sweep_deg: float


def _angle_on_arc(
    angle_deg: float,
    start_deg: float,
    sweep_deg: float,
    *,
    tol_deg: float = 1e-4,
) -> bool:
    """Return True if ``angle_deg`` lies within the swept arc ``[start_deg, start_deg + sweep_deg]``."""
    if abs(sweep_deg) >= 360.0 - 1e-5:
        return True
    if sweep_deg >= 0.0:
        delta = (angle_deg - start_deg) % 360.0
        return delta <= sweep_deg + tol_deg or (360.0 - delta) <= tol_deg
    delta = (start_deg - angle_deg) % 360.0
    return delta <= (-sweep_deg) + tol_deg or (360.0 - delta) <= tol_deg


def circumcircle_from_3_points(
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
) -> tuple[tuple[float, float], float, float, float] | None:
    """Compute ``(center_uv, radius_m, start_deg, sweep_deg)`` from 3 points ``p1 -> p2 -> p3``.

    Sweeping from ``start_deg`` by ``sweep_deg`` starts at ``p1``, passes strictly
    through ``p2``, and ends at ``p3``. Returns ``None`` if collinear or degenerate.
    """
    x1, y1 = float(p1[0]), float(p1[1])
    x2, y2 = float(p2[0]), float(p2[1])
    x3, y3 = float(p3[0]), float(p3[1])

    dx2, dy2 = x2 - x1, y2 - y1
    dx3, dy3 = x3 - x1, y3 - y1
    l12 = math.hypot(dx2, dy2)
    l13 = math.hypot(dx3, dy3)
    l23 = math.hypot(x3 - x2, y3 - y2)
    if min(l12, l13, l23) <= 1e-6:
        return None

    cross = dx2 * dy3 - dy2 * dx3
    if abs(cross) <= 1e-6 * l12 * l13:
        return None

    d = 2.0 * cross
    s2 = dx2 * dx2 + dy2 * dy2
    s3 = dx3 * dx3 + dy3 * dy3
    cx = x1 + (dy3 * s2 - dy2 * s3) / d
    cy = y1 + (dx2 * s3 - dx3 * s2) / d
    radius = math.hypot(x1 - cx, y1 - cy)
    if not math.isfinite(radius) or radius <= 1e-6:
        return None

    a1 = math.degrees(math.atan2(y1 - cy, x1 - cx))
    a3 = math.degrees(math.atan2(y3 - cy, x3 - cx))
    if cross > 0.0:
        sweep = (a3 - a1) % 360.0
        if sweep <= 1e-9:
            sweep = 360.0
    else:
        sweep = ((a3 - a1) % 360.0) - 360.0
        if sweep >= -1e-9:
            sweep = -360.0

    return ((cx, cy), radius, a1, sweep)


def sample_arc_points(
    center_uv: tuple[float, float],
    radius_m: float,
    start_deg: float,
    sweep_deg: float,
    *,
    segments: int | None = None,
    max_seg_angle_deg: float = 10.0,
) -> list[tuple[float, float]]:
    """Discretize a circular arc into ``segments + 1`` points (minimum 4 segments)."""
    r = float(radius_m)
    if r <= 0.0:
        raise ValueError("Arc radius_m must be > 0.")
    if segments is None:
        step = max(0.5, float(max_seg_angle_deg))
        n_seg = max(4, int(math.ceil(abs(float(sweep_deg)) / step)))
    else:
        n_seg = max(4, int(segments))

    cx, cy = float(center_uv[0]), float(center_uv[1])
    pts: list[tuple[float, float]] = []
    for i in range(n_seg + 1):
        ang = math.radians(float(start_deg) + float(sweep_deg) * (i / n_seg))
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


def _dedupe_points(pts: Sequence[tuple[float, float]], tol: float = 1e-6) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for px, py in pts:
        if not any(math.hypot(px - qx, py - qy) <= tol for qx, qy in out):
            out.append((px, py))
    return out


def intersect_line_and_line(
    a1: tuple[float, float],
    a2: tuple[float, float],
    b1: tuple[float, float],
    b2: tuple[float, float],
    *,
    tol: float = 1e-9,
) -> list[tuple[float, float]]:
    """Return intersection point(s) between finite 2D line segments ``a1-a2`` and ``b1-b2``."""
    ax1, ay1 = float(a1[0]), float(a1[1])
    ax2, ay2 = float(a2[0]), float(a2[1])
    bx1, by1 = float(b1[0]), float(b1[1])
    bx2, by2 = float(b2[0]), float(b2[1])

    if max(ax1, ax2) < min(bx1, bx2) - tol or max(bx1, bx2) < min(ax1, ax2) - tol:
        return []
    if max(ay1, ay2) < min(by1, by2) - tol or max(by1, by2) < min(ay1, ay2) - tol:
        return []

    adx, ady = ax2 - ax1, ay2 - ay1
    bdx, bdy = bx2 - bx1, by2 - by1
    denom = adx * bdy - ady * bdx
    if abs(denom) <= tol:
        return []

    cdx, cdy = bx1 - ax1, by1 - ay1
    t = (cdx * bdy - cdy * bdx) / denom
    u = (cdx * ady - cdy * adx) / denom
    if -1e-7 <= t <= 1.0 + 1e-7 and -1e-7 <= u <= 1.0 + 1e-7:
        tc = max(0.0, min(1.0, t))
        return [(ax1 + tc * adx, ay1 + tc * ady)]
    return []


def intersect_line_and_arc(
    p1: tuple[float, float],
    p2: tuple[float, float],
    center_uv: tuple[float, float],
    radius_m: float,
    start_deg: float = 0.0,
    sweep_deg: float = 360.0,
    *,
    tol: float = 1e-7,
) -> list[tuple[float, float]]:
    """Return intersection points between finite segment ``p1-p2`` and circular arc."""
    r = float(radius_m)
    if r <= 0.0:
        return []
    x1, y1 = float(p1[0]), float(p1[1])
    x2, y2 = float(p2[0]), float(p2[1])
    cx, cy = float(center_uv[0]), float(center_uv[1])

    dx, dy = x2 - x1, y2 - y1
    a = dx * dx + dy * dy
    if a <= 1e-18:
        return []
    fx, fy = x1 - cx, y1 - cy
    b = 2.0 * (fx * dx + fy * dy)
    c = fx * fx + fy * fy - r * r
    disc = b * b - 4.0 * a * c
    if disc < -1e-7 * a * max(1.0, r):
        return []
    sqrt_d = math.sqrt(max(0.0, disc))

    hits: list[tuple[float, float]] = []
    for t in ((-b - sqrt_d) / (2.0 * a), (-b + sqrt_d) / (2.0 * a)):
        if -tol <= t <= 1.0 + tol:
            tc = max(0.0, min(1.0, t))
            ix, iy = x1 + tc * dx, y1 + tc * dy
            ang = math.degrees(math.atan2(iy - cy, ix - cx))
            if _angle_on_arc(ang, start_deg, sweep_deg):
                hits.append((ix, iy))
    return _dedupe_points(hits)


def intersect_arc_and_arc(
    c1: tuple[float, float],
    r1: float,
    start1_deg: float,
    sweep1_deg: float,
    c2: tuple[float, float],
    r2: float,
    start2_deg: float,
    sweep2_deg: float,
    *,
    tol: float = 1e-7,
) -> list[tuple[float, float]]:
    """Return intersection points between two finite circular arcs."""
    rad1, rad2 = float(r1), float(r2)
    if rad1 <= 0.0 or rad2 <= 0.0:
        return []
    c1x, c1y = float(c1[0]), float(c1[1])
    c2x, c2y = float(c2[0]), float(c2[1])
    d = math.hypot(c2x - c1x, c2y - c1y)
    if d <= 1e-9:
        return []
    if d > rad1 + rad2 + tol or d < abs(rad1 - rad2) - tol:
        return []

    a = (rad1 * rad1 - rad2 * rad2 + d * d) / (2.0 * d)
    h_sq = rad1 * rad1 - a * a
    if h_sq < -1e-7 * max(1.0, rad1 * rad1):
        return []
    h = math.sqrt(max(0.0, h_sq))

    ux, uy = (c2x - c1x) / d, (c2y - c1y) / d
    px, py = c1x + a * ux, c1y + a * uy
    cands = [(px + h * (-uy), py + h * ux), (px - h * (-uy), py - h * ux)]

    hits: list[tuple[float, float]] = []
    for ix, iy in cands:
        ang1 = math.degrees(math.atan2(iy - c1y, ix - c1x))
        ang2 = math.degrees(math.atan2(iy - c2y, ix - c2x))
        if _angle_on_arc(ang1, start1_deg, sweep1_deg) and _angle_on_arc(ang2, start2_deg, sweep2_deg):
            hits.append((ix, iy))
    return _dedupe_points(hits)


@dataclass
class CustomGridStore:
    """In-memory and JSON-sidecar store for custom line, arc, and polar axis grids."""

    lines: list[CustomGridLine] = field(default_factory=list)
    arcs: list[CustomGridArc] = field(default_factory=list)

    def _next_id(self, prefix: str, existing: set[str]) -> str:
        idx = 1
        while f"{prefix}{idx}" in existing:
            idx += 1
        return f"{prefix}{idx}"

    def add_line(
        self,
        p1_uv: tuple[float, float],
        p2_uv: tuple[float, float],
        label: str | None = None,
    ) -> CustomGridLine:
        x1, y1 = float(p1_uv[0]), float(p1_uv[1])
        x2, y2 = float(p2_uv[0]), float(p2_uv[1])
        if math.hypot(x2 - x1, y2 - y1) <= 1e-4:
            raise ValueError("Custom grid line endpoints must be distinct.")
        existing = {ln.id for ln in self.lines}
        gid = self._next_id("GL", existing)
        lbl = (label or "").strip() or f"G{len(self.lines) + 1}"
        item = CustomGridLine(id=gid, label=lbl, p1_uv=(x1, y1), p2_uv=(x2, y2))
        self.lines.append(item)
        return item

    def add_arc(
        self,
        center_uv: tuple[float, float],
        radius_m: float,
        start_deg: float,
        sweep_deg: float,
        label: str | None = None,
    ) -> CustomGridArc:
        r = float(radius_m)
        sw = float(sweep_deg)
        if r <= 1e-4:
            raise ValueError("Custom grid arc radius_m must be > 0.")
        if abs(sw) <= 1e-4:
            raise ValueError("Custom grid arc sweep_deg must be non-zero.")
        existing = {a.id for a in self.arcs}
        gid = self._next_id("GA", existing)
        lbl = (label or "").strip() or f"R{len(self.arcs) + 1}"
        item = CustomGridArc(
            id=gid,
            label=lbl,
            center_uv=(float(center_uv[0]), float(center_uv[1])),
            radius_m=r,
            start_deg=float(start_deg),
            sweep_deg=sw,
        )
        self.arcs.append(item)
        return item

    def add_arc_3pt(
        self,
        p1_uv: tuple[float, float],
        p2_uv: tuple[float, float],
        p3_uv: tuple[float, float],
        label: str | None = None,
    ) -> CustomGridArc:
        parsed = circumcircle_from_3_points(p1_uv, p2_uv, p3_uv)
        if parsed is None:
            raise ValueError("Three points are collinear or degenerate; cannot construct arc grid.")
        center_uv, radius_m, start_deg, sweep_deg = parsed
        return self.add_arc(center_uv, radius_m, start_deg, sweep_deg, label=label)

    def generate_polar_grids(
        self,
        center_uv: tuple[float, float],
        radii_m: Sequence[float],
        angles_deg: Sequence[float],
    ) -> tuple[list[CustomGridArc], list[CustomGridLine]]:
        """Generate concentric circular ring grids and radial axis lines around ``center_uv``."""
        cx, cy = float(center_uv[0]), float(center_uv[1])
        pos_radii = [float(r) for r in radii_m if float(r) > 1e-4]
        created_arcs: list[CustomGridArc] = []
        created_lines: list[CustomGridLine] = []

        for r in pos_radii:
            created_arcs.append(self.add_arc((cx, cy), r, 0.0, 360.0, label=f"C{len(self.arcs) + 1}"))

        outer_r = (max(pos_radii) * 1.1) if pos_radii else 10.0
        for ang in angles_deg:
            a_deg = float(ang)
            rad = math.radians(a_deg)
            p_end = (cx + outer_r * math.cos(rad), cy + outer_r * math.sin(rad))
            created_lines.append(self.add_line((cx, cy), p_end, label=f"{a_deg:g}°"))
        return created_arcs, created_lines

    def generate_orthogonal_grids(
        self,
        x_spans: Sequence[float],
        y_spans: Sequence[float],
        *,
        origin_xy: tuple[float, float] = (0.0, 0.0),
        ext_m: float = 2.0,
    ) -> tuple[list[CustomGridLine], list[CustomGridLine]]:
        """Generate pure construction X/Y orthogonal axis grid lines without frame members."""
        if not x_spans or not y_spans:
            raise ValueError("x_spans and y_spans must be non-empty.")
        xs = [float(origin_xy[0])]
        for dx in x_spans:
            xs.append(round(xs[-1] + float(dx), 4))
        ys = [float(origin_xy[1])]
        for dy in y_spans:
            ys.append(round(ys[-1] + float(dy), 4))
        x_lo, x_hi = xs[0] - ext_m, xs[-1] + ext_m
        y_lo, y_hi = ys[0] - ext_m, ys[-1] + ext_m

        letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
        created_x: list[CustomGridLine] = []
        created_y: list[CustomGridLine] = []
        for idx, x in enumerate(xs):
            created_x.append(self.add_line((x, y_lo), (x, y_hi), label=str(idx + 1)))
        for idx, y in enumerate(ys):
            lbl = letters[idx] if idx < len(letters) else f"Y{idx + 1}"
            created_y.append(self.add_line((x_lo, y), (x_hi, y), label=lbl))
        return created_x, created_y

    def remove_grid(self, grid_id: str) -> bool:
        n_before = len(self.lines) + len(self.arcs)
        self.lines = [ln for ln in self.lines if ln.id != grid_id]
        self.arcs = [a for a in self.arcs if a.id != grid_id]
        return (len(self.lines) + len(self.arcs)) < n_before

    def clear(self) -> None:
        self.lines.clear()
        self.arcs.clear()

    def snap_segments_and_intersections(
        self,
    ) -> tuple[list[tuple[tuple[float, float], tuple[float, float]]], list[tuple[float, float]]]:
        """Return discretized grid segments and all true custom-grid intersection points."""
        segments: list[tuple[tuple[float, float], tuple[float, float]]] = []
        for ln in self.lines:
            segments.append((ln.p1_uv, ln.p2_uv))
        for arc in self.arcs:
            pts = sample_arc_points(arc.center_uv, arc.radius_m, arc.start_deg, arc.sweep_deg)
            for idx in range(len(pts) - 1):
                segments.append((pts[idx], pts[idx + 1]))

        intersections: list[tuple[float, float]] = []
        for i in range(len(self.lines)):
            la = self.lines[i]
            for j in range(i + 1, len(self.lines)):
                lb = self.lines[j]
                intersections.extend(intersect_line_and_line(la.p1_uv, la.p2_uv, lb.p1_uv, lb.p2_uv))
            for arc in self.arcs:
                intersections.extend(
                    intersect_line_and_arc(
                        la.p1_uv,
                        la.p2_uv,
                        arc.center_uv,
                        arc.radius_m,
                        arc.start_deg,
                        arc.sweep_deg,
                    )
                )

        for i in range(len(self.arcs)):
            aa = self.arcs[i]
            for j in range(i + 1, len(self.arcs)):
                ab = self.arcs[j]
                intersections.extend(
                    intersect_arc_and_arc(
                        aa.center_uv,
                        aa.radius_m,
                        aa.start_deg,
                        aa.sweep_deg,
                        ab.center_uv,
                        ab.radius_m,
                        ab.start_deg,
                        ab.sweep_deg,
                    )
                )

        return segments, _dedupe_points(intersections, tol=1e-5)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "lines": [
                {
                    "id": ln.id,
                    "label": ln.label,
                    "p1_uv": [ln.p1_uv[0], ln.p1_uv[1]],
                    "p2_uv": [ln.p2_uv[0], ln.p2_uv[1]],
                }
                for ln in self.lines
            ],
            "arcs": [
                {
                    "id": a.id,
                    "label": a.label,
                    "center_uv": [a.center_uv[0], a.center_uv[1]],
                    "radius_m": a.radius_m,
                    "start_deg": a.start_deg,
                    "sweep_deg": a.sweep_deg,
                }
                for a in self.arcs
            ],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CustomGridStore:
        lines: list[CustomGridLine] = []
        for row in data.get("lines", []) or []:
            p1 = row["p1_uv"]
            p2 = row["p2_uv"]
            lines.append(
                CustomGridLine(
                    id=str(row["id"]),
                    label=str(row.get("label", row["id"])),
                    p1_uv=(float(p1[0]), float(p1[1])),
                    p2_uv=(float(p2[0]), float(p2[1])),
                )
            )
        arcs: list[CustomGridArc] = []
        for row in data.get("arcs", []) or []:
            c = row["center_uv"]
            arcs.append(
                CustomGridArc(
                    id=str(row["id"]),
                    label=str(row.get("label", row["id"])),
                    center_uv=(float(c[0]), float(c[1])),
                    radius_m=float(row["radius_m"]),
                    start_deg=float(row["start_deg"]),
                    sweep_deg=float(row["sweep_deg"]),
                )
            )
        return cls(lines=lines, arcs=arcs)

    def save_sidecar(self, usm_path: Path | str) -> Path:
        sidecar = Path(f"{usm_path}.grids.json")
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        return sidecar

    @classmethod
    def load_sidecar(cls, usm_path: Path | str) -> CustomGridStore:
        sidecar = Path(f"{usm_path}.grids.json")
        if not sidecar.exists():
            return cls()
        data = json.loads(sidecar.read_text(encoding="utf-8"))
        return cls.from_dict(data)


__all__ = [
    "CustomGridArc",
    "CustomGridLine",
    "CustomGridStore",
    "circumcircle_from_3_points",
    "intersect_arc_and_arc",
    "intersect_line_and_arc",
    "intersect_line_and_line",
    "parse_span_expression",
    "sample_arc_points",
]
