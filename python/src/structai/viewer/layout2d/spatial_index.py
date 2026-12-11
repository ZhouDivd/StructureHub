"""Shared 2D spatial snap index across underlay vectors, USM working-plane entities, and grids."""

from __future__ import annotations

import bisect
import math
from collections import defaultdict
from dataclasses import dataclass
from enum import Flag, auto
from typing import Any, Literal, Sequence

import numpy as np

from structai.usm import UsmModel
from structai.viewer.layout2d.grids import (
    _angle_on_arc,
    intersect_arc_and_arc,
    intersect_line_and_arc,
    intersect_line_and_line,
    sample_arc_points,
)
from structai.viewer.layout2d.underlay import UnderlayDocument


class SnapMode(Flag):
    """Supported CAD/engineering object snap modes."""

    NONE = 0
    ENDPOINT = auto()
    MIDPOINT = auto()
    INTERSECTION = auto()
    PERPENDICULAR = auto()
    NEAREST = auto()
    GRID_INTERSECTION = auto()
    ALL = ENDPOINT | MIDPOINT | INTERSECTION | PERPENDICULAR | NEAREST | GRID_INTERSECTION


_MODE_PRIORITY: dict[SnapMode, int] = {
    SnapMode.ENDPOINT: 0,
    SnapMode.GRID_INTERSECTION: 1,
    SnapMode.INTERSECTION: 2,
    SnapMode.MIDPOINT: 3,
    SnapMode.PERPENDICULAR: 4,
    SnapMode.NEAREST: 5,
}


@dataclass(frozen=True)
class SnapResult:
    """Snapped 2D coordinate with source provenance and snap mode."""

    mode: SnapMode
    point: tuple[float, float]
    distance_m: float
    source: Literal["underlay", "usm", "grid"]
    ref_id: str = ""


def _segment_intersection(
    ax1: float,
    ay1: float,
    ax2: float,
    ay2: float,
    bx1: float,
    by1: float,
    bx2: float,
    by2: float,
    *,
    tol: float = 1e-9,
) -> tuple[float, float] | None:
    """Compute intersection of two closed 2D line segments ``A`` and ``B``, or ``None``."""
    if max(ax1, ax2) < min(bx1, bx2) - tol or max(bx1, bx2) < min(ax1, ax2) - tol:
        return None
    if max(ay1, ay2) < min(by1, by2) - tol or max(by1, by2) < min(ay1, ay2) - tol:
        return None
    adx = ax2 - ax1
    ady = ay2 - ay1
    bdx = bx2 - bx1
    bdy = by2 - by1
    denom = adx * bdy - ady * bdx
    if abs(denom) <= tol:
        return None
    cdx = bx1 - ax1
    cdy = by1 - ay1
    t = (cdx * bdy - cdy * bdx) / denom
    u = (cdx * ady - cdy * adx) / denom
    if -tol <= t <= 1.0 + tol and -tol <= u <= 1.0 + tol:
        t_clamped = max(0.0, min(1.0, t))
        return (ax1 + t_clamped * adx, ay1 + t_clamped * ady)
    return None


