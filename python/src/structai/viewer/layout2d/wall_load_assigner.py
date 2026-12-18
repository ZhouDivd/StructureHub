"""DXF/PDF architectural partition wall detection & automatic beam/slab load assignment."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal, Sequence

import numpy as np

from structai.usm import LineLoad, Section, SlabLineLoad, UsmModel
from structai.viewer.editor import ModelEditSession
from structai.viewer.layout2d.story_ops import (
    DEFAULT_STORY_TOL_M,
    _area_belongs_to_story,
    _member_belongs_to_story,
    ensure_stories,
    get_story_by_plane_z,
)
from structai.viewer.layout2d.underlay import UnderlayDocument
from structai.viewer.layout2d.underlay_detect import WallCandidate
from structai.viewer.layout2d.working_plane import WorkingPlane, _spans_story

_ARCH_WALL_LAYER_KEYS = ("wall", "墙", "隔墙", "q墙", "砌", "masonry", "partition", "a-wall")


@dataclass
class ArchWallLoadConfig:
    """Parameters controlling architectural wall centerline extraction and load conversion."""

    layers: list[str] | None = None
    unit_weight_kn_m3: float = 7.5
    plaster_kn_m2: float = 0.35
    opening_factor: float = 0.85
    beam_snap_tol_m: float = 0.50
    parallel_angle_deg: float = 15.0
    min_wall_thick_m: float = 0.08
    max_wall_thick_m: float = 0.35
    min_segment_len_m: float = 0.15
    deduct_beam_slab_height: bool = True
    pattern: str = "DEAD"
    replace_existing_auto: bool = True
    source_tag: str = "arch_wall_auto"
    default_wall_thick_m: float = 0.20


@dataclass(frozen=True)
class WallLoadSegmentResult:
    """Per-segment classification and load assignment result for preview and diagnostics."""

    p1_xy: tuple[float, float]
    p2_xy: tuple[float, float]
    thickness_m: float
    layer: str
    assignment: Literal["beam", "slab", "skip_shear_wall", "unmatched"]
    target_id: str | None
    distance_m: float | None
    net_height_m: float
    load_kn_m: float
    dist_i: float = 0.0
    dist_j: float = 1.0
    reason: str = ""

    @property
    def length_m(self) -> float:
        return math.hypot(self.p2_xy[0] - self.p1_xy[0], self.p2_xy[1] - self.p1_xy[1])


@dataclass
class WallLoadPlan:
    """Complete preview & executable plan produced from architectural walls on a story."""

    story_name: str
    story_height_m: float
    segments: list[WallLoadSegmentResult] = field(default_factory=list)
    beam_loads: list[LineLoad] = field(default_factory=list)
    slab_line_loads: list[SlabLineLoad] = field(default_factory=list)
    beam_count: int = 0
    slab_count: int = 0
    skipped_shear_wall_count: int = 0
    unmatched_count: int = 0
    total_weight_kn: float = 0.0


@dataclass(frozen=True)
class _ActiveBeam2D:
    id: str
    p1: tuple[float, float]
    p2: tuple[float, float]
    ux: float
    uy: float
    length_m: float
    height_m: float


@dataclass(frozen=True)
class _ActiveWall2D:
    id: str
    p1: tuple[float, float]
    p2: tuple[float, float]
    ux: float
    uy: float
    length_m: float
    thickness_m: float


@dataclass(frozen=True)
class _ActiveSlab2D:
    id: str
    polygon: list[tuple[float, float]]
    thickness_m: float
    bbox: tuple[float, float, float, float]


def suggest_arch_wall_layers(underlay: UnderlayDocument) -> list[str]:
    """Return likely architectural partition wall layer names from ``underlay``."""
    matched = [
        name
        for name, st in sorted(underlay.layers.items())
        if st.segment_count > 0 and any(k in name.lower() for k in _ARCH_WALL_LAYER_KEYS)
    ]
    if matched:
        return matched
    return [
        name
        for name, st in sorted(underlay.layers.items())
        if st.visible and st.segment_count > 0
    ]


def _segments_for_layers(
    underlay: UnderlayDocument,
    layers: Sequence[str] | None,
) -> tuple[np.ndarray, list[str]]:
    if not layers:
        return underlay.visible_segments_array(), underlay.visible_segment_layers()

    wanted = {str(nm).lower() for nm in layers if str(nm).strip()}
    if not wanted:
        return np.empty((0, 4), dtype=np.float64), []

    raw = getattr(underlay, "_raw_segments", None)
    lids = getattr(underlay, "_segment_layer_ids", None)
    lnames = getattr(underlay, "_layer_names", None)
    if (
        isinstance(raw, np.ndarray)
        and isinstance(lids, np.ndarray)
        and isinstance(lnames, list)
        and len(raw) == len(lids)
    ):
        allowed_ids = np.array([nm.lower() in wanted for nm in lnames], dtype=bool)
        if len(raw) == 0 or not bool(np.any(allowed_ids)):
            return np.empty((0, 4), dtype=np.float64), []
        mask = allowed_ids[lids]
        subset = raw[mask]
        seg_layers = [lnames[int(lid)] for lid in lids[mask]]
        return underlay.transform.apply_segments_array(subset), seg_layers

    vis_segs = underlay.visible_segments_array()
    vis_layers = underlay.visible_segment_layers()
    keep = [i for i, lyr in enumerate(vis_layers) if lyr.lower() in wanted]
    if not keep:
        return np.empty((0, 4), dtype=np.float64), []
    return vis_segs[keep], [vis_layers[i] for i in keep]


def _canonical_unit_dir(p1: tuple[float, float], p2: tuple[float, float]) -> tuple[float, float, float]:
    dx = float(p2[0]) - float(p1[0])
    dy = float(p2[1]) - float(p1[1])
    length = math.hypot(dx, dy)
    if length <= 1e-9:
        return (1.0, 0.0, 0.0)
    ux, uy = dx / length, dy / length
    if ux < -1e-9 or (abs(ux) <= 1e-9 and uy < 0.0):
        ux, uy = -ux, -uy
    return (ux, uy, length)


def extract_arch_wall_centerlines(
    underlay: UnderlayDocument,
    config: ArchWallLoadConfig | None = None,
) -> list[WallCandidate]:
    """Pair parallel double-line architectural walls (orthogonal or skewed) into centerlines."""
    cfg = config or ArchWallLoadConfig()
    segs, seg_layers = _segments_for_layers(underlay, cfg.layers)
    if len(segs) == 0:
        return []

    cos_tol = math.cos(math.radians(min(45.0, max(1.0, cfg.parallel_angle_deg))))
    items: list[tuple[float, float, float, float, float, float, float, int]] = []
    # (x1, y1, ux, uy, length, nx, ny, seg_idx)
    for i in range(len(segs)):
        x1, y1, x2, y2 = float(segs[i, 0]), float(segs[i, 1]), float(segs[i, 2]), float(segs[i, 3])
        ux, uy, length = _canonical_unit_dir((x1, y1), (x2, y2))
        if length < cfg.min_segment_len_m:
            continue
        nx, ny = -uy, ux
        items.append((x1, y1, ux, uy, length, nx, ny, i))

    used: set[int] = set()
    candidates: list[WallCandidate] = []

    # Pre-sort by projection along normal/origin for consistency
    for idx_a, (ax, ay, ux, uy, _alen, nx, ny, ia) in enumerate(items):
        if ia in used:
            continue
        sa0 = ax * ux + ay * uy
        sa1 = (float(segs[ia, 2]) * ux + float(segs[ia, 3]) * uy)
        if sa0 > sa1:
            sa0, sa1 = sa1, sa0

        best: tuple[float, float, float, float, int] | None = None
        # (thick, signed_d, ov0, ov1, ib)
        for bx, by, bux, buy, _blen, _bnx, _bny, ib in items[idx_a + 1 :]:
            if ib in used:
                continue
            if abs(ux * bux + uy * buy) < cos_tol:
                continue
            signed_d = (bx - ax) * nx + (by - ay) * ny
            thick = abs(signed_d)
            if not (cfg.min_wall_thick_m <= thick <= cfg.max_wall_thick_m):
                continue
            sb0 = bx * ux + by * uy
            sb1 = float(segs[ib, 2]) * ux + float(segs[ib, 3]) * uy
            if sb0 > sb1:
                sb0, sb1 = sb1, sb0
            ov0, ov1 = max(sa0, sb0), min(sa1, sb1)
            if ov1 - ov0 < cfg.min_segment_len_m:
                continue
            if best is None or thick < best[0]:
                best = (thick, signed_d, ov0, ov1, ib)

        if best is None:
            continue
        thick, signed_d, ov0, ov1, ib = best
        offset_n = (ax * nx + ay * ny) + 0.5 * signed_d
        p1 = (round(ov0 * ux + offset_n * nx, 4), round(ov0 * uy + offset_n * ny, 4))
        p2 = (round(ov1 * ux + offset_n * nx, 4), round(ov1 * uy + offset_n * ny, 4))
        candidates.append(
            WallCandidate(
                p1_xy=p1,
                p2_xy=p2,
                thickness_m=round(thick, 3),
                layer=seg_layers[ia],
            )
        )
        used.update((ia, ib))

    return candidates


def _section_depth_m(sec: Section | None) -> float:
    if sec is None or not isinstance(sec.dims, dict):
        return 0.50
    for key in ("h", "od", "d", "depth", "thickness"):
        val = sec.dims.get(key)
        if isinstance(val, (int, float)) and float(val) > 0.01:
            return float(val)
    return 0.50


def _collect_story_context(
    model: UsmModel,
    plane: WorkingPlane,
) -> tuple[float, list[_ActiveBeam2D], list[_ActiveWall2D], list[_ActiveSlab2D]]:
    story_height_m = max(0.5, float(plane.z_top_m - plane.z_bot_m))
    tol = max(float(plane.slice_tol_m), DEFAULT_STORY_TOL_M)
    node_map = {n.id: n for n in model.nodes}
    sec_map = {s.id: s for s in model.sections}

    beams: list[_ActiveBeam2D] = []
    for m in model.members:
        role = (m.role or "").strip().lower()
        if role == "column":
            continue
        ni = node_map.get(m.i_node)
        nj = node_map.get(m.j_node)
        if ni is None or nj is None:
            continue
        zi, zj = float(ni.xyz[2]), float(nj.xyz[2])
        if abs(zi - zj) > 0.25:
            continue
        z_avg = 0.5 * (zi + zj)
        if abs(z_avg - float(plane.z_top_m)) > tol:
            continue
        p1 = (float(ni.xyz[0]), float(ni.xyz[1]))
        p2 = (float(nj.xyz[0]), float(nj.xyz[1]))
        dx = p2[0] - p1[0]
        dy = p2[1] - p1[1]
        length = math.hypot(dx, dy)
        if length < 0.05:
            continue
        beams.append(
            _ActiveBeam2D(
                id=m.id,
                p1=p1,
                p2=p2,
                ux=dx / length,
                uy=dy / length,
                length_m=length,
                height_m=_section_depth_m(sec_map.get(m.section_id)),
            )
        )

    walls: list[_ActiveWall2D] = []
    slabs: list[_ActiveSlab2D] = []
    for a in model.areas:
        pts = [node_map[nid].xyz for nid in a.node_ids if nid in node_map]
        if len(pts) < 3:
            continue
        zs = [float(p[2]) for p in pts]
        atype = (a.type or "slab").strip().lower()
        if atype == "wall":
            z_lo, z_hi = min(zs), max(zs)
            if not _spans_story(z_lo, z_hi, float(plane.z_bot_m), float(plane.z_top_m), tol):
                continue
            uniq_xy: list[tuple[float, float]] = []
            for pt in pts:
                xy = (float(pt[0]), float(pt[1]))
                if not any(math.hypot(xy[0] - q[0], xy[1] - q[1]) < 0.02 for q in uniq_xy):
                    uniq_xy.append(xy)
            if len(uniq_xy) >= 2:
                ux, uy, length = _canonical_unit_dir(uniq_xy[0], uniq_xy[1])
                if length >= 0.05:
                    walls.append(
                        _ActiveWall2D(
                            id=a.id,
                            p1=uniq_xy[0],
                            p2=uniq_xy[1],
                            ux=ux,
                            uy=uy,
                            length_m=length,
                            thickness_m=max(0.05, float(a.thickness)),
                        )
                    )
        else:
            z_avg = sum(zs) / len(zs)
            if abs(z_avg - float(plane.z_top_m)) > tol:
                continue
            poly = [(float(p[0]), float(p[1])) for p in pts]
            xs = [pt[0] for pt in poly]
            ys = [pt[1] for pt in poly]
            slabs.append(
                _ActiveSlab2D(
                    id=a.id,
                    polygon=poly,
                    thickness_m=max(0.04, float(a.thickness)),
                    bbox=(min(xs), max(xs), min(ys), max(ys)),
                )
            )

    return (story_height_m, beams, walls, slabs)


def _seg_intersection_t(
    a1: tuple[float, float],
    a2: tuple[float, float],
    b1: tuple[float, float],
    b2: tuple[float, float],
) -> float | None:
    """Return parameter t in (0, 1) on segment A where segment A intersects segment B."""
    dax = a2[0] - a1[0]
    day = a2[1] - a1[1]
    dbx = b2[0] - b1[0]
    dby = b2[1] - b1[1]
    denom = dax * dby - day * dbx
    if abs(denom) <= 1e-10:
        return None
    rx = b1[0] - a1[0]
    ry = b1[1] - a1[1]
    t = (rx * dby - ry * dbx) / denom
    u = (rx * day - ry * dax) / denom
    if -1e-4 <= t <= 1.0 + 1e-4 and -1e-4 <= u <= 1.0 + 1e-4:
        return max(0.0, min(1.0, t))
    return None


def _split_segment_against_lines(
    p1: tuple[float, float],
    p2: tuple[float, float],
    cutters: Sequence[tuple[tuple[float, float], tuple[float, float]]],
    min_len_m: float,
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    seg_len = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    if seg_len < min_len_m:
        return []
    ts: list[float] = [0.0, 1.0]
    for c1, c2 in cutters:
        t = _seg_intersection_t(p1, p2, c1, c2)
        if t is not None and 1e-4 < t < 1.0 - 1e-4:
            ts.append(t)
    ts.sort()
    tol_t = max(1e-4, 0.02 / max(seg_len, 1e-6))
    dedup: list[float] = [ts[0]]
    for t in ts[1:]:
        if t - dedup[-1] > tol_t:
            dedup.append(t)
    if dedup[-1] < 1.0 - tol_t:
        dedup.append(1.0)
    else:
        dedup[-1] = 1.0

    pieces: list[tuple[tuple[float, float], tuple[float, float]]] = []
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    for i in range(len(dedup) - 1):
        t0, t1 = dedup[i], dedup[i + 1]
        if (t1 - t0) * seg_len < min_len_m:
            continue
        qa = (round(p1[0] + t0 * dx, 4), round(p1[1] + t0 * dy, 4))
        qb = (round(p1[0] + t1 * dx, 4), round(p1[1] + t1 * dy, 4))
        pieces.append((qa, qb))
    return pieces


def _point_to_seg_dist(
    px: float,
    py: float,
    a: tuple[float, float],
    b: tuple[float, float],
) -> float:
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return math.hypot(px - a[0], py - a[1])
    t = max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / l2))
    return math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy))


def _point_in_or_on_slab(
    px: float,
    py: float,
    slab: _ActiveSlab2D,
    edge_tol: float = 0.02,
) -> bool:
    x0, x1, y0, y1 = slab.bbox
    if px < x0 - edge_tol or px > x1 + edge_tol or py < y0 - edge_tol or py > y1 + edge_tol:
        return False
    poly = slab.polygon
    n = len(poly)
    for i in range(n):
        if _point_to_seg_dist(px, py, poly[i], poly[(i + 1) % n]) <= edge_tol:
            return True
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-15) + xi):
            inside = not inside
        j = i
    return inside


def _line_kn_m(
    thickness_m: float,
    net_height_m: float,
    cfg: ArchWallLoadConfig,
) -> float:
    return round(
        (thickness_m * float(cfg.unit_weight_kn_m3) + float(cfg.plaster_kn_m2))
        * net_height_m
        * float(cfg.opening_factor),
        3,
    )


def plan_arch_wall_loads(
    model: UsmModel,
    underlay: UnderlayDocument | None,
    plane: WorkingPlane,
    config: ArchWallLoadConfig | None = None,
    *,
    wall_candidates: Sequence[WallCandidate] | None = None,
) -> WallLoadPlan:
    """Compute a previewable & executable wall-to-beam/slab load plan on ``plane``."""
    cfg = config or ArchWallLoadConfig()
    if wall_candidates is not None:
        cands = list(wall_candidates)
    elif underlay is not None:
        cands = extract_arch_wall_centerlines(underlay, cfg)
    else:
        cands = []

    story_height_m, beams, shear_walls, slabs = _collect_story_context(model, plane)
    plan = WallLoadPlan(story_name=plane.name, story_height_m=round(story_height_m, 4))
    if not cands:
        return plan

    cutters: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for bm in beams:
        cutters.append((bm.p1, bm.p2))
    for sw in shear_walls:
        cutters.append((sw.p1, sw.p2))
    for slab in slabs:
        poly = slab.polygon
        for idx in range(len(poly)):
            cutters.append((poly[idx], poly[(idx + 1) % len(poly)]))

    cos_tol = math.cos(math.radians(min(45.0, max(1.0, cfg.parallel_angle_deg))))
    total_w = 0.0

    for cand in cands:
        thick_m = float(cand.thickness_m or cfg.default_wall_thick_m)
        sub_segs = _split_segment_against_lines(
            cand.p1_xy,
            cand.p2_xy,
            cutters,
            max(0.05, cfg.min_segment_len_m),
        )
        for p1, p2 in sub_segs:
            seg_ux, seg_uy, seg_len = _canonical_unit_dir(p1, p2)
            mx, my = 0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1])

            # 1. Check structural shear-wall coincidence first
            on_shear_wall: str | None = None
            for sw in shear_walls:
                if abs(seg_ux * sw.ux + seg_uy * sw.uy) < cos_tol:
                    continue
                nx, ny = -sw.uy, sw.ux
                d_mid = abs((mx - sw.p1[0]) * nx + (my - sw.p1[1]) * ny)
                if d_mid > max(0.5 * (thick_m + sw.thickness_m), 0.30):
                    continue
                t1 = ((p1[0] - sw.p1[0]) * sw.ux + (p1[1] - sw.p1[1]) * sw.uy) / sw.length_m
                t2 = ((p2[0] - sw.p1[0]) * sw.ux + (p2[1] - sw.p1[1]) * sw.uy) / sw.length_m
                ov0 = max(0.0, min(1.0, min(t1, t2)))
                ov1 = max(0.0, min(1.0, max(t1, t2)))
                if (ov1 - ov0) * sw.length_m >= 0.5 * seg_len:
                    on_shear_wall = sw.id
                    break
            if on_shear_wall is not None:
                plan.segments.append(
                    WallLoadSegmentResult(
                        p1_xy=p1,
                        p2_xy=p2,
                        thickness_m=thick_m,
                        layer=cand.layer,
                        assignment="skip_shear_wall",
                        target_id=on_shear_wall,
                        distance_m=0.0,
                        net_height_m=0.0,
                        load_kn_m=0.0,
                        reason=f"与结构剪力墙 {on_shear_wall} 重合，已跳过",
                    )
                )
                plan.skipped_shear_wall_count += 1
                continue

            # 2. Check parallel near-beam placement (<= beam_snap_tol_m, default 0.50 m)
            best_beam: tuple[float, _ActiveBeam2D, float, float] | None = None
            for bm in beams:
                if abs(seg_ux * bm.ux + seg_uy * bm.uy) < cos_tol:
                    continue
                nx, ny = -bm.uy, bm.ux
                d_mid = abs((mx - bm.p1[0]) * nx + (my - bm.p1[1]) * ny)
                d_p1 = abs((p1[0] - bm.p1[0]) * nx + (p1[1] - bm.p1[1]) * ny)
                d_p2 = abs((p2[0] - bm.p1[0]) * nx + (p2[1] - bm.p1[1]) * ny)
                if d_mid > cfg.beam_snap_tol_m or max(d_p1, d_p2) > cfg.beam_snap_tol_m + 0.05:
                    continue
                t_a = ((p1[0] - bm.p1[0]) * bm.ux + (p1[1] - bm.p1[1]) * bm.uy) / bm.length_m
                t_b = ((p2[0] - bm.p1[0]) * bm.ux + (p2[1] - bm.p1[1]) * bm.uy) / bm.length_m
                t0 = max(0.0, min(1.0, min(t_a, t_b)))
                t1 = max(0.0, min(1.0, max(t_a, t_b)))
                overlap_m = (t1 - t0) * bm.length_m
                if overlap_m < min(cfg.min_segment_len_m, 0.4 * seg_len) or (t1 - t0) <= 1e-3:
                    continue
                if best_beam is None or d_mid < best_beam[0]:
                    best_beam = (d_mid, bm, t0, t1)

            if best_beam is not None:
                d_mid, bm, t0, t1 = best_beam
                deduct = bm.height_m if cfg.deduct_beam_slab_height else 0.0
                net_h = max(0.10, story_height_m - deduct)
                q = _line_kn_m(thick_m, net_h, cfg)
                dist_i_r = round(t0, 4)
                dist_j_r = round(t1, 4)
                plan.beam_loads.append(
                    LineLoad(
                        member_id=bm.id,
                        pattern=cfg.pattern,
                        direction="gravity",
                        val_i=q,
                        val_j=q,
                        dist_i=dist_i_r,
                        dist_j=dist_j_r,
                        source_tag=cfg.source_tag,
                    )
                )
                plan.segments.append(
                    WallLoadSegmentResult(
                        p1_xy=p1,
                        p2_xy=p2,
                        thickness_m=thick_m,
                        layer=cand.layer,
                        assignment="beam",
                        target_id=bm.id,
                        distance_m=round(d_mid, 3),
                        net_height_m=round(net_h, 3),
                        load_kn_m=q,
                        dist_i=dist_i_r,
                        dist_j=dist_j_r,
                        reason=f"距梁 {bm.id} {d_mid * 1000:.0f} mm (≤ {cfg.beam_snap_tol_m * 1000:.0f} mm)",
                    )
                )
                plan.beam_count += 1
                total_w += q * ((dist_j_r - dist_i_r) * bm.length_m)
                continue

            # 3. Assign as slab-interior line load (> 500 mm or cross-beam)
            matched_slab: _ActiveSlab2D | None = next(
                (sl for sl in slabs if _point_in_or_on_slab(mx, my, sl)),
                None,
            )
            if matched_slab is not None:
                deduct = matched_slab.thickness_m if cfg.deduct_beam_slab_height else 0.0
                net_h = max(0.10, story_height_m - deduct)
                q = _line_kn_m(thick_m, net_h, cfg)
                plan.slab_line_loads.append(
                    SlabLineLoad(
                        area_id=matched_slab.id,
                        pattern=cfg.pattern,
                        direction="gravity",
                        p1=p1,
                        p2=p2,
                        val_i=q,
                        val_j=q,
                        width=round(thick_m, 4),
                        source_tag=cfg.source_tag,
                    )
                )
                plan.segments.append(
                    WallLoadSegmentResult(
                        p1_xy=p1,
                        p2_xy=p2,
                        thickness_m=thick_m,
                        layer=cand.layer,
                        assignment="slab",
                        target_id=matched_slab.id,
                        distance_m=None,
                        net_height_m=round(net_h, 3),
                        load_kn_m=q,
                        reason=f"落于楼板 {matched_slab.id} 内",
                    )
                )
                plan.slab_count += 1
                total_w += q * seg_len
            else:
                plan.segments.append(
                    WallLoadSegmentResult(
                        p1_xy=p1,
                        p2_xy=p2,
                        thickness_m=thick_m,
                        layer=cand.layer,
                        assignment="unmatched",
                        target_id=None,
                        distance_m=None,
                        net_height_m=0.0,
                        load_kn_m=0.0,
                        reason="未命中当前层梁或楼板（可能位于洞口/挑空外）",
                    )
                )
                plan.unmatched_count += 1

    plan.total_weight_kn = round(total_w, 2)
    return plan


def apply_arch_wall_load_plan(
    session: ModelEditSession,
    plane: WorkingPlane,
    plan: WallLoadPlan,
    config: ArchWallLoadConfig | None = None,
) -> tuple[int, int]:
    """Commit ``plan`` into ``session`` on ``plane`` (undoable, scoped to active story)."""
    cfg = config or ArchWallLoadConfig()
    scope_mids: set[str] | None = None
    scope_aids: set[str] | None = None

    stories = ensure_stories(session.model) if session.model.stories else []
    story = get_story_by_plane_z(session.model, plane.z_top_m) if stories else None
    if story is not None:
        node_map = {n.id: n for n in session.model.nodes}
        scope_mids = {
            m.id
            for m in session.model.members
            if _member_belongs_to_story(m, node_map, story, tol=DEFAULT_STORY_TOL_M)
        }
        scope_aids = {
            a.id
            for a in session.model.areas
            if _area_belongs_to_story(a, node_map, story, tol=DEFAULT_STORY_TOL_M)
        }

    replace_tag = cfg.source_tag if cfg.replace_existing_auto else None
    return session.apply_arch_wall_loads(
        list(plan.beam_loads),
        list(plan.slab_line_loads),
        pattern=cfg.pattern,
        replace_source_tag=replace_tag,
        scope_member_ids=scope_mids,
        scope_area_ids=scope_aids,
    )


__all__ = [
    "ArchWallLoadConfig",
    "WallLoadPlan",
    "WallLoadSegmentResult",
    "apply_arch_wall_load_plan",
    "extract_arch_wall_centerlines",
    "plan_arch_wall_loads",
    "suggest_arch_wall_layers",
]
