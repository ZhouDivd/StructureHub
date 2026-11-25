"""Vectorized PyVista scene assembly across all 5 StructAI viewer modes."""

from __future__ import annotations

import math

import numpy as np
import pyvista as pv

from structai.usm import Area, Member, Node, Section, UsmModel, compute_csi_axes, parse_section
from structai.viewer.diagrams import (
    FORCE_UNITS,
    build_force_diagrams,
    compute_member_utilization,
)
from structai.viewer.glyphs import (
    build_loads_glyphs,
    build_local_axes_glyphs,
    build_nodes_cloud,
    build_supports_glyphs,
)
from structai.viewer.state import (
    DisplayOptions,
    SceneBuildResult,
    ViewerFilter,
    ViewerMode,
    compute_model_bounds,
    extract_story_elevations,
    filter_areas,
    filter_members,
    infer_member_story,
    model_characteristic_span,
    resolve_default_case,
)

ROLE_CODES: dict[str, int] = {
    "column": 0,
    "beam": 1,
    "brace": 2,
    "truss": 3,
    "other": 4,
}

AREA_TYPE_CODES: dict[str, int] = {
    "slab": 0,
    "wall": 1,
    "membrane": 2,
}

_BOX_QUAD_TEMPLATE = np.array(
    [
        [0, 3, 2, 1],
        [4, 5, 6, 7],
        [0, 1, 5, 4],
        [1, 2, 6, 5],
        [2, 3, 7, 6],
        [3, 0, 4, 7],
    ],
    dtype=np.int64,
)


def hermite_deformed_curve(
    p1: np.ndarray,
    p2: np.ndarray,
    d1: np.ndarray,
    r1: np.ndarray,
    d2: np.ndarray,
    r2: np.ndarray,
    n_pts: int = 9,
    scale: float = 1.0,
) -> np.ndarray:
    """Evaluate cubic Hermite deformed centerline points between ``p1`` and ``p2``."""
    p1_arr = np.asarray(p1, dtype=np.float64)
    p2_arr = np.asarray(p2, dtype=np.float64)
    d1_arr = np.asarray(d1, dtype=np.float64)
    r1_arr = np.asarray(r1, dtype=np.float64)
    d2_arr = np.asarray(d2, dtype=np.float64)
    r2_arr = np.asarray(r2, dtype=np.float64)

    diff = p2_arr - p1_arr
    length = float(np.linalg.norm(diff))
    if length < 1e-9:
        return np.repeat(p1_arr[None, :], n_pts, axis=0)

    e1 = diff / length
    slope1 = np.cross(r1_arr, e1) * length
    slope2 = np.cross(r2_arr, e1) * length

    t = np.linspace(0.0, 1.0, n_pts, dtype=np.float64)[:, None]
    h00 = 2.0 * t**3 - 3.0 * t**2 + 1.0
    h10 = t**3 - 2.0 * t**2 + t
    h01 = -2.0 * t**3 + 3.0 * t**2
    h11 = t**3 - t**2

    u = h00 * d1_arr + h10 * slope1 + h01 * d2_arr + h11 * slope2
    return (1.0 - t) * p1_arr + t * p2_arr + float(scale) * u


def _resolve_section_hb(
    section_id: str,
    section_map: dict[str, Section],
    cache: dict[str, tuple[float, float]],
) -> tuple[float, float]:
    cached = cache.get(section_id)
    if cached is not None:
        return cached

    sec = section_map.get(section_id)
    if sec is None:
        try:
            sec = parse_section(section_id, "DEFAULT")
        except ValueError:
            cache[section_id] = (0.35, 0.35)
            return (0.35, 0.35)

    dims = sec.dims
    shape = sec.shape.strip().lower()
    if shape == "pipe":
        od = float(dims.get("od", dims.get("d", 0.35)))
        hb = (max(od, 0.02), max(od, 0.02))
    elif shape == "i_section":
        h = float(dims.get("h", 0.35))
        b = float(dims.get("bf", dims.get("b", 0.25)))
        hb = (max(h, 0.02), max(b, 0.02))
    else:
        h = float(dims.get("h", dims.get("t3", 0.35)))
        b = float(dims.get("b", dims.get("t2", 0.35)))
        hb = (max(h, 0.02), max(b, 0.02))

    cache[section_id] = hb
    return hb


