"""Vectorized VTK/PyVista glyph builders for nodes, supports, loads, and local axes."""

from __future__ import annotations

import math

import numpy as np
import pyvista as pv

from structai.usm import Member, Node, UsmModel, compute_csi_axes

_ARROW_SHAFTS_HEADS_TRIS = np.array(
    [
        # 4-sided shaft prism (vertices 0..3 at tail, 4..7 at neck)
        [0, 1, 5],
        [0, 5, 4],
        [1, 2, 6],
        [1, 6, 5],
        [2, 3, 7],
        [2, 7, 6],
        [3, 0, 4],
        [3, 4, 7],
        # 4-sided pyramid tip (vertices 8..11 at collar, 12 at apex)
        [8, 9, 12],
        [9, 10, 12],
        [10, 11, 12],
        [11, 8, 12],
    ],
    dtype=np.int64,
)

_PYRAMID_TRIS = np.array(
    [
        [0, 1, 2],
        [0, 2, 3],
        [0, 3, 4],
        [0, 4, 1],
        [1, 4, 3],
        [1, 3, 2],
    ],
    dtype=np.int64,
)


def _resolve_node_positions(
    nodes: list[Node],
    displaced_positions: dict[str, np.ndarray] | None,
) -> np.ndarray:
    if displaced_positions is None:
        return np.asarray([n.xyz for n in nodes], dtype=np.float32)
    return np.asarray(
        [displaced_positions.get(n.id, n.xyz) for n in nodes],
        dtype=np.float32,
    )


def build_nodes_cloud(
    nodes: list[Node],
    displaced_positions: dict[str, np.ndarray] | None = None,
) -> pv.PolyData | None:
    """Build a vertex cloud ``PolyData`` for all nodes with ``point_data['node_index']``."""
    if not nodes:
        return None
    pts = _resolve_node_positions(nodes, displaced_positions)
    count = len(nodes)
    verts = np.column_stack(
        [np.ones(count, dtype=np.int64), np.arange(count, dtype=np.int64)]
    ).ravel()
    cloud = pv.PolyData(pts, verts=verts)
    cloud.point_data["node_index"] = np.arange(count, dtype=np.int32)
    return cloud


def build_supports_glyphs(
    nodes: list[Node],
    span: float,
    displaced_positions: dict[str, np.ndarray] | None = None,
) -> pv.PolyData | None:
    """Build batched 4-sided support pyramids under all restrained nodes."""
    restrained = [(idx, n) for idx, n in enumerate(nodes) if any(n.restraint)]
    if not restrained:
        return None

    node_indices = np.asarray([idx for idx, _ in restrained], dtype=np.int32)
    apices = np.asarray(
        [
            displaced_positions.get(n.id, n.xyz) if displaced_positions is not None else n.xyz
            for _, n in restrained
        ],
        dtype=np.float32,
    )

    count = len(restrained)
    height = float(min(max(0.011 * max(span, 1e-3), 0.04), 0.85))
    if 2 <= count <= 1000:
        # Cap pyramid size by nearest-neighbor support spacing so adjacent glyphs never overlap.
        diffs = apices[:, None, :] - apices[None, :, :]
        dists = np.linalg.norm(diffs, axis=-1)
        np.fill_diagonal(dists, np.inf)
        min_spacing = float(np.min(dists))
        if np.isfinite(min_spacing) and min_spacing > 1e-6:
            height = min(height, 0.25 * min_spacing)
    height = float(max(height, 1e-3))
    half_w = 0.55 * height

    offsets = np.array(
        [
            [0.0, 0.0, 0.0],
            [-half_w, -half_w, -height],
            [half_w, -half_w, -height],
            [half_w, half_w, -height],
            [-half_w, half_w, -height],
        ],
        dtype=np.float32,
    )
    pts = (apices[:, None, :] + offsets[None, :, :]).reshape(-1, 3)

    base = (np.arange(count, dtype=np.int64) * 5)[:, None, None]
    tris = (base + _PYRAMID_TRIS[None, :, :]).reshape(-1, 3)
    faces = np.column_stack([np.full(len(tris), 3, dtype=np.int64), tris]).ravel()

    mesh = pv.PolyData(pts, faces)
    mesh.cell_data["node_index"] = np.repeat(node_indices, len(_PYRAMID_TRIS))
    return mesh


