"""Vectorized PyVista mesh builders for frame members and shell areas."""

from __future__ import annotations

import numpy as np
import pyvista as pv

from structai.usm import Area, Member, Node, Section, compute_csi_axes, parse_section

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

_PIPE_SEGMENTS = 16
_PIPE_THETA = np.linspace(0.0, 2.0 * np.pi, _PIPE_SEGMENTS, endpoint=False, dtype=np.float32)
_PIPE_COS = np.cos(_PIPE_THETA)[None, :, None]
_PIPE_SIN = np.sin(_PIPE_THETA)[None, :, None]
_PIPE_SIDE_QUADS = np.array(
    [
        [k, (k + 1) % _PIPE_SEGMENTS, _PIPE_SEGMENTS + (k + 1) % _PIPE_SEGMENTS, _PIPE_SEGMENTS + k]
        for k in range(_PIPE_SEGMENTS)
    ],
    dtype=np.int64,
)
_PIPE_SHAPE_NAMES = frozenset({"pipe", "circle", "chs", "round", "rod", "tube"})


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


def _resolve_section_hb_ends(
    section_id: str,
    section_map: dict[str, Section],
    cache: dict[str, tuple[float, float, float, float]],
) -> tuple[float, float, float, float]:
    """Return ``(h_i, b_i, h_j, b_j)`` in meters for prismatic or tapered sections."""
    cached = cache.get(section_id)
    if cached is not None:
        return cached

    sec = section_map.get(section_id)
    if sec is None:
        try:
            sec = parse_section(section_id, "DEFAULT")
        except ValueError:
            default = (0.35, 0.35, 0.35, 0.35)
            cache[section_id] = default
            return default

    dims = sec.dims
    shape = sec.shape.strip().lower()
    if shape == "tapered":
        h_i = max(float(dims.get("h_i", dims.get("h", 0.35))), 0.02)
        h_j = max(float(dims.get("h_j", h_i)), 0.02)
        b_i = max(float(dims.get("bf_i", dims.get("b_i", dims.get("bf", dims.get("b", 0.25))))), 0.02)
        b_j = max(float(dims.get("bf_j", dims.get("b_j", b_i))), 0.02)
        ends = (h_i, b_i, h_j, b_j)
    elif shape == "pipe":
        od = max(float(dims.get("od", dims.get("d", 0.35))), 0.02)
        ends = (od, od, od, od)
    elif shape == "i_section":
        h = max(float(dims.get("h", 0.35)), 0.02)
        b = max(float(dims.get("bf", dims.get("b", 0.25))), 0.02)
        ends = (h, b, h, b)
    else:
        h = max(float(dims.get("h", dims.get("t3", 0.35))), 0.02)
        b = max(float(dims.get("b", dims.get("t2", 0.35))), 0.02)
        ends = (h, b, h, b)

    cache[section_id] = ends
    return ends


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

    e1_list: list[tuple[float, float, float]] = []
    e2_list: list[tuple[float, float, float]] = []
    e3_list: list[tuple[float, float, float]] = []
    hb_cache: dict[str, tuple[float, float, float, float]] = {}
    hi_vals = np.empty(m_count, dtype=np.float32)
    bi_vals = np.empty(m_count, dtype=np.float32)
    hj_vals = np.empty(m_count, dtype=np.float32)
    bj_vals = np.empty(m_count, dtype=np.float32)
    cardinal_pts = np.empty(m_count, dtype=np.int32)
    off_local = np.empty((m_count, 3), dtype=np.float32)
    role_codes = np.empty(m_count, dtype=np.float32)
    is_pipe_flags = np.zeros(m_count, dtype=bool)

    for k, mem in enumerate(valid_members):
        axes = mem.local_axes
        if axes is None:
            axes = compute_csi_axes(p_i[k], p_j[k], mem.beta)
        e1_list.append(axes.e1)
        e2_list.append(axes.e2)
        e3_list.append(axes.e3)
        hi_v, bi_v, hj_v, bj_v = _resolve_section_hb_ends(mem.section_id, section_map, hb_cache)
        hi_vals[k] = hi_v
        bi_vals[k] = bi_v
        hj_vals[k] = hj_v
        bj_vals[k] = bj_v
        sec_obj = section_map.get(mem.section_id)
        if sec_obj is None:
            try:
                sec_obj = parse_section(mem.section_id, "DEFAULT")
            except ValueError:
                sec_obj = None
        if sec_obj is not None and sec_obj.shape.strip().lower() in _PIPE_SHAPE_NAMES:
            is_pipe_flags[k] = True
        cardinal_pts[k] = int(getattr(mem, "cardinal_point", 10))
        off_local[k] = np.asarray(getattr(mem, "offset_local", (0.0, 0.0, 0.0)), dtype=np.float32)
        role_codes[k] = float(ROLE_CODES.get(mem.role.lower(), 4))

    e1 = np.asarray(e1_list, dtype=np.float32)
    e2 = np.asarray(e2_list, dtype=np.float32)
    e3 = np.asarray(e3_list, dtype=np.float32)

    # Apply CSI cardinal-point shift and local insertion-point offsets to extruded geometry only
    # (calculation wireframe stays centered on i_node -> j_node axes).
    cp_e2 = np.zeros(m_count, dtype=np.float32)
    cp_e3 = np.zeros(m_count, dtype=np.float32)
    cp_e2[np.isin(cardinal_pts, [1, 2, 3])] = 0.5
    cp_e2[np.isin(cardinal_pts, [7, 8, 9])] = -0.5
    cp_e3[np.isin(cardinal_pts, [1, 4, 7])] = 0.5
    cp_e3[np.isin(cardinal_pts, [3, 6, 9])] = -0.5

    shift_i = (
        off_local[:, 0:1] * e1
        + (off_local[:, 1:2] + cp_e2[:, None] * hi_vals[:, None]) * e2
        + (off_local[:, 2:3] + cp_e3[:, None] * bi_vals[:, None]) * e3
    )
    shift_j = (
        off_local[:, 0:1] * e1
        + (off_local[:, 1:2] + cp_e2[:, None] * hj_vals[:, None]) * e2
        + (off_local[:, 2:3] + cp_e3[:, None] * bj_vals[:, None]) * e3
    )
    p_i = p_i + shift_i
    p_j = p_j + shift_j

    # Visually extend non-column extruded beam ends across eccentric host offsets so
    # secondary beams meet offset perimeter girders cleanly in 3D solid mode.
    if np.any(np.abs(shift_i) > 1.0e-4) or np.any(np.abs(shift_j) > 1.0e-4):
        eccentric_nodes: set[str] = set()
        for k, mem in enumerate(valid_members):
            if np.any(np.abs(shift_i[k]) > 1.0e-4):
                eccentric_nodes.add(mem.i_node)
            if np.any(np.abs(shift_j[k]) > 1.0e-4):
                eccentric_nodes.add(mem.j_node)

        node_links: dict[str, list[tuple[int, bool]]] = {}
        for k, mem in enumerate(valid_members):
            if mem.i_node in eccentric_nodes:
                node_links.setdefault(mem.i_node, []).append((k, False))
            if mem.j_node in eccentric_nodes:
                node_links.setdefault(mem.j_node, []).append((k, True))

        for links in node_links.values():
            if len(links) < 2:
                continue
            for k, is_j in links:
                if valid_members[k].role.lower() == "column":
                    continue
                outward = e1[k] if is_j else -e1[k]
                sh_k = shift_j[k] if is_j else shift_i[k]
                best_ext = 0.0
                for ok, o_is_j in links:
                    if ok == k or valid_members[ok].role.lower() == "column":
                        continue
                    if abs(float(np.dot(e1[k], e1[ok]))) > 0.7:
                        continue
                    sh_o = shift_j[ok] if o_is_j else shift_i[ok]
                    proj = float(np.dot(sh_o - sh_k, outward))
                    if 0.01 < proj <= 0.80 and proj > best_ext:
                        best_ext = proj
                if best_ext > 0.0:
                    if is_j:
                        p_j[k] = p_j[k] + best_ext * outward
                    else:
                        p_i[k] = p_i[k] + best_ext * outward

    idx_arr = np.asarray(valid_indices, dtype=np.int32)
    vals_arr: np.ndarray | None = None
    if scalar_values is not None and scalar_name and scalar_name != "role_code":
        vals = np.asarray(scalar_values, dtype=np.float32)
        if len(vals) == len(members):
            vals = vals[idx_arr]
        if len(vals) == m_count:
            vals_arr = vals

    pts_parts: list[np.ndarray] = []
    face_parts: list[np.ndarray] = []
    cell_member_parts: list[np.ndarray] = []
    cell_role_parts: list[np.ndarray] = []
    cell_scalar_parts: list[np.ndarray] = []
    vert_offset = 0

    box_pos = np.flatnonzero(~is_pipe_flags)
    if len(box_pos) > 0:
        nb = len(box_pos)
        hhi_b = (0.5 * hi_vals[box_pos])[:, None] * e2[box_pos]
        hbi_b = (0.5 * bi_vals[box_pos])[:, None] * e3[box_pos]
        hhj_b = (0.5 * hj_vals[box_pos])[:, None] * e2[box_pos]
        hbj_b = (0.5 * bj_vals[box_pos])[:, None] * e3[box_pos]
        pi_b = p_i[box_pos]
        pj_b = p_j[box_pos]

        b_pts = np.empty((nb, 8, 3), dtype=np.float32)
        b_pts[:, 0, :] = pi_b - hhi_b - hbi_b
        b_pts[:, 1, :] = pi_b + hhi_b - hbi_b
        b_pts[:, 2, :] = pi_b + hhi_b + hbi_b
        b_pts[:, 3, :] = pi_b - hhi_b + hbi_b
        b_pts[:, 4, :] = pj_b - hhj_b - hbj_b
        b_pts[:, 5, :] = pj_b + hhj_b - hbj_b
        b_pts[:, 6, :] = pj_b + hhj_b + hbj_b
        b_pts[:, 7, :] = pj_b - hhj_b + hbj_b

        base_offsets = vert_offset + (np.arange(nb, dtype=np.int64) * 8)[:, None, None]
        quads = (base_offsets + _BOX_QUAD_TEMPLATE[None, :, :]).reshape(-1, 4)
        b_faces = np.column_stack([np.full(6 * nb, 4, dtype=np.int64), quads]).ravel()

        pts_parts.append(b_pts.reshape(-1, 3))
        face_parts.append(b_faces)
        cell_member_parts.append(np.repeat(idx_arr[box_pos], 6))
        cell_role_parts.append(np.repeat(role_codes[box_pos], 6))
        if vals_arr is not None:
            cell_scalar_parts.append(np.repeat(vals_arr[box_pos], 6))
        vert_offset += nb * 8

    pipe_pos = np.flatnonzero(is_pipe_flags)
    if len(pipe_pos) > 0:
        np_cnt = len(pipe_pos)
        ri_p = (0.5 * hi_vals[pipe_pos])[:, None, None]
        rj_p = (0.5 * hj_vals[pipe_pos])[:, None, None]
        dir_ring = _PIPE_COS * e2[pipe_pos][:, None, :] + _PIPE_SIN * e3[pipe_pos][:, None, :]

        p_pts = np.empty((np_cnt, 2 * _PIPE_SEGMENTS, 3), dtype=np.float32)
        p_pts[:, :_PIPE_SEGMENTS, :] = p_i[pipe_pos][:, None, :] + ri_p * dir_ring
        p_pts[:, _PIPE_SEGMENTS:, :] = p_j[pipe_pos][:, None, :] + rj_p * dir_ring

        p_base = vert_offset + (np.arange(np_cnt, dtype=np.int64) * (2 * _PIPE_SEGMENTS))
        side_quads = (p_base[:, None, None] + _PIPE_SIDE_QUADS[None, :, :]).reshape(-1, 4)
        side_faces = np.column_stack([np.full(_PIPE_SEGMENTS * np_cnt, 4, dtype=np.int64), side_quads]).ravel()

        cap_i_tmpl = np.arange(_PIPE_SEGMENTS - 1, -1, -1, dtype=np.int64)[None, :]
        cap_j_tmpl = np.arange(_PIPE_SEGMENTS, 2 * _PIPE_SEGMENTS, dtype=np.int64)[None, :]
        cap_i_faces = np.column_stack(
            [np.full(np_cnt, _PIPE_SEGMENTS, dtype=np.int64), p_base[:, None] + cap_i_tmpl]
        ).ravel()
        cap_j_faces = np.column_stack(
            [np.full(np_cnt, _PIPE_SEGMENTS, dtype=np.int64), p_base[:, None] + cap_j_tmpl]
        ).ravel()

        pts_parts.append(p_pts.reshape(-1, 3))
        face_parts.extend([side_faces, cap_i_faces, cap_j_faces])

        # Cell ordering matches face concatenation: all side quads, then cap_i, then cap_j.
        cell_member_parts.extend(
            [
                np.repeat(idx_arr[pipe_pos], _PIPE_SEGMENTS),
                idx_arr[pipe_pos],
                idx_arr[pipe_pos],
            ]
        )
        cell_role_parts.extend(
            [
                np.repeat(role_codes[pipe_pos], _PIPE_SEGMENTS),
                role_codes[pipe_pos],
                role_codes[pipe_pos],
            ]
        )
        if vals_arr is not None:
            cell_scalar_parts.extend(
                [
                    np.repeat(vals_arr[pipe_pos], _PIPE_SEGMENTS),
                    vals_arr[pipe_pos],
                    vals_arr[pipe_pos],
                ]
            )

    mesh = pv.PolyData(np.vstack(pts_parts), np.concatenate(face_parts))
    mesh.cell_data["member_index"] = np.concatenate(cell_member_parts)
    mesh.cell_data["role_code"] = np.concatenate(cell_role_parts)
    if vals_arr is not None and cell_scalar_parts:
        mesh.cell_data[scalar_name] = np.concatenate(cell_scalar_parts)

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


__all__ = [
    "AREA_TYPE_CODES",
    "ROLE_CODES",
    "build_areas_mesh",
    "build_extruded_members_mesh",
    "build_member_lines_mesh",
    "hermite_deformed_curve",
]