def build_extruded_members_mesh(
    members: list[Member],
    node_map: dict[str, Node],
    section_map: dict[str, Section],
    displaced_positions: dict[str, np.ndarray] | None = None,
    scalar_values: np.ndarray | None = None,
    scalar_name: str = "role_code",
) -> pv.PolyData | None:
    """Build a single vectorized extruded box mesh for all frame members."""
    valid_indices: list[int] = []
    valid_members: list[Member] = []
    for idx, mem in enumerate(members):
        if mem.i_node in node_map and mem.j_node in node_map:
            valid_indices.append(idx)
            valid_members.append(mem)

    if not valid_members:
        return None

    m_count = len(valid_members)
    if displaced_positions is None:
        p_i = np.asarray([node_map[m.i_node].xyz for m in valid_members], dtype=np.float32)
        p_j = np.asarray([node_map[m.j_node].xyz for m in valid_members], dtype=np.float32)
    else:
        p_i = np.asarray(
            [displaced_positions.get(m.i_node, node_map[m.i_node].xyz) for m in valid_members],
            dtype=np.float32,
        )
        p_j = np.asarray(
            [displaced_positions.get(m.j_node, node_map[m.j_node].xyz) for m in valid_members],
            dtype=np.float32,
        )

    e2_list: list[tuple[float, float, float]] = []
    e3_list: list[tuple[float, float, float]] = []
    hb_cache: dict[str, tuple[float, float]] = {}
    h_vals = np.empty(m_count, dtype=np.float32)
    b_vals = np.empty(m_count, dtype=np.float32)
    role_codes = np.empty(m_count, dtype=np.float32)

    for k, mem in enumerate(valid_members):
        axes = mem.local_axes
        if axes is None:
            axes = compute_csi_axes(p_i[k], p_j[k], mem.beta)
        e2_list.append(axes.e2)
        e3_list.append(axes.e3)
        h_v, b_v = _resolve_section_hb(mem.section_id, section_map, hb_cache)
        h_vals[k] = h_v
        b_vals[k] = b_v
        role_codes[k] = float(ROLE_CODES.get(mem.role.lower(), 4))

    e2 = np.asarray(e2_list, dtype=np.float32)
    e3 = np.asarray(e3_list, dtype=np.float32)

    hh = (0.5 * h_vals)[:, None] * e2
    hb = (0.5 * b_vals)[:, None] * e3

    pts = np.empty((m_count, 8, 3), dtype=np.float32)
    pts[:, 0, :] = p_i - hh - hb
    pts[:, 1, :] = p_i + hh - hb
    pts[:, 2, :] = p_i + hh + hb
    pts[:, 3, :] = p_i - hh + hb
    pts[:, 4, :] = p_j - hh - hb
    pts[:, 5, :] = p_j + hh - hb
    pts[:, 6, :] = p_j + hh + hb
    pts[:, 7, :] = p_j - hh + hb

    base_offsets = (np.arange(m_count, dtype=np.int64) * 8)[:, None, None]
    quads = (base_offsets + _BOX_QUAD_TEMPLATE[None, :, :]).reshape(-1, 4)
    faces = np.column_stack([np.full(6 * m_count, 4, dtype=np.int64), quads])

    mesh = pv.PolyData(pts.reshape(-1, 3), faces.ravel())
    idx_arr = np.asarray(valid_indices, dtype=np.int32)
    mesh.cell_data["member_index"] = np.repeat(idx_arr, 6)
    mesh.cell_data["role_code"] = np.repeat(role_codes, 6)

    if scalar_values is not None and scalar_name and scalar_name != "role_code":
        vals = np.asarray(scalar_values, dtype=np.float32)
        if len(vals) == len(members):
            vals = vals[idx_arr]
        if len(vals) == m_count:
            mesh.cell_data[scalar_name] = np.repeat(vals, 6)

    return mesh