def _direction_vector(
    direction: str,
    local_axes: tuple[np.ndarray, np.ndarray, np.ndarray] | None,
) -> np.ndarray:
    key = direction.strip().lower()
    if key in ("gravity", "-z", "down"):
        return np.array([0.0, 0.0, -1.0], dtype=np.float64)
    if key in ("z", "+z", "global_z"):
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)
    if key in ("x", "+x", "global_x"):
        return np.array([1.0, 0.0, 0.0], dtype=np.float64)
    if key == "-x":
        return np.array([-1.0, 0.0, 0.0], dtype=np.float64)
    if key in ("y", "+y", "global_y"):
        return np.array([0.0, 1.0, 0.0], dtype=np.float64)
    if key == "-y":
        return np.array([0.0, -1.0, 0.0], dtype=np.float64)
    if local_axes is not None:
        if key in ("1", "local_1"):
            return local_axes[0]
        if key in ("2", "local_2"):
            return local_axes[1]
        if key in ("3", "local_3", "normal", "pressure"):
            return local_axes[2]
    return np.array([0.0, 0.0, -1.0], dtype=np.float64)


def _area_unit_normal(coords: np.ndarray) -> np.ndarray:
    if len(coords) < 3:
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)
    normal = np.zeros(3, dtype=np.float64)
    for i in range(len(coords)):
        c = coords[i]
        nxt = coords[(i + 1) % len(coords)]
        normal[0] += (c[1] - nxt[1]) * (c[2] + nxt[2])
        normal[1] += (c[2] - nxt[2]) * (c[0] + nxt[0])
        normal[2] += (c[0] - nxt[0]) * (c[1] + nxt[1])
    norm = float(np.linalg.norm(normal))
    if norm < 1e-12:
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)
    return normal / norm


def _resolve_active_pattern(model: UsmModel, active_pattern: str | None) -> str | None:
    pat_key = (active_pattern or "").strip().lower()
    if not pat_key:
        return None
    all_loads = (
        *model.loads.point,
        *model.loads.line,
        *model.loads.slab_line,
        *model.loads.area,
    )
    if any((getattr(ld, "pattern", "") or "").strip().lower() == pat_key for ld in all_loads):
        return pat_key
    return None


def _matches_pattern(load: object, resolved_pattern: str | None) -> bool:
    if resolved_pattern is None:
        return True
    return (getattr(load, "pattern", "") or "").strip().lower() == resolved_pattern


def _short_pattern_tag(pat: str) -> str:
    cleaned = pat.strip()
    upper = cleaned.upper()
    if upper in ("DEAD", "DL", "D"):
        return "D"
    if upper in ("LIVE", "LL", "L"):
        return "L"
    return cleaned[:4] or "L"


def _fmt_point_comp(axis: str, val: float) -> str:
    if abs(val - round(val)) < 0.05:
        rounded = int(round(val))
        if rounded != 0:
            return f"{axis}{rounded}"
        return f"{axis}{val:.2f}"
    return f"{axis}{val:.1f}"


