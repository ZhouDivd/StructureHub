"""Geometric heuristic detectors on DXF/PDF underlays & bay secondary beam auto-infill (M4)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Sequence

from structai.viewer.editor import ModelEditSession
from structai.viewer.layout2d.topology_ops import draw_beam, draw_column, draw_shear_wall
from structai.viewer.layout2d.underlay import UnderlayDocument
from structai.viewer.layout2d.working_plane import WorkingPlane


@dataclass(frozen=True)
class ColumnCandidate:
    """Detected rectangular column center and footprint from underlay geometry."""

    xy: tuple[float, float]
    width_m: float
    depth_m: float
    section_spec: str
    layer: str


@dataclass(frozen=True)
class WallCandidate:
    """Detected shear-wall centerline & thickness paired from parallel double lines."""

    p1_xy: tuple[float, float]
    p2_xy: tuple[float, float]
    thickness_m: float
    layer: str


@dataclass
class UnderlayDetectionProposal:
    """Preview-only container holding detected grids, columns, and shear walls."""

    grid_xs: list[float] = field(default_factory=list)
    grid_ys: list[float] = field(default_factory=list)
    columns: list[ColumnCandidate] = field(default_factory=list)
    walls: list[WallCandidate] = field(default_factory=list)


def _cluster_values(vals: Sequence[float], tol_m: float = 0.05) -> list[float]:
    if not vals:
        return []
    clusters: list[float] = []
    for v in sorted(vals):
        if not clusters or abs(v - clusters[-1]) > tol_m:
            clusters.append(round(float(v), 4))
        else:
            clusters[-1] = round(0.5 * (clusters[-1] + float(v)), 4)
    return clusters


def detect_grids_from_underlay(
    underlay: UnderlayDocument,
    *,
    layers: Sequence[str] | None = None,
    min_length_m: float = 2.0,
    angle_tol_deg: float = 1.5,
) -> tuple[list[float], list[float]]:
    """Extract main orthogonal X and Y axis coordinates from underlay vector segments."""
    segs = underlay.visible_segments_array()
    seg_layers = underlay.visible_segment_layers()
    if len(segs) == 0:
        return ([], [])

    layer_filter = {nm.strip().lower() for nm in layers} if layers else None
    if layer_filter is None:
        axis_like = {
            nm.lower() for nm in underlay.layers if any(k in nm.lower() for k in ("axis", "grid", "轴"))
        }
        if axis_like:
            layer_filter = axis_like

    xs: list[float] = []
    ys: list[float] = []
    tan_tol = math.tan(math.radians(angle_tol_deg))

    for i in range(len(segs)):
        if layer_filter is not None and seg_layers[i].lower() not in layer_filter:
            continue
        x1, y1, x2, y2 = float(segs[i, 0]), float(segs[i, 1]), float(segs[i, 2]), float(segs[i, 3])
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        length = math.hypot(dx, dy)
        if length < min_length_m:
            continue
        if dx <= length * tan_tol:
            xs.append(0.5 * (x1 + x2))
        elif dy <= length * tan_tol:
            ys.append(0.5 * (y1 + y2))

    return (_cluster_values(xs, tol_m=0.05), _cluster_values(ys, tol_m=0.05))


def detect_columns_and_walls_from_underlay(
    underlay: UnderlayDocument,
    *,
    col_layers: Sequence[str] | None = None,
    wall_layers: Sequence[str] | None = None,
    min_col_size_m: float = 0.20,
    max_col_size_m: float = 2.20,
    min_wall_len_m: float = 1.20,
    min_wall_thick_m: float = 0.12,
    max_wall_thick_m: float = 0.65,
) -> UnderlayDetectionProposal:
    """Heuristically detect closed rectangular columns and parallel double-line walls."""
    segs = underlay.visible_segments_array()
    seg_layers = underlay.visible_segment_layers()
    proposal = UnderlayDetectionProposal()
    if len(segs) == 0:
        return proposal

    proposal.grid_xs, proposal.grid_ys = detect_grids_from_underlay(underlay)

    col_filter = (
        {s.lower() for s in col_layers}
        if col_layers
        else {nm.lower() for nm in underlay.layers if any(k in nm.lower() for k in ("col", "kz", "柱"))}
    )
    wall_filter = (
        {s.lower() for s in wall_layers}
        if wall_layers
        else {nm.lower() for nm in underlay.layers if any(k in nm.lower() for k in ("wall", "q", "墙"))}
    )

    # 1. Detect closed orthogonal 4-segment rectangular columns via endpoint graph
    col_segs_idx = [i for i in range(len(segs)) if not col_filter or seg_layers[i].lower() in col_filter]
    used_col_centers: list[tuple[float, float]] = []

    def _pt_key(x: float, y: float) -> tuple[int, int]:
        return (int(round(x / 0.01)), int(round(y / 0.01)))

    # Group orthogonal column-sized segments by vertex keys
    adj: dict[tuple[int, int], list[tuple[tuple[int, int], tuple[float, float], int]]] = {}
    for i in col_segs_idx:
        x1, y1, x2, y2 = float(segs[i, 0]), float(segs[i, 1]), float(segs[i, 2]), float(segs[i, 3])
        length = math.hypot(x2 - x1, y2 - y1)
        if not (min_col_size_m <= length <= max_col_size_m):
            continue
        k1 = _pt_key(x1, y1)
        k2 = _pt_key(x2, y2)
        if k1 == k2:
            continue
        adj.setdefault(k1, []).append((k2, (x2, y2), i))
        adj.setdefault(k2, []).append((k1, (x1, y1), i))

    for k0, nbrs in adj.items():
        if len(nbrs) < 2:
            continue
        for k1, p1, i0 in nbrs:
            for k2, p2, i1 in adj.get(k1, []):
                if k2 == k0 or i1 == i0:
                    continue
                for k3, p3, i2 in adj.get(k2, []):
                    if k3 in (k0, k1) or i2 in (i0, i1):
                        continue
                    for k4, p0, i3 in adj.get(k3, []):
                        if k4 == k0 and i3 not in (i0, i1, i2):
                            pts = [p0, p1, p2, p3]
                            xs_c = [p[0] for p in pts]
                            ys_c = [p[1] for p in pts]
                            w = max(xs_c) - min(xs_c)
                            h = max(ys_c) - min(ys_c)
                            if not (
                                min_col_size_m <= w <= max_col_size_m
                                and min_col_size_m <= h <= max_col_size_m
                            ):
                                continue
                            cx, cy = 0.5 * (min(xs_c) + max(xs_c)), 0.5 * (min(ys_c) + max(ys_c))
                            if any(math.hypot(cx - ux, cy - uy) < 0.15 for ux, uy in used_col_centers):
                                continue
                            used_col_centers.append((cx, cy))
                            w_mm = int(round(w * 20) * 50)
                            h_mm = int(round(h * 20) * 50)
                            proposal.columns.append(
                                ColumnCandidate(
                                    xy=(round(cx, 4), round(cy, 4)),
                                    width_m=round(w, 4),
                                    depth_m=round(h, 4),
                                    section_spec=f"COL{w_mm}x{h_mm}",
                                    layer=seg_layers[i0],
                                )
                            )

    # 2. Detect parallel double-line shear walls (horizontal or vertical pairs separated by thickness)
    wall_segs_idx = [i for i in range(len(segs)) if not wall_filter or seg_layers[i].lower() in wall_filter]
    h_lines: list[tuple[float, float, float, int]] = []  # (y, x_lo, x_hi, idx)
    v_lines: list[tuple[float, float, float, int]] = []  # (x, y_lo, y_hi, idx)
    for i in wall_segs_idx:
        x1, y1, x2, y2 = float(segs[i, 0]), float(segs[i, 1]), float(segs[i, 2]), float(segs[i, 3])
        if abs(y2 - y1) <= 0.02 and abs(x2 - x1) >= min_wall_len_m:
            h_lines.append((0.5 * (y1 + y2), min(x1, x2), max(x1, x2), i))
        elif abs(x2 - x1) <= 0.02 and abs(y2 - y1) >= min_wall_len_m:
            v_lines.append((0.5 * (x1 + x2), min(y1, y2), max(y1, y2), i))

    used_walls: set[int] = set()
    h_lines.sort(key=lambda r: r[0])
    for idx_a, (ya, xa0, xa1, ia) in enumerate(h_lines):
        if ia in used_walls:
            continue
        for yb, xb0, xb1, ib in h_lines[idx_a + 1 :]:
            if ib in used_walls:
                continue
            thick = yb - ya
            if thick < min_wall_thick_m:
                continue
            if thick > max_wall_thick_m:
                break
            ov0, ov1 = max(xa0, xb0), min(xa1, xb1)
            if ov1 - ov0 >= min_wall_len_m:
                ym = 0.5 * (ya + yb)
                proposal.walls.append(
                    WallCandidate(
                        p1_xy=(round(ov0, 4), round(ym, 4)),
                        p2_xy=(round(ov1, 4), round(ym, 4)),
                        thickness_m=round(thick, 3),
                        layer=seg_layers[ia],
                    )
                )
                used_walls.update((ia, ib))
                break

    v_lines.sort(key=lambda r: r[0])
    for idx_a, (xa, ya0, ya1, ia) in enumerate(v_lines):
        if ia in used_walls:
            continue
        for xb, yb0, yb1, ib in v_lines[idx_a + 1 :]:
            if ib in used_walls:
                continue
            thick = xb - xa
            if thick < min_wall_thick_m:
                continue
            if thick > max_wall_thick_m:
                break
            ov0, ov1 = max(ya0, yb0), min(ya1, yb1)
            if ov1 - ov0 >= min_wall_len_m:
                xm = 0.5 * (xa + xb)
                proposal.walls.append(
                    WallCandidate(
                        p1_xy=(round(xm, 4), round(ov0, 4)),
                        p2_xy=(round(xm, 4), round(ov1, 4)),
                        thickness_m=round(thick, 3),
                        layer=seg_layers[ia],
                    )
                )
                used_walls.update((ia, ib))
                break

    return proposal


def apply_detected_candidates(
    session: ModelEditSession,
    plane: WorkingPlane,
    proposal: UnderlayDetectionProposal,
    *,
    include_columns: bool = True,
    include_walls: bool = True,
    base_restraint: str | None = "FIXED",
) -> dict[str, list[str]]:
    """Commit approved underlay column/wall candidates into ``session`` undoably."""
    created_cols: list[str] = []
    created_walls: list[str] = []
    restraint = base_restraint if plane.z_bot_m <= 0.05 else None

    if include_columns:
        for col in proposal.columns:
            cid = draw_column(
                session,
                plane,
                col.xy,
                section_spec=col.section_spec,
                restraint=restraint,
            )
            created_cols.append(cid)

    if include_walls:
        for wall in proposal.walls:
            wid = draw_shear_wall(
                session,
                plane,
                wall.p1_xy,
                wall.p2_xy,
                thickness_m=wall.thickness_m,
            )
            created_walls.append(wid)

    return {"columns": created_cols, "walls": created_walls}


def auto_infill_secondary_beams_in_bay(
    session: ModelEditSession,
    plane: WorkingPlane,
    bay_polygon_uv: Sequence[tuple[float, float]],
    *,
    max_spacing_m: float = 2.8,
    n_divisions: int | None = None,
    section_spec: str = "H350x175x7x11",
    pin_ends: bool = True,
    along_short_span: bool = True,
) -> list[str]:
    """Infill uniformly spaced secondary beams across a rectangular/polygonal bay."""
    if len(bay_polygon_uv) < 3:
        raise ValueError("Bay polygon requires at least 3 vertices.")
    us = [float(p[0]) for p in bay_polygon_uv]
    vs = [float(p[1]) for p in bay_polygon_uv]
    u0, u1 = min(us), max(us)
    v0, v1 = min(vs), max(vs)
    span_u = u1 - u0
    span_v = v1 - v0
    if span_u <= 0.2 or span_v <= 0.2:
        raise ValueError("Bay dimensions must exceed 0.2 m.")

    # Secondary beams span along the short edge, distributed along the long edge
    span_along_v = (span_v <= span_u) if along_short_span else (span_v > span_u)
    dist_span = span_u if span_along_v else span_v
    if n_divisions is not None:
        n_spaces = max(2, int(n_divisions))
    else:
        n_spaces = max(2, int(math.ceil(dist_span / max(0.3, float(max_spacing_m)))))
    created: list[str] = []

    for k in range(1, n_spaces):
        frac = k / n_spaces
        if span_along_v:
            u_pos = u0 + frac * span_u
            p1, p2 = (u_pos, v0), (u_pos, v1)
        else:
            v_pos = v0 + frac * span_v
            p1, p2 = (u0, v_pos), (u1, v_pos)
        mids = draw_beam(
            session,
            plane,
            p1,
            p2,
            section_spec=section_spec,
            role="beam",
            auto_split=True,
            pin_ends=pin_ends,
        )
        created.extend(mids)
    return created


__all__ = [
    "ColumnCandidate",
    "UnderlayDetectionProposal",
    "WallCandidate",
    "apply_detected_candidates",
    "auto_infill_secondary_beams_in_bay",
    "detect_columns_and_walls_from_underlay",
    "detect_grids_from_underlay",
]