def build_member_lines_mesh(
    members: list[Member],
    node_map: dict[str, Node],
    displaced_vectors: dict[str, tuple[np.ndarray, np.ndarray]] | None = None,
    scale: float = 1.0,
    n_pts: int = 9,
    scalar_per_node: dict[str, float] | None = None,
    scalar_per_member: np.ndarray | None = None,
    scalar_name: str = "",
) -> pv.PolyData | None:
    """Build vectorized straight or Hermite-curved centerline polylines for ``members``."""
    valid_indices: list[int] = []
    valid_members: list[Member] = []
    for idx, mem in enumerate(members):
        if mem.i_node in node_map and mem.j_node in node_map:
            valid_indices.append(idx)
            valid_members.append(mem)

    if not valid_members:
        return None

    m_count = len(valid_members)
    idx_arr = np.asarray(valid_indices, dtype=np.int32)

    if displaced_vectors is None:
        p_i = np.asarray([node_map[m.i_node].xyz for m in valid_members], dtype=np.float32)
        p_j = np.asarray([node_map[m.j_node].xyz for m in valid_members], dtype=np.float32)
        pts = np.empty((m_count, 2, 3), dtype=np.float32)
        pts[:, 0, :] = p_i
        pts[:, 1, :] = p_j
        lines = np.column_stack(
            [
                np.full(m_count, 2, dtype=np.int64),
                np.arange(0, 2 * m_count, 2, dtype=np.int64),
                np.arange(1, 2 * m_count, 2, dtype=np.int64),
            ]
        ).ravel()

        mesh = pv.PolyData(pts.reshape(-1, 3), lines=lines)
        mesh.cell_data["member_index"] = idx_arr

        if scalar_per_member is not None and scalar_name:
            vals = np.asarray(scalar_per_member, dtype=np.float32)
            if len(vals) == len(members):
                vals = vals[idx_arr]
            if len(vals) == m_count:
                mesh.cell_data[scalar_name] = vals
        if scalar_per_node is not None and scalar_name:
            node_scalars = np.empty((m_count, 2), dtype=np.float32)
            node_scalars[:, 0] = [float(scalar_per_node.get(m.i_node, 0.0)) for m in valid_members]
            node_scalars[:, 1] = [float(scalar_per_node.get(m.j_node, 0.0)) for m in valid_members]
            mesh.point_data[scalar_name] = node_scalars.reshape(-1)
        return mesh

    zero3 = np.zeros(3, dtype=np.float64)
    p1 = np.asarray([node_map[m.i_node].xyz for m in valid_members], dtype=np.float64)
    p2 = np.asarray([node_map[m.j_node].xyz for m in valid_members], dtype=np.float64)
    d1 = np.asarray(
        [displaced_vectors.get(m.i_node, (zero3, zero3))[0] for m in valid_members],
        dtype=np.float64,
    )
    r1 = np.asarray(
        [displaced_vectors.get(m.i_node, (zero3, zero3))[1] for m in valid_members],
        dtype=np.float64,
    )
    d2 = np.asarray(
        [displaced_vectors.get(m.j_node, (zero3, zero3))[0] for m in valid_members],
        dtype=np.float64,
    )
    r2 = np.asarray(
        [displaced_vectors.get(m.j_node, (zero3, zero3))[1] for m in valid_members],
        dtype=np.float64,
    )

    diff = p2 - p1
    lengths = np.linalg.norm(diff, axis=1, keepdims=True)
    safe_len = np.maximum(lengths, 1e-9)
    e1 = diff / safe_len
    slope1 = np.cross(r1, e1) * lengths
    slope2 = np.cross(r2, e1) * lengths

    t = np.linspace(0.0, 1.0, n_pts, dtype=np.float64)[None, :, None]
    h00 = 2.0 * t**3 - 3.0 * t**2 + 1.0
    h10 = t**3 - 2.0 * t**2 + t
    h01 = -2.0 * t**3 + 3.0 * t**2
    h11 = t**3 - t**2

    u = (
        h00 * d1[:, None, :]
        + h10 * slope1[:, None, :]
        + h01 * d2[:, None, :]
        + h11 * slope2[:, None, :]
    )
    pts = (
        ((1.0 - t) * p1[:, None, :] + t * p2[:, None, :] + float(scale) * u)
        .reshape(-1, 3)
        .astype(np.float32)
    )

    poly_indices = np.arange(m_count * n_pts, dtype=np.int64).reshape(m_count, n_pts)
    lines = np.column_stack([np.full(m_count, n_pts, dtype=np.int64), poly_indices]).ravel()

    mesh = pv.PolyData(pts, lines=lines)
    mesh.cell_data["member_index"] = idx_arr

    if scalar_name:
        if scalar_name == "disp_mm":
            mesh.point_data[scalar_name] = (
                (np.linalg.norm(u, axis=2) * 1000.0).reshape(-1).astype(np.float32)
            )
        elif scalar_name == "mode_amp":
            mesh.point_data[scalar_name] = np.linalg.norm(u, axis=2).reshape(-1).astype(np.float32)
        elif scalar_per_node is not None:
            s_i = np.asarray(
                [float(scalar_per_node.get(m.i_node, 0.0)) for m in valid_members],
                dtype=np.float32,
            )
            s_j = np.asarray(
                [float(scalar_per_node.get(m.j_node, 0.0)) for m in valid_members],
                dtype=np.float32,
            )
            t_flat = np.linspace(0.0, 1.0, n_pts, dtype=np.float32)[None, :]
            mesh.point_data[scalar_name] = (
                (1.0 - t_flat) * s_i[:, None] + t_flat * s_j[:, None]
            ).reshape(-1)

    return mesh