def build_loads_glyphs(
    model: UsmModel,
    span: float,
    *,
    visible_member_ids: set[str] | None = None,
    visible_area_ids: set[str] | None = None,
    visible_node_ids: set[str] | None = None,
    active_pattern: str | None = None,
) -> pv.PolyData | None:
    """Build a single batched arrow mesh for point, line, and area loads."""
    node_map = {n.id: n for n in model.nodes}
    member_map = {m.id: m for m in model.members}
    area_map = {a.id: a for a in model.areas}
    resolved_pat = _resolve_active_pattern(model, active_pattern)

    targets: list[np.ndarray] = []
    vectors: list[np.ndarray] = []

    for pl in model.loads.point:
        if visible_node_ids is not None and pl.node_id not in visible_node_ids:
            continue
        if not _matches_pattern(pl, resolved_pat):
            continue
        node = node_map.get(pl.node_id)
        if node is None:
            continue
        vec = np.array([pl.forces[0], pl.forces[1], pl.forces[2]], dtype=np.float64)
        if float(np.linalg.norm(vec)) > 1e-9:
            targets.append(np.asarray(node.xyz, dtype=np.float64))
            vectors.append(vec)

    for ll in model.loads.line:
        if visible_member_ids is not None and ll.member_id not in visible_member_ids:
            continue
        if not _matches_pattern(ll, resolved_pat):
            continue
        mem = member_map.get(ll.member_id)
        if mem is None:
            continue
        ni = node_map.get(mem.i_node)
        nj = node_map.get(mem.j_node)
        if ni is None or nj is None:
            continue
        pi = np.asarray(ni.xyz, dtype=np.float64)
        pj = np.asarray(nj.xyz, dtype=np.float64)
        axes = mem.local_axes
        if axes is not None:
            loc = (
                np.asarray(axes.e1, dtype=np.float64),
                np.asarray(axes.e2, dtype=np.float64),
                np.asarray(axes.e3, dtype=np.float64),
            )
        else:
            comp = compute_csi_axes(pi, pj, mem.beta)
            loc = (
                np.asarray(comp.e1, dtype=np.float64),
                np.asarray(comp.e2, dtype=np.float64),
                np.asarray(comp.e3, dtype=np.float64),
            )
        dir_vec = _direction_vector(ll.direction, loc)
        d_i = float(ll.dist_i)
        d_j = float(ll.dist_j)
        v_i = float(ll.val_i)
        v_j = float(ll.val_j)
        if abs(d_j - d_i) < 1e-4:
            stations = [(d_i, v_i)]
        else:
            stations = [
                (d_i, v_i),
                (0.5 * (d_i + d_j), 0.5 * (v_i + v_j)),
                (d_j, v_j),
            ]
        for t, val in stations:
            vec = dir_vec * val
            if float(np.linalg.norm(vec)) > 1e-9:
                targets.append((1.0 - t) * pi + t * pj)
                vectors.append(vec)

    for al in model.loads.area:
        if visible_area_ids is not None and al.area_id not in visible_area_ids:
            continue
        if not _matches_pattern(al, resolved_pat):
            continue
        area = area_map.get(al.area_id)
        if area is None:
            continue
        coords = np.asarray(
            [node_map[nid].xyz for nid in area.node_ids if nid in node_map],
            dtype=np.float64,
        )
        if len(coords) < 3:
            continue
        centroid = coords.mean(axis=0)
        normal = _area_unit_normal(coords)
        dir_key = al.direction.strip().lower()
        if dir_key in ("normal", "local_3", "pressure"):
            dir_vec = normal
        else:
            dir_vec = _direction_vector(al.direction, (normal, normal, normal))
        pressure = float(getattr(al, "value", getattr(al, "pressure", 0.0)))
        vec = dir_vec * pressure
        if float(np.linalg.norm(vec)) > 1e-9:
            targets.append(centroid)
            vectors.append(vec)

    for sl in model.loads.slab_line:
        if visible_area_ids is not None and sl.area_id not in visible_area_ids:
            continue
        if not _matches_pattern(sl, resolved_pat):
            continue
        area = area_map.get(sl.area_id)
        if area is None:
            continue
        coords = np.asarray(
            [node_map[nid].xyz for nid in area.node_ids if nid in node_map],
            dtype=np.float64,
        )
        if len(coords) < 3:
            continue
        slab_z = float(coords[:, 2].mean())
        p1 = np.array([float(sl.p1[0]), float(sl.p1[1]), slab_z], dtype=np.float64)
        p2 = np.array([float(sl.p2[0]), float(sl.p2[1]), slab_z], dtype=np.float64)
        seg_len = float(np.linalg.norm(p2 - p1))
        if seg_len <= 1e-4:
            continue
        dir_vec = _direction_vector(
            sl.direction,
            (
                np.array([1.0, 0.0, 0.0], dtype=np.float64),
                np.array([0.0, 1.0, 0.0], dtype=np.float64),
                np.array([0.0, 0.0, 1.0], dtype=np.float64),
            ),
        )
        n_pts = max(3, min(5, int(math.ceil(seg_len / 1.5)) + 1))
        v_i, v_j = float(sl.val_i), float(sl.val_j)
        for k in range(n_pts):
            t = k / float(n_pts - 1)
            val = (1.0 - t) * v_i + t * v_j
            vec = dir_vec * val
            if float(np.linalg.norm(vec)) > 1e-9:
                targets.append((1.0 - t) * p1 + t * p2)
                vectors.append(vec)

    if not targets:
        return None

    tgt = np.asarray(targets, dtype=np.float64)
    vec_arr = np.asarray(vectors, dtype=np.float64)
    mags = np.linalg.norm(vec_arr, axis=1)
    u = vec_arr / mags[:, None]

    max_mag = max(float(np.max(mags)), 1e-9)
    safe_span = max(float(span), 1e-3)
    # Cap arrow length so large-span buildings (e.g. 150-200 m factories) do not
    # get buried under multi-story load arrows taller than the structure itself.
    max_arrow_len = float(min(1.25, max(0.45, 0.03 * safe_span)))
    lengths = max_arrow_len * (0.45 + 0.55 * (mags / max_mag))

    ref = np.where(
        np.abs(u[:, 0:1]) < 0.9,
        np.array([[1.0, 0.0, 0.0]], dtype=np.float64),
        np.array([[0.0, 1.0, 0.0]], dtype=np.float64),
    )
    v = np.cross(u, ref)
    v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
    w = np.cross(u, v)
    w /= np.maximum(np.linalg.norm(w, axis=1, keepdims=True), 1e-12)

    r_shaft = 0.035 * lengths[:, None]
    r_head = 0.10 * lengths[:, None]
    tail = tgt - lengths[:, None] * u
    neck = tgt - 0.25 * lengths[:, None] * u

    dv_s = r_shaft * v
    dw_s = r_shaft * w
    dv_h = r_head * v
    dw_h = r_head * w

    count = len(targets)
    verts = np.empty((count, 13, 3), dtype=np.float32)
    # Tail ring 0..3
    verts[:, 0, :] = tail - dv_s - dw_s
    verts[:, 1, :] = tail + dv_s - dw_s
    verts[:, 2, :] = tail + dv_s + dw_s
    verts[:, 3, :] = tail - dv_s + dw_s
    # Neck ring 4..7
    verts[:, 4, :] = neck - dv_s - dw_s
    verts[:, 5, :] = neck + dv_s - dw_s
    verts[:, 6, :] = neck + dv_s + dw_s
    verts[:, 7, :] = neck - dv_s + dw_s
    # Head collar ring 8..11
    verts[:, 8, :] = neck - dv_h - dw_h
    verts[:, 9, :] = neck + dv_h - dw_h
    verts[:, 10, :] = neck + dv_h + dw_h
    verts[:, 11, :] = neck - dv_h + dw_h
    # Apex 12
    verts[:, 12, :] = tgt

    base = (np.arange(count, dtype=np.int64) * 13)[:, None, None]
    tris = (base + _ARROW_SHAFTS_HEADS_TRIS[None, :, :]).reshape(-1, 3)
    faces = np.column_stack([np.full(len(tris), 3, dtype=np.int64), tris]).ravel()

    mesh = pv.PolyData(verts.reshape(-1, 3), faces)
    mesh.cell_data["load_mag"] = np.repeat(mags.astype(np.float32), len(_ARROW_SHAFTS_HEADS_TRIS))
    return mesh