def _project_point_to_segment(
    px: float,
    py: float,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> tuple[float, float, float]:
    """Return ``(proj_x, proj_y, param_t)`` for orthogonal projection onto segment."""
    dx = x2 - x1
    dy = y2 - y1
    len_sq = dx * dx + dy * dy
    if len_sq <= 1e-18:
        return (x1, y1, 0.0)
    t = ((px - x1) * dx + (py - y1) * dy) / len_sq
    return (x1 + t * dx, y1 + t * dy, t)


class SpatialSnapIndex:
    """Uniform-grid spatial index sharing underlay vectors, USM geometry, and axis grids."""

    def __init__(self, *, cell_size_m: float = 2.0) -> None:
        self.cell_size_m = max(0.1, float(cell_size_m))
        self._segments = np.empty((0, 4), dtype=np.float64)
        self._seg_sources: list[Literal["underlay", "usm", "grid"]] = []
        self._seg_refs: list[str] = []
        self._point_coords = np.empty((0, 2), dtype=np.float64)
        self._point_sources: list[Literal["underlay", "usm", "grid"]] = []
        self._point_refs: list[str] = []
        self._grid_xs: list[float] = []
        self._grid_ys: list[float] = []
        self._grid_pt_coords = np.empty((0, 2), dtype=np.float64)
        self._grid_pt_refs: list[str] = []
        self._seg_cells: dict[tuple[int, int], list[int]] = defaultdict(list)
        self._long_seg_ids: list[int] = []
        self._pt_cells: dict[tuple[int, int], list[int]] = defaultdict(list)
        self._grid_pt_cells: dict[tuple[int, int], list[int]] = defaultdict(list)

    @property
    def segment_count(self) -> int:
        return int(len(self._segments))

    @property
    def point_count(self) -> int:
        return int(len(self._point_coords))

    def _cell(self, x: float, y: float) -> tuple[int, int]:
        inv = 1.0 / self.cell_size_m
        return (int(math.floor(x * inv)), int(math.floor(y * inv)))

    def rebuild(
        self,
        *,
        underlay: UnderlayDocument | None = None,
        usm_segments: np.ndarray
        | Sequence[tuple[tuple[float, float], tuple[float, float], str]]
        | None = None,
        usm_points: np.ndarray | Sequence[tuple[float, float, str]] | None = None,
        grid_xs: Sequence[float] | None = None,
        grid_ys: Sequence[float] | None = None,
        custom_line_grids: Sequence[Any] = (),
        custom_arc_grids: Sequence[Any] = (),
        projection: Any | None = None,
    ) -> None:
        """Rebuild the spatial index cleanly without mutating ``UsmModel`` or ``UnderlayDocument``."""
        self._seg_cells.clear()
        self._pt_cells.clear()
        self._grid_pt_cells.clear()
        self._long_seg_ids.clear()

        if projection is not None:
            if not custom_line_grids:
                custom_line_grids = getattr(projection, "custom_line_grids", ()) or ()
            if not custom_arc_grids:
                custom_arc_grids = getattr(projection, "custom_arc_grids", ()) or ()
            if grid_xs is None:
                grid_xs = getattr(projection, "grid_xs", ()) or ()
            if grid_ys is None:
                grid_ys = getattr(projection, "grid_ys", ()) or ()

        grid_xs = grid_xs or ()
        grid_ys = grid_ys or ()

        line_grids = list(custom_line_grids)
        arc_grids = list(custom_arc_grids)

        seg_chunks: list[np.ndarray] = []
        seg_sources: list[Literal["underlay", "usm", "grid"]] = []
        seg_refs: list[str] = []

        if underlay is not None:
            u_arr = underlay.visible_segments_array()
            if len(u_arr) > 0:
                seg_chunks.append(u_arr)
                u_layers = underlay.visible_segment_layers()
                seg_sources.extend(["underlay"] * len(u_arr))
                seg_refs.extend(u_layers)

        if usm_segments is not None:
            if isinstance(usm_segments, np.ndarray):
                arr_u = np.asarray(usm_segments, dtype=np.float64).reshape(-1, 4)
                if len(arr_u) > 0:
                    seg_chunks.append(arr_u)
                    seg_sources.extend(["usm"] * len(arr_u))
                    seg_refs.extend([""] * len(arr_u))
            else:
                items = list(usm_segments)
                if items:
                    arr_u = np.empty((len(items), 4), dtype=np.float64)
                    for idx, (p1, p2, ref) in enumerate(items):
                        arr_u[idx, 0] = p1[0]
                        arr_u[idx, 1] = p1[1]
                        arr_u[idx, 2] = p2[0]
                        arr_u[idx, 3] = p2[1]
                        seg_sources.append("usm")
                        seg_refs.append(ref)
                    seg_chunks.append(arr_u)

        grid_seg_rows: list[tuple[float, float, float, float, str]] = []
        for gl in line_grids:
            ref = str(getattr(gl, "label", "") or getattr(gl, "id", ""))
            p1, p2 = gl.p1_uv, gl.p2_uv
            grid_seg_rows.append((float(p1[0]), float(p1[1]), float(p2[0]), float(p2[1]), ref))
        for ga in arc_grids:
            ref = str(getattr(ga, "label", "") or getattr(ga, "id", ""))
            pts = sample_arc_points(ga.center_uv, ga.radius_m, ga.start_deg, ga.sweep_deg)
            for idx in range(len(pts) - 1):
                p1, p2 = pts[idx], pts[idx + 1]
                grid_seg_rows.append((p1[0], p1[1], p2[0], p2[1], ref))
        if grid_seg_rows:
            arr_g = np.empty((len(grid_seg_rows), 4), dtype=np.float64)
            for idx, (gx1, gy1, gx2, gy2, ref) in enumerate(grid_seg_rows):
                arr_g[idx, 0] = gx1
                arr_g[idx, 1] = gy1
                arr_g[idx, 2] = gx2
                arr_g[idx, 3] = gy2
                seg_sources.append("grid")
                seg_refs.append(ref)
            seg_chunks.append(arr_g)

        self._segments = np.vstack(seg_chunks) if seg_chunks else np.empty((0, 4), dtype=np.float64)
        self._seg_sources = seg_sources
        self._seg_refs = seg_refs

        # Index segments into spatial hash buckets (clamp spans > 32 cells to _long_seg_ids)
        inv = 1.0 / self.cell_size_m
        n_seg = len(self._segments)
        if n_seg > 0:
            x1 = self._segments[:, 0]
            y1 = self._segments[:, 1]
            x2 = self._segments[:, 2]
            y2 = self._segments[:, 3]
            ix_min = np.floor(np.minimum(x1, x2) * inv).astype(np.int64)
            ix_max = np.floor(np.maximum(x1, x2) * inv).astype(np.int64)
            iy_min = np.floor(np.minimum(y1, y2) * inv).astype(np.int64)
            iy_max = np.floor(np.maximum(y1, y2) * inv).astype(np.int64)
            span_ok = ((ix_max - ix_min) <= 16) & ((iy_max - iy_min) <= 16)

            for idx in range(n_seg):
                if not span_ok[idx]:
                    self._long_seg_ids.append(idx)
                    continue
                xlo = int(ix_min[idx])
                xhi = int(ix_max[idx])
                ylo = int(iy_min[idx])
                yhi = int(iy_max[idx])
                if xlo == xhi and ylo == yhi:
                    self._seg_cells[(xlo, ylo)].append(idx)
                else:
                    for gx in range(xlo, xhi + 1):
                        for gy in range(ylo, yhi + 1):
                            self._seg_cells[(gx, gy)].append(idx)

        # Standalone USM 2D points (nodes / column insertions)
        pt_sources: list[Literal["underlay", "usm", "grid"]] = []
        pt_refs: list[str] = []
        if usm_points is not None:
            if isinstance(usm_points, np.ndarray):
                pts_arr = np.asarray(usm_points, dtype=np.float64).reshape(-1, 2)
                pt_sources.extend(["usm"] * len(pts_arr))
                pt_refs.extend([""] * len(pts_arr))
            else:
                items_p = list(usm_points)
                pts_arr = np.empty((len(items_p), 2), dtype=np.float64)
                for idx, (px, py, ref) in enumerate(items_p):
                    pts_arr[idx, 0] = px
                    pts_arr[idx, 1] = py
                    pt_sources.append("usm")
                    pt_refs.append(ref)
        else:
            pts_arr = np.empty((0, 2), dtype=np.float64)

        self._point_coords = pts_arr
        self._point_sources = pt_sources
        self._point_refs = pt_refs
        for idx in range(len(pts_arr)):
            c = self._cell(float(pts_arr[idx, 0]), float(pts_arr[idx, 1]))
            self._pt_cells[c].append(idx)

        self._grid_xs = sorted({round(float(x), 6) for x in grid_xs})
        self._grid_ys = sorted({round(float(y), 6) for y in grid_ys})

        # Precompute true custom-grid intersections (line-line, line-arc, arc-arc, custom <-> ortho)
        grid_hits: list[tuple[float, float, str]] = []
        for i in range(len(line_grids)):
            la = line_grids[i]
            ref_a = str(getattr(la, "label", "") or getattr(la, "id", ""))
            for j in range(i + 1, len(line_grids)):
                lb = line_grids[j]
                ref_b = str(getattr(lb, "label", "") or getattr(lb, "id", ""))
                for hx, hy in intersect_line_and_line(la.p1_uv, la.p2_uv, lb.p1_uv, lb.p2_uv):
                    grid_hits.append((hx, hy, f"{ref_a}x{ref_b}"))
            for ga in arc_grids:
                ref_b = str(getattr(ga, "label", "") or getattr(ga, "id", ""))
                for hx, hy in intersect_line_and_arc(
                    la.p1_uv, la.p2_uv, ga.center_uv, ga.radius_m, ga.start_deg, ga.sweep_deg
                ):
                    grid_hits.append((hx, hy, f"{ref_a}x{ref_b}"))

            x1, y1 = float(la.p1_uv[0]), float(la.p1_uv[1])
            x2, y2 = float(la.p2_uv[0]), float(la.p2_uv[1])
            dx, dy = x2 - x1, y2 - y1
            for gx in self._grid_xs:
                if abs(dx) > 1e-9 and min(x1, x2) - 1e-7 <= gx <= max(x1, x2) + 1e-7:
                    t = (gx - x1) / dx
                    if -1e-7 <= t <= 1.0 + 1e-7:
                        grid_hits.append((gx, y1 + max(0.0, min(1.0, t)) * dy, f"{ref_a}xX={gx:g}"))
            for gy in self._grid_ys:
                if abs(dy) > 1e-9 and min(y1, y2) - 1e-7 <= gy <= max(y1, y2) + 1e-7:
                    t = (gy - y1) / dy
                    if -1e-7 <= t <= 1.0 + 1e-7:
                        grid_hits.append((x1 + max(0.0, min(1.0, t)) * dx, gy, f"{ref_a}xY={gy:g}"))

        for i in range(len(arc_grids)):
            ga = arc_grids[i]
            ref_a = str(getattr(ga, "label", "") or getattr(ga, "id", ""))
            for j in range(i + 1, len(arc_grids)):
                gb = arc_grids[j]
                ref_b = str(getattr(gb, "label", "") or getattr(gb, "id", ""))
                for hx, hy in intersect_arc_and_arc(
                    ga.center_uv,
                    ga.radius_m,
                    ga.start_deg,
                    ga.sweep_deg,
                    gb.center_uv,
                    gb.radius_m,
                    gb.start_deg,
                    gb.sweep_deg,
                ):
                    grid_hits.append((hx, hy, f"{ref_a}x{ref_b}"))

            cx, cy = float(ga.center_uv[0]), float(ga.center_uv[1])
            r_arc = float(ga.radius_m)
            for gx in self._grid_xs:
                dx = gx - cx
                if abs(dx) <= r_arc + 1e-7:
                    dy_off = math.sqrt(max(0.0, r_arc * r_arc - dx * dx))
                    ys_cand = (cy + dy_off, cy - dy_off) if dy_off > 1e-7 else (cy,)
                    for py in ys_cand:
                        ang = math.degrees(math.atan2(py - cy, gx - cx))
                        if _angle_on_arc(ang, ga.start_deg, ga.sweep_deg):
                            grid_hits.append((gx, py, f"{ref_a}xX={gx:g}"))
            for gy in self._grid_ys:
                dy = gy - cy
                if abs(dy) <= r_arc + 1e-7:
                    dx_off = math.sqrt(max(0.0, r_arc * r_arc - dy * dy))
                    xs_cand = (cx + dx_off, cx - dx_off) if dx_off > 1e-7 else (cx,)
                    for px in xs_cand:
                        ang = math.degrees(math.atan2(gy - cy, px - cx))
                        if _angle_on_arc(ang, ga.start_deg, ga.sweep_deg):
                            grid_hits.append((px, gy, f"{ref_a}xY={gy:g}"))

        if grid_hits:
            gpt_arr = np.empty((len(grid_hits), 2), dtype=np.float64)
            gpt_refs: list[str] = []
            for idx, (hx, hy, ref) in enumerate(grid_hits):
                gpt_arr[idx, 0] = hx
                gpt_arr[idx, 1] = hy
                gpt_refs.append(ref)
                self._grid_pt_cells[self._cell(hx, hy)].append(idx)
            self._grid_pt_coords = gpt_arr
            self._grid_pt_refs = gpt_refs
        else:
            self._grid_pt_coords = np.empty((0, 2), dtype=np.float64)
            self._grid_pt_refs = []

    @classmethod
    def from_usm_and_underlay(
        cls,
        model: UsmModel | None = None,
        underlay: UnderlayDocument | None = None,
        *,
        z_range: tuple[float, float] | None = None,
        grid_xs: Sequence[float] = (),
        grid_ys: Sequence[float] = (),
        cell_size_m: float = 2.0,
    ) -> SpatialSnapIndex:
        """Build a shared index from read-only ``UsmModel`` + ``UnderlayDocument``."""
        usm_segs: list[tuple[tuple[float, float], tuple[float, float], str]] = []
        usm_pts: list[tuple[float, float, str]] = []

        if model is not None:
            node_map = {n.id: n for n in model.nodes}
            for n in model.nodes:
                z = float(n.xyz[2])
                if z_range is not None and not (z_range[0] - 1e-4 <= z <= z_range[1] + 1e-4):
                    continue
                usm_pts.append((float(n.xyz[0]), float(n.xyz[1]), n.id))
            for m in model.members:
                ni = node_map.get(m.i_node)
                nj = node_map.get(m.j_node)
                if ni is None or nj is None:
                    continue
                zi, zj = float(ni.xyz[2]), float(nj.xyz[2])
                if z_range is not None:
                    z_mid = 0.5 * (zi + zj)
                    if not (z_range[0] - 1e-4 <= z_mid <= z_range[1] + 1e-4):
                        continue
                if math.hypot(nj.xyz[0] - ni.xyz[0], nj.xyz[1] - ni.xyz[1]) > 1e-6:
                    usm_segs.append(
                        ((float(ni.xyz[0]), float(ni.xyz[1])), (float(nj.xyz[0]), float(nj.xyz[1])), m.id)
                    )

        idx = cls(cell_size_m=cell_size_m)
        idx.rebuild(
            underlay=underlay,
            usm_segments=usm_segs,
            usm_points=usm_pts,
            grid_xs=grid_xs,
            grid_ys=grid_ys,
        )
        return idx

    def _query_candidate_segments(self, x: float, y: float, radius_m: float) -> list[int]:
        inv = 1.0 / self.cell_size_m
        ix_lo = int(math.floor((x - radius_m) * inv))
        ix_hi = int(math.floor((x + radius_m) * inv))
        iy_lo = int(math.floor((y - radius_m) * inv))
        iy_hi = int(math.floor((y + radius_m) * inv))
        seen: set[int] = set(self._long_seg_ids)
        for gx in range(ix_lo, ix_hi + 1):
            for gy in range(iy_lo, iy_hi + 1):
                ids = self._seg_cells.get((gx, gy))
                if ids:
                    seen.update(ids)
        return list(seen)

    def _query_candidate_points(self, x: float, y: float, radius_m: float) -> list[int]:
        inv = 1.0 / self.cell_size_m
        ix_lo = int(math.floor((x - radius_m) * inv))
        ix_hi = int(math.floor((x + radius_m) * inv))
        iy_lo = int(math.floor((y - radius_m) * inv))
        iy_hi = int(math.floor((y + radius_m) * inv))
        hits: list[int] = []
        for gx in range(ix_lo, ix_hi + 1):
            for gy in range(iy_lo, iy_hi + 1):
                ids = self._pt_cells.get((gx, gy))
                if ids:
                    hits.extend(ids)
        return hits

    def query(
        self,
        cursor_xy: tuple[float, float],
        *,
        radius_m: float = 0.5,
        modes: SnapMode = SnapMode.ALL,
        base_point_xy: tuple[float, float] | None = None,
    ) -> SnapResult | None:
        """Find best snap candidate within ``radius_m`` of ``cursor_xy``."""
        if modes == SnapMode.NONE:
            return None
        cx, cy = float(cursor_xy[0]), float(cursor_xy[1])
        r = max(1e-6, float(radius_m))
        r_sq = r * r
        candidates: list[SnapResult] = []

        # 1. Grid intersections (O(log G) orthogonal + spatial-hashed custom grids)
        if modes & SnapMode.GRID_INTERSECTION:
            if self._grid_xs and self._grid_ys:
                ix_lo = bisect.bisect_left(self._grid_xs, cx - r)
                ix_hi = bisect.bisect_right(self._grid_xs, cx + r)
                iy_lo = bisect.bisect_left(self._grid_ys, cy - r)
                iy_hi = bisect.bisect_right(self._grid_ys, cy + r)
                for gx in self._grid_xs[ix_lo:ix_hi]:
                    for gy in self._grid_ys[iy_lo:iy_hi]:
                        d = math.hypot(gx - cx, gy - cy)
                        if d <= r:
                            candidates.append(
                                SnapResult(
                                    mode=SnapMode.GRID_INTERSECTION,
                                    point=(gx, gy),
                                    distance_m=d,
                                    source="grid",
                                    ref_id=f"({gx:g},{gy:g})",
                                )
                            )
            if len(self._grid_pt_coords) > 0:
                inv = 1.0 / self.cell_size_m
                ix_lo = int(math.floor((cx - r) * inv))
                ix_hi = int(math.floor((cx + r) * inv))
                iy_lo = int(math.floor((cy - r) * inv))
                iy_hi = int(math.floor((cy + r) * inv))
                for gx_cell in range(ix_lo, ix_hi + 1):
                    for gy_cell in range(iy_lo, iy_hi + 1):
                        for gid in self._grid_pt_cells.get((gx_cell, gy_cell), ()):
                            px = float(self._grid_pt_coords[gid, 0])
                            py = float(self._grid_pt_coords[gid, 1])
                            d = math.hypot(px - cx, py - cy)
                            if d <= r:
                                candidates.append(
                                    SnapResult(
                                        mode=SnapMode.GRID_INTERSECTION,
                                        point=(px, py),
                                        distance_m=d,
                                        source="grid",
                                        ref_id=self._grid_pt_refs[gid],
                                    )
                                )

        # 2. Standalone USM points -> ENDPOINT
        if (modes & SnapMode.ENDPOINT) and len(self._point_coords) > 0:
            pt_ids = self._query_candidate_points(cx, cy, r)
            for pid in pt_ids:
                px = float(self._point_coords[pid, 0])
                py = float(self._point_coords[pid, 1])
                d = math.hypot(px - cx, py - cy)
                if d <= r:
                    candidates.append(
                        SnapResult(
                            mode=SnapMode.ENDPOINT,
                            point=(px, py),
                            distance_m=d,
                            source=self._point_sources[pid],
                            ref_id=self._point_refs[pid],
                        )
                    )

        seg_ids = self._query_candidate_segments(cx, cy, r)
        if seg_ids:
            segs = self._segments[seg_ids]
            x1 = segs[:, 0]
            y1 = segs[:, 1]
            x2 = segs[:, 2]
            y2 = segs[:, 3]

            # 3. Endpoints of segments
            if modes & SnapMode.ENDPOINT:
                d1_sq = (x1 - cx) ** 2 + (y1 - cy) ** 2
                d2_sq = (x2 - cx) ** 2 + (y2 - cy) ** 2
                for local_i in np.flatnonzero(d1_sq <= r_sq):
                    gid = seg_ids[int(local_i)]
                    candidates.append(
                        SnapResult(
                            mode=SnapMode.ENDPOINT,
                            point=(float(x1[local_i]), float(y1[local_i])),
                            distance_m=float(math.sqrt(d1_sq[local_i])),
                            source=self._seg_sources[gid],
                            ref_id=self._seg_refs[gid],
                        )
                    )
                for local_i in np.flatnonzero(d2_sq <= r_sq):
                    gid = seg_ids[int(local_i)]
                    candidates.append(
                        SnapResult(
                            mode=SnapMode.ENDPOINT,
                            point=(float(x2[local_i]), float(y2[local_i])),
                            distance_m=float(math.sqrt(d2_sq[local_i])),
                            source=self._seg_sources[gid],
                            ref_id=self._seg_refs[gid],
                        )
                    )

            # 4. Midpoints
            if modes & SnapMode.MIDPOINT:
                mx = 0.5 * (x1 + x2)
                my = 0.5 * (y1 + y2)
                dm_sq = (mx - cx) ** 2 + (my - cy) ** 2
                for local_i in np.flatnonzero(dm_sq <= r_sq):
                    gid = seg_ids[int(local_i)]
                    candidates.append(
                        SnapResult(
                            mode=SnapMode.MIDPOINT,
                            point=(float(mx[local_i]), float(my[local_i])),
                            distance_m=float(math.sqrt(dm_sq[local_i])),
                            source=self._seg_sources[gid],
                            ref_id=self._seg_refs[gid],
                        )
                    )

            # Vectorized segment projections for INTERSECTION filtering, PERPENDICULAR, and NEAREST
            dx = x2 - x1
            dy = y2 - y1
            len_sq = dx * dx + dy * dy
            safe_len_sq = np.where(len_sq > 1e-18, len_sq, 1.0)
            t_cur = np.clip(((cx - x1) * dx + (cy - y1) * dy) / safe_len_sq, 0.0, 1.0)
            nx = x1 + t_cur * dx
            ny = y1 + t_cur * dy
            dn_sq = (nx - cx) ** 2 + (ny - cy) ** 2
            near_local_indices = np.flatnonzero(dn_sq <= r_sq)

            # 5. Nearest
            if (modes & SnapMode.NEAREST) and len(near_local_indices) > 0:
                best_li = int(near_local_indices[int(np.argmin(dn_sq[near_local_indices]))])
                gid = seg_ids[best_li]
                candidates.append(
                    SnapResult(
                        mode=SnapMode.NEAREST,
                        point=(float(nx[best_li]), float(ny[best_li])),
                        distance_m=float(math.sqrt(dn_sq[best_li])),
                        source=self._seg_sources[gid],
                        ref_id=self._seg_refs[gid],
                    )
                )

            # 6. Perpendicular (projects base_point_xy if provided, otherwise cursor_xy)
            if (modes & SnapMode.PERPENDICULAR) and len(near_local_indices) > 0:
                ref_x, ref_y = (
                    (float(base_point_xy[0]), float(base_point_xy[1]))
                    if base_point_xy is not None
                    else (cx, cy)
                )
                for li_np in near_local_indices:
                    li = int(li_np)
                    px, py, t = _project_point_to_segment(
                        ref_x, ref_y, float(x1[li]), float(y1[li]), float(x2[li]), float(y2[li])
                    )
                    if 0.0 <= t <= 1.0:
                        d_cur = math.hypot(px - cx, py - cy)
                        if d_cur <= r:
                            gid = seg_ids[li]
                            candidates.append(
                                SnapResult(
                                    mode=SnapMode.PERPENDICULAR,
                                    point=(px, py),
                                    distance_m=d_cur,
                                    source=self._seg_sources[gid],
                                    ref_id=self._seg_refs[gid],
                                )
                            )

            # 7. Segment-segment intersections (check only segments near cursor, capped for O(1) latency)
            if (modes & SnapMode.INTERSECTION) and len(near_local_indices) >= 2:
                check_list = [int(li) for li in near_local_indices[:48]]
                for i_pos in range(len(check_list)):
                    ia = check_list[i_pos]
                    for j_pos in range(i_pos + 1, len(check_list)):
                        ib = check_list[j_pos]
                        hit = _segment_intersection(
                            float(x1[ia]),
                            float(y1[ia]),
                            float(x2[ia]),
                            float(y2[ia]),
                            float(x1[ib]),
                            float(y1[ib]),
                            float(x2[ib]),
                            float(y2[ib]),
                        )
                        if hit is not None:
                            d = math.hypot(hit[0] - cx, hit[1] - cy)
                            if d <= r:
                                ga = seg_ids[ia]
                                gb = seg_ids[ib]
                                src: Literal["underlay", "usm", "grid"] = (
                                    "usm"
                                    if "usm" in (self._seg_sources[ga], self._seg_sources[gb])
                                    else (
                                        "underlay"
                                        if "underlay" in (self._seg_sources[ga], self._seg_sources[gb])
                                        else "grid"
                                    )
                                )
                                candidates.append(
                                    SnapResult(
                                        mode=SnapMode.INTERSECTION,
                                        point=hit,
                                        distance_m=d,
                                        source=src,
                                        ref_id=self._seg_refs[ga] or self._seg_refs[gb],
                                    )
                                )

        if not candidates:
            return None

        # Prefer geometric discrete snaps within snap radius by priority, breaking ties by distance
        candidates.sort(key=lambda c: (_MODE_PRIORITY[c.mode], c.distance_m))
        return candidates[0]


__all__ = [
    "SnapMode",
    "SnapResult",
    "SpatialSnapIndex",
]