def build_areas_mesh(
    areas: list[Area],
    node_map: dict[str, Node],
    displaced_positions: dict[str, np.ndarray] | None = None,
    scalar_per_node: dict[str, float] | None = None,
    scalar_name: str = "disp_mm",
) -> pv.PolyData | None:
    """Build polygon surface mesh for shell ``Area`` elements."""
    if not areas:
        return None

    used_nodes: dict[str, int] = {}
    pts_list: list[np.ndarray] = []
    scalar_list: list[float] = []
    face_tokens: list[int] = []
    area_indices: list[int] = []
    area_type_codes: list[int] = []

    for idx, area in enumerate(areas):
        if len(area.node_ids) < 3 or any(nid not in node_map for nid in area.node_ids):
            continue
        poly_ids: list[int] = []
        for nid in area.node_ids:
            pt_idx = used_nodes.get(nid)
            if pt_idx is None:
                pt_idx = len(pts_list)
                used_nodes[nid] = pt_idx
                pos = (
                    displaced_positions.get(nid, node_map[nid].xyz)
                    if displaced_positions
                    else node_map[nid].xyz
                )
                pts_list.append(np.asarray(pos, dtype=np.float32))
                if scalar_per_node is not None:
                    scalar_list.append(float(scalar_per_node.get(nid, 0.0)))
            poly_ids.append(pt_idx)

        face_tokens.append(len(poly_ids))
        face_tokens.extend(poly_ids)
        area_indices.append(idx)
        area_type_codes.append(AREA_TYPE_CODES.get(area.type.lower(), 0))

    if not area_indices:
        return None

    mesh = pv.PolyData(np.asarray(pts_list, dtype=np.float32), np.asarray(face_tokens, dtype=np.int64))
    mesh.cell_data["area_index"] = np.asarray(area_indices, dtype=np.int32)
    mesh.cell_data["area_type_code"] = np.asarray(area_type_codes, dtype=np.int32)
    if scalar_per_node is not None and scalar_name:
        mesh.point_data[scalar_name] = np.asarray(scalar_list, dtype=np.float32)
    return mesh


def _safe_story_elevations(model: UsmModel) -> list[tuple[str, float]]:
    if model.results is not None:
        return extract_story_elevations(model)
    if not model.nodes:
        return []
    zs = sorted(float(n.xyz[2]) for n in model.nodes)
    clusters: list[float] = []
    for z in zs:
        if not clusters or abs(z - clusters[-1]) > 0.05:
            clusters.append(z)
        else:
            clusters[-1] = 0.5 * (clusters[-1] + z)
    if len(clusters) > 1:
        positive = [z for z in clusters if z > clusters[0] + 0.05]
        return [(f"Story{i}", z) for i, z in enumerate(positive, start=1)]
    return [("Level1", clusters[0])]