def build_local_axes_glyphs(
    members: list[Member],
    node_map: dict[str, Node],
    span: float,
    max_members: int = 1000,
) -> pv.PolyData | None:
    """Build batched (e1, e2, e3) local axis segments at member midpoints."""
    valid = [m for m in members if m.i_node in node_map and m.j_node in node_map]
    if not valid or max_members <= 0:
        return None

    if len(valid) > max_members:
        pick = np.linspace(0, len(valid) - 1, max_members, dtype=int)
        valid = [valid[i] for i in pick]

    count = len(valid)
    p_i = np.asarray([node_map[m.i_node].xyz for m in valid], dtype=np.float32)
    p_j = np.asarray([node_map[m.j_node].xyz for m in valid], dtype=np.float32)
    mids = 0.5 * (p_i + p_j)

    e1_list: list[tuple[float, float, float]] = []
    e2_list: list[tuple[float, float, float]] = []
    e3_list: list[tuple[float, float, float]] = []
    for idx, mem in enumerate(valid):
        axes = mem.local_axes
        if axes is None:
            axes = compute_csi_axes(p_i[idx], p_j[idx], mem.beta)
        e1_list.append(axes.e1)
        e2_list.append(axes.e2)
        e3_list.append(axes.e3)

    e1 = np.asarray(e1_list, dtype=np.float32)
    e2 = np.asarray(e2_list, dtype=np.float32)
    e3 = np.asarray(e3_list, dtype=np.float32)

    # Scale local axes proportionally to each member's length with a compact upper cap
    # so large-span buildings (e.g. 200 m factories) never get cluttered by oversized triads.
    mem_lens = np.linalg.norm(p_j - p_i, axis=1)
    max_axis_len = float(min(0.85, max(0.30, 0.006 * max(span, 1e-3))))
    axis_lens = np.clip(0.12 * mem_lens, 0.08, max_axis_len).astype(np.float32)[:, None]

    pts = np.empty((count, 6, 3), dtype=np.float32)
    pts[:, 0, :] = mids
    pts[:, 1, :] = mids + axis_lens * e1
    pts[:, 2, :] = mids
    pts[:, 3, :] = mids + axis_lens * e2
    pts[:, 4, :] = mids
    pts[:, 5, :] = mids + axis_lens * e3

    seg_count = 3 * count
    lines = np.column_stack(
        [
            np.full(seg_count, 2, dtype=np.int64),
            np.arange(0, 2 * seg_count, 2, dtype=np.int64),
            np.arange(1, 2 * seg_count, 2, dtype=np.int64),
        ]
    ).ravel()

    mesh = pv.PolyData(pts.reshape(-1, 3), lines=lines)
    mesh.cell_data["axis_id"] = np.tile(np.array([1, 2, 3], dtype=np.int32), count)
    return mesh