def _safe_resolve_case(model: UsmModel, requested: str) -> str:
    if model.results is not None:
        return resolve_default_case(model, requested)
    return requested or ""


def _lookup_modal_displacements(
    model: UsmModel,
    modal_index: int,
) -> dict[str, tuple[np.ndarray, np.ndarray]] | None:
    if model.results is None or not model.results.node_displacements:
        return None
    candidates = [
        f"MODE_{modal_index}",
        f"Modal_{modal_index}",
        f"Mode_{modal_index}",
        f"MODAL_{modal_index}",
        f"MODE{modal_index}",
    ]
    lower_map = {k.lower(): k for k in model.results.node_displacements}
    matched_key = None
    for cand in candidates:
        if cand in model.results.node_displacements:
            matched_key = cand
            break
        if cand.lower() in lower_map:
            matched_key = lower_map[cand.lower()]
            break

    if matched_key is None:
        return None

    raw = model.results.node_displacements[matched_key]
    if not raw:
        return None

    vectors: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    peak = 0.0
    for nid, d in raw.items():
        u = np.array([d.u1, d.u2, d.u3], dtype=np.float64)
        r = np.array([d.r1, d.r2, d.r3], dtype=np.float64)
        peak = max(peak, float(np.linalg.norm(u)))
        vectors[nid] = (u, r)

    if peak > 1e-12:
        vectors = {nid: (u / peak, r / peak) for nid, (u, r) in vectors.items()}
    return vectors


def _synthesize_modal_displacements(
    nodes: list[Node],
    bounds: tuple[float, float, float, float, float, float],
    modal_index: int,
) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    k = max(1, int(modal_index))
    z_min, z_max = bounds[4], bounds[5]
    height = max(z_max - z_min, 1e-6)
    cx = 0.5 * (bounds[0] + bounds[1])
    cy = 0.5 * (bounds[2] + bounds[3])

    raw_vecs: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    peak = 0.0
    for n in nodes:
        x, y, z = float(n.xyz[0]), float(n.xyz[1]), float(n.xyz[2])
        zn = max(0.0, min(1.0, (z - z_min) / height))
        if k == 1:
            amp = math.sin(0.5 * math.pi * zn)
            slope = (0.5 * math.pi / height) * math.cos(0.5 * math.pi * zn)
            u = np.array([amp, 0.0, 0.0], dtype=np.float64)
            r = np.array([0.0, slope, 0.0], dtype=np.float64)
        elif k == 2:
            amp = math.sin(0.5 * math.pi * zn)
            slope = (0.5 * math.pi / height) * math.cos(0.5 * math.pi * zn)
            u = np.array([0.0, amp, 0.0], dtype=np.float64)
            r = np.array([-slope, 0.0, 0.0], dtype=np.float64)
        elif k == 3:
            dx = x - cx
            dy = y - cy
            u = zn * np.array([-dy, dx, 0.0], dtype=np.float64)
            r = np.array([0.0, 0.0, zn], dtype=np.float64)
        else:
            harmonic = k - 2
            amp = math.sin(harmonic * math.pi * zn)
            slope = (harmonic * math.pi / height) * math.cos(harmonic * math.pi * zn)
            u = np.array([amp, 0.0, 0.0], dtype=np.float64)
            r = np.array([0.0, slope, 0.0], dtype=np.float64)

        peak = max(peak, float(np.linalg.norm(u)))
        raw_vecs[n.id] = (u, r)

    if peak > 1e-12:
        return {nid: (u / peak, r / peak) for nid, (u, r) in raw_vecs.items()}
    return raw_vecs


def build_scene(
    model: UsmModel,
    options: DisplayOptions | None = None,
    flt: ViewerFilter | None = None,
) -> SceneBuildResult:
    """Assemble PyVista datasets and scalar metadata for the active viewer mode."""
    opts = options or DisplayOptions()
    elevations = _safe_story_elevations(model)
    node_map = {n.id: n for n in model.nodes}
    section_map = {s.id: s for s in model.sections}
    material_map = {m.id: m for m in model.materials}

    bounds = compute_model_bounds(model)
    span = model_characteristic_span(bounds)

    members = [
        m
        for m in filter_members(model, flt, story_elevations=elevations)
        if m.i_node in node_map and m.j_node in node_map
    ]
    areas = [
        a
        for a in filter_areas(model, flt, story_elevations=elevations)
        if all(nid in node_map for nid in a.node_ids)
    ]
    member_id_to_index = {m.id: i for i, m in enumerate(members)}
    case_used = _safe_resolve_case(model, opts.case_name)

    result = SceneBuildResult(
        member_ids_rendered=[m.id for m in members],
        area_ids_rendered=[a.id for a in areas],
        node_ids_rendered=[n.id for n in model.nodes],
        case_used=case_used,
    )

    displaced_positions: dict[str, np.ndarray] | None = None
    use_extruded_contour = opts.show_extruded_sections and not opts.single_line_contours

    if opts.mode == ViewerMode.MODEL:
        color_by = getattr(opts, "color_by", None)
        color_by_val = getattr(color_by, "value", str(color_by or "role"))

        if color_by_val == "role":
            scalar_arr = np.asarray(
                [float(ROLE_CODES.get(m.role.lower(), 4)) for m in members],
                dtype=np.float32,
            )
            scalar_key = "role_code"
            result.scalar_name = scalar_key
            result.scalar_title = "Section Role"
            result.scalar_range = (0.0, 4.0)
        elif color_by_val == "dc_band":
            dc_bands = [
                ("< 0.50", "#16a34a"),
                ("0.50 - 0.75", "#65a30d"),
                ("0.75 - 0.90", "#eab308"),
                ("0.90 - 1.00", "#f97316"),
                ("> 1.00", "#dc2626"),
            ]
            codes: list[float] = []
            for m in members:
                dc = compute_member_utilization(
                    model,
                    m,
                    case_used,
                    section_map=section_map,
                    material_map=material_map,
                )
                if dc < 0.50:
                    codes.append(0.0)
                elif dc < 0.75:
                    codes.append(1.0)
                elif dc < 0.90:
                    codes.append(2.0)
                elif dc <= 1.00:
                    codes.append(3.0)
                else:
                    codes.append(4.0)
            scalar_arr = np.asarray(codes, dtype=np.float32)
            scalar_key = "category_code"
            result.scalar_name = scalar_key
            result.scalar_title = "应力比区间 / D/C Band"
            result.scalar_range = (0.0, float(len(dc_bands) - 1))
            result.categorical_entries = list(dc_bands)
        else:
            palette = (
                "#2563eb",
                "#ea580c",
                "#16a34a",
                "#9333ea",
                "#0891b2",
                "#dc2626",
                "#ca8a04",
                "#db2777",
                "#4f46e5",
                "#059669",
                "#d97706",
                "#64748b",
            )
            labels: list[str] = []
            for m in members:
                if color_by_val == "section":
                    lbl = m.section_id or "Unknown"
                elif color_by_val == "material":
                    sec = section_map.get(m.section_id)
                    lbl = (sec.material_id if sec is not None else "") or "Unknown"
                else:
                    lbl = infer_member_story(m, node_map, elevations) or "Base/Other"
                labels.append(lbl)
            unique_labels = list(dict.fromkeys(labels)) or ["Default"]
            label_to_idx = {lbl: i for i, lbl in enumerate(unique_labels)}
            scalar_arr = np.asarray(
                [float(label_to_idx[lbl]) for lbl in labels],
                dtype=np.float32,
            )
            scalar_key = "category_code"
            title_map = {
                "section": "截面 / Section",
                "material": "材料 / Material",
                "story": "楼层 / Story",
            }
            result.scalar_name = scalar_key
            result.scalar_title = title_map.get(color_by_val, "属性 / Attribute")
            result.scalar_range = (0.0, float(max(len(unique_labels) - 1, 1)))
            result.categorical_entries = [
                (lbl, palette[i % len(palette)]) for i, lbl in enumerate(unique_labels)
            ]

        result.member_lines = build_member_lines_mesh(
            members,
            node_map,
            scalar_per_member=scalar_arr,
            scalar_name=scalar_key,
        )
        if opts.show_extruded_sections:
            result.member_solids = build_extruded_members_mesh(
                members,
                node_map,
                section_map,
                scalar_values=scalar_arr,
                scalar_name=scalar_key,
            )
        if opts.show_areas:
            result.area_surface = build_areas_mesh(areas, node_map)

    elif opts.mode == ViewerMode.DEFORMED:
        raw_disp = (
            model.results.node_displacements.get(case_used, {})
            if model.results is not None and case_used
            else {}
        )
        disp_vectors: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        disp_mm_map: dict[str, float] = {}
        max_disp_m = 0.0
        for nid, d in raw_disp.items():
            u = np.array([d.u1, d.u2, d.u3], dtype=np.float64)
            r = np.array([d.r1, d.r2, d.r3], dtype=np.float64)
            mag = float(np.linalg.norm(u))
            max_disp_m = max(max_disp_m, mag)
            disp_vectors[nid] = (u, r)
            disp_mm_map[nid] = mag * 1000.0

        auto_scale = (
            (0.06 * span) / max(max_disp_m, 1e-9) if max_disp_m > 1e-12 else 1.0
        ) if opts.scale_factor is None else float(opts.scale_factor)
        auto_scale = auto_scale * float(getattr(opts, "animation_factor", 1.0))

        zero3 = np.zeros(3, dtype=np.float64)
        displaced_positions = {
            n.id: np.asarray(n.xyz, dtype=np.float64) + auto_scale * disp_vectors.get(n.id, (zero3, zero3))[0]
            for n in model.nodes
        }

        max_disp_mm = max_disp_m * 1000.0
        result.auto_scale_used = auto_scale
        result.max_displacement_mm = max_disp_mm
        result.scalar_name = "disp_mm"
        result.scalar_title = "Disp (mm)"
        result.scalar_range = (0.0, max(max_disp_mm, 1e-6))

        result.member_lines = build_member_lines_mesh(
            members,
            node_map,
            displaced_vectors=disp_vectors,
            scale=auto_scale,
            n_pts=9,
            scalar_per_node=disp_mm_map,
            scalar_name="disp_mm",
        )
        if use_extruded_contour:
            mem_disp = np.asarray(
                [max(disp_mm_map.get(m.i_node, 0.0), disp_mm_map.get(m.j_node, 0.0)) for m in members],
                dtype=np.float32,
            )
            result.member_solids = build_extruded_members_mesh(
                members,
                node_map,
                section_map,
                displaced_positions=displaced_positions,
                scalar_values=mem_disp,
                scalar_name="disp_mm",
            )
        if opts.show_undeformed_ghost:
            result.ghost_lines = build_member_lines_mesh(members, node_map)
        if opts.show_areas:
            result.area_surface = build_areas_mesh(
                areas,
                node_map,
                displaced_positions=displaced_positions,
                scalar_per_node=disp_mm_map,
                scalar_name="disp_mm",
            )

    elif opts.mode == ViewerMode.MODAL:
        k = max(1, int(opts.modal_index))
        modal_vectors = _lookup_modal_displacements(model, k)
        if modal_vectors is None:
            modal_vectors = _synthesize_modal_displacements(model.nodes, bounds, k)

        auto_scale = 0.06 * span if opts.scale_factor is None else float(opts.scale_factor)
        auto_scale = auto_scale * float(getattr(opts, "animation_factor", 1.0))
        zero3 = np.zeros(3, dtype=np.float64)
        amp_map: dict[str, float] = {
            n.id: float(np.linalg.norm(modal_vectors.get(n.id, (zero3, zero3))[0]))
            for n in model.nodes
        }
        displaced_positions = {
            n.id: (
                np.asarray(n.xyz, dtype=np.float64)
                + auto_scale * modal_vectors.get(n.id, (zero3, zero3))[0]
            )
            for n in model.nodes
        }

        result.auto_scale_used = auto_scale
        result.scalar_name = "mode_amp"
        result.scalar_title = f"Mode {k} Amp"
        result.scalar_range = (0.0, 1.0)

        result.member_lines = build_member_lines_mesh(
            members,
            node_map,
            displaced_vectors=modal_vectors,
            scale=auto_scale,
            n_pts=9,
            scalar_per_node=amp_map,
            scalar_name="mode_amp",
        )
        if use_extruded_contour:
            mem_amp = np.asarray(
                [max(amp_map.get(m.i_node, 0.0), amp_map.get(m.j_node, 0.0)) for m in members],
                dtype=np.float32,
            )
            result.member_solids = build_extruded_members_mesh(
                members,
                node_map,
                section_map,
                displaced_positions=displaced_positions,
                scalar_values=mem_amp,
                scalar_name="mode_amp",
            )
        if opts.show_undeformed_ghost:
            result.ghost_lines = build_member_lines_mesh(members, node_map)
        if opts.show_areas:
            result.area_surface = build_areas_mesh(
                areas,
                node_map,
                displaced_positions=displaced_positions,
                scalar_per_node=amp_map,
                scalar_name="mode_amp",
            )

    elif opts.mode == ViewerMode.FORCE_DIAGRAM:
        comp = opts.force_component
        comp_label, comp_unit = FORCE_UNITS[comp]
        diagram_mesh, diagram_outline, d_range, diagram_scale = build_force_diagrams(
            model,
            members,
            member_id_to_index,
            case_used,
            comp,
            scale=opts.diagram_scale,
            span=span,
        )
        result.diagram_mesh = diagram_mesh
        result.diagram_outline = diagram_outline
        result.auto_scale_used = diagram_scale
        result.scalar_name = "force_value"
        result.scalar_title = f"{comp_label} ({comp_unit})"
        result.scalar_range = d_range
        result.member_lines = build_member_lines_mesh(members, node_map)
        if opts.show_areas:
            result.area_surface = build_areas_mesh(areas, node_map)

    elif opts.mode == ViewerMode.UTILIZATION:
        dc_ratios = np.asarray(
            [
                compute_member_utilization(
                    model,
                    m,
                    case_used,
                    section_map=section_map,
                    material_map=material_map,
                )
                for m in members
            ],
            dtype=np.float32,
        )
        max_dc = float(np.max(dc_ratios)) if len(dc_ratios) > 0 else 1.0
        result.scalar_name = "dc_ratio"
        result.scalar_title = "D/C Ratio"
        result.scalar_range = (0.0, max(1.0, max_dc))
        result.member_lines = build_member_lines_mesh(
            members,
            node_map,
            scalar_per_member=dc_ratios,
            scalar_name="dc_ratio",
        )
        if use_extruded_contour:
            result.member_solids = build_extruded_members_mesh(
                members,
                node_map,
                section_map,
                scalar_values=dc_ratios,
                scalar_name="dc_ratio",
            )
        if opts.show_areas:
            result.area_surface = build_areas_mesh(areas, node_map)

    if opts.show_nodes:
        result.nodes_cloud = build_nodes_cloud(model.nodes, displaced_positions)
    if opts.show_supports:
        result.supports_glyphs = build_supports_glyphs(model.nodes, span, displaced_positions)
    if opts.show_loads:
        result.loads_glyphs = build_loads_glyphs(model, span)
    if opts.show_local_axes:
        result.local_axes_glyphs = build_local_axes_glyphs(members, node_map, span)

    result.stats = {
        "member_count": len(members),
        "area_count": len(areas),
        "node_count": len(model.nodes),
        "span_m": span,
        "modal_index": opts.modal_index,
        "force_component": opts.force_component.value,
        "single_line_contours": opts.single_line_contours,
    }
    return result


__all__ = [
    "AREA_TYPE_CODES",
    "ROLE_CODES",
    "build_areas_mesh",
    "build_extruded_members_mesh",
    "build_member_lines_mesh",
    "build_scene",
    "hermite_deformed_curve",
]