def _thin_label_items(
    group: list[tuple[np.ndarray, str]],
    limit: int,
) -> list[tuple[np.ndarray, str]]:
    """Select up to *limit* spatially distributed load labels to avoid dense overlap."""
    if len(group) <= limit:
        return list(group)
    if limit <= 0:
        return []
    coords = np.asarray([item[0] for item in group], dtype=np.float64)
    mins = coords.min(axis=0)
    span = np.maximum(coords.max(axis=0) - mins, 1e-3)
    # Partition bounding box into coarse cells (~sqrt(limit) per horizontal axis)
    bins = max(2, int(np.ceil(np.sqrt(float(limit)))))
    cell_size = np.maximum(span / float(bins), 1.0)
    seen_cells: set[tuple[int, int, int]] = set()
    picked: list[tuple[np.ndarray, str]] = []
    picked_idx: set[int] = set()
    for idx, pt in enumerate(coords):
        key = (
            int((pt[0] - mins[0]) // cell_size[0]),
            int((pt[1] - mins[1]) // cell_size[1]),
            int((pt[2] - mins[2]) // cell_size[2]),
        )
        if key not in seen_cells:
            seen_cells.add(key)
            picked.append(group[idx])
            picked_idx.add(idx)
            if len(picked) >= limit:
                return picked
    # Fill any remaining budget evenly from unselected items
    rest_indices = [i for i in range(len(group)) if i not in picked_idx]
    need = limit - len(picked)
    if rest_indices and need > 0:
        pick = np.linspace(0, len(rest_indices) - 1, min(need, len(rest_indices)), dtype=int)
        for p in pick:
            picked.append(group[rest_indices[int(p)]])
    return picked


def build_load_labels(
    model: UsmModel,
    *,
    visible_member_ids: set[str] | None = None,
    visible_area_ids: set[str] | None = None,
    visible_node_ids: set[str] | None = None,
    active_pattern: str | None = None,
    max_labels: int = 80,
) -> tuple[np.ndarray, list[str]]:
    """Aggregate visible area, line, and point load annotations with pattern tags."""
    if max_labels <= 0:
        return np.empty((0, 3), dtype=np.float64), []

    node_map = {n.id: n for n in model.nodes}
    member_map = {m.id: m for m in model.members}
    area_map = {a.id: a for a in model.areas}
    resolved_pat = _resolve_active_pattern(model, active_pattern)

    area_agg: dict[str, tuple[np.ndarray, dict[str, float]]] = {}
    for al in model.loads.area:
        if visible_area_ids is not None and al.area_id not in visible_area_ids:
            continue
        if not _matches_pattern(al, resolved_pat):
            continue
        area = area_map.get(al.area_id)
        if area is None:
            continue
        coords = np.asarray(
            [node_map[nid].xyz for nid in area.node_ids if nid in node_map],
            dtype=np.float64,
        )
        if len(coords) < 3:
            continue
        pressure = float(getattr(al, "value", getattr(al, "pressure", 0.0)))
        if abs(pressure) <= 1e-9:
            continue
        tag = _short_pattern_tag(str(getattr(al, "pattern", "") or ""))
        if al.area_id not in area_agg:
            area_agg[al.area_id] = (coords.mean(axis=0), {})
        by_tag = area_agg[al.area_id][1]
        by_tag[tag] = by_tag.get(tag, 0.0) + pressure

    area_items: list[tuple[np.ndarray, str]] = []
    for centroid, by_tag in area_agg.values():
        parts = [f"{tag}:{val:.1f}" for tag, val in by_tag.items() if abs(val) > 1e-9]
        if parts:
            area_items.append((centroid, " ".join(parts)))

    line_agg: dict[str, tuple[list[np.ndarray], dict[str, float]]] = {}
    for ll in model.loads.line:
        if visible_member_ids is not None and ll.member_id not in visible_member_ids:
            continue
        if not _matches_pattern(ll, resolved_pat):
            continue
        mem = member_map.get(ll.member_id)
        if mem is None:
            continue
        ni = node_map.get(mem.i_node)
        nj = node_map.get(mem.j_node)
        if ni is None or nj is None:
            continue
        val = 0.5 * (float(ll.val_i) + float(ll.val_j))
        if abs(val) <= 1e-9:
            continue
        pi = np.asarray(ni.xyz, dtype=np.float64)
        pj = np.asarray(nj.xyz, dtype=np.float64)
        t_mid = 0.5 * (float(ll.dist_i) + float(ll.dist_j))
        pos = (1.0 - t_mid) * pi + t_mid * pj
        tag = _short_pattern_tag(str(getattr(ll, "pattern", "") or ""))
        if ll.member_id not in line_agg:
            line_agg[ll.member_id] = ([], {})
        line_agg[ll.member_id][0].append(pos)
        by_tag = line_agg[ll.member_id][1]
        by_tag[tag] = by_tag.get(tag, 0.0) + val

    line_items: list[tuple[np.ndarray, str]] = []
    for pos_list, by_tag in line_agg.values():
        parts = [f"{tag}:{val:.1f}" for tag, val in by_tag.items() if abs(val) > 1e-9]
        if parts:
            line_items.append((np.mean(pos_list, axis=0), " ".join(parts)))

    for sl in model.loads.slab_line:
        if visible_area_ids is not None and sl.area_id not in visible_area_ids:
            continue
        if not _matches_pattern(sl, resolved_pat):
            continue
        area = area_map.get(sl.area_id)
        if area is None:
            continue
        coords = [node_map[nid].xyz for nid in area.node_ids if nid in node_map]
        if len(coords) < 3:
            continue
        val = 0.5 * (float(sl.val_i) + float(sl.val_j))
        if abs(val) <= 1e-9:
            continue
        slab_z = sum(float(c[2]) for c in coords) / len(coords)
        pos = np.array(
            [0.5 * (float(sl.p1[0]) + float(sl.p2[0])), 0.5 * (float(sl.p1[1]) + float(sl.p2[1])), slab_z],
            dtype=np.float64,
        )
        tag = _short_pattern_tag(str(getattr(sl, "pattern", "") or ""))
        line_items.append((pos, f"{tag}:{val:.1f}kN/m"))

    point_agg: dict[str, tuple[np.ndarray, dict[str, list[float]]]] = {}
    for pl in model.loads.point:
        if visible_node_ids is not None and pl.node_id not in visible_node_ids:
            continue
        if not _matches_pattern(pl, resolved_pat):
            continue
        node = node_map.get(pl.node_id)
        if node is None:
            continue
        fx = float(pl.forces[0]) if len(pl.forces) > 0 else 0.0
        fy = float(pl.forces[1]) if len(pl.forces) > 1 else 0.0
        fz = float(pl.forces[2]) if len(pl.forces) > 2 else 0.0
        if abs(fx) <= 1e-9 and abs(fy) <= 1e-9 and abs(fz) <= 1e-9:
            continue
        tag = _short_pattern_tag(str(getattr(pl, "pattern", "") or ""))
        if pl.node_id not in point_agg:
            point_agg[pl.node_id] = (np.asarray(node.xyz, dtype=np.float64), {})
        by_tag = point_agg[pl.node_id][1]
        acc = by_tag.setdefault(tag, [0.0, 0.0, 0.0])
        acc[0] += fx
        acc[1] += fy
        acc[2] += fz

    point_items: list[tuple[np.ndarray, str]] = []
    for pos, by_tag in point_agg.values():
        tag_parts: list[str] = []
        for tag, comps in by_tag.items():
            comp_parts = [
                _fmt_point_comp(axis, val)
                for axis, val in zip(("Fx", "Fy", "Fz"), comps)
                if abs(val) > 1e-9
            ]
            if comp_parts:
                tag_parts.append(f"{tag}:{','.join(comp_parts)}")
        if tag_parts:
            point_items.append((pos, " ".join(tag_parts)))

    selected: list[tuple[np.ndarray, str]] = []
    remaining = int(max_labels)
    for group in (area_items, line_items, point_items):
        if remaining <= 0:
            break
        chosen = _thin_label_items(group, remaining)
        selected.extend(chosen)
        remaining -= len(chosen)

    if not selected:
        return np.empty((0, 3), dtype=np.float64), []
    positions = np.asarray([item[0] for item in selected], dtype=np.float64)
    texts = [item[1] for item in selected]
    return positions, texts


__all__ = [
    "build_load_labels",
    "build_loads_glyphs",
    "build_local_axes_glyphs",
    "build_nodes_cloud",
    "build_supports_glyphs",
]
