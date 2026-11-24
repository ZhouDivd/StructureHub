"""Internal force diagram meshing and member utilization calculations."""

from __future__ import annotations

import numpy as np
import pyvista as pv

from structai.usm import (
    Material,
    Member,
    Section,
    UsmModel,
    compute_csi_axes,
    parse_section,
    section_area_m2,
    section_inertias_m4,
)
from structai.viewer.state import ForceComponent

FORCE_UNITS: dict[ForceComponent, tuple[str, str]] = {
    ForceComponent.P: ("P", "kN"),
    ForceComponent.V2: ("V2", "kN"),
    ForceComponent.V3: ("V3", "kN"),
    ForceComponent.T: ("T", "kN*m"),
    ForceComponent.M2: ("M2", "kN*m"),
    ForceComponent.M3: ("M3", "kN*m"),
}


def _extrusion_direction(
    member: Member,
    p_i: np.ndarray,
    p_j: np.ndarray,
    comp: ForceComponent,
) -> np.ndarray:
    axes = member.local_axes
    if axes is None:
        axes = compute_csi_axes(p_i, p_j, member.beta)
    raw = axes.e3 if comp in (ForceComponent.M2, ForceComponent.V3) else axes.e2
    vec = np.asarray(raw, dtype=np.float64)
    norm = float(np.linalg.norm(vec))
    if norm < 1e-9:
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)
    return vec / norm


def build_force_diagrams(
    model: UsmModel,
    members: list[Member],
    member_id_to_index: dict[str, int],
    case_name: str,
    component: ForceComponent,
    scale: float | None = None,
    span: float = 10.0,
) -> tuple[pv.PolyData | None, pv.PolyData | None, tuple[float, float], float]:
    """Build batched force diagram ribbons and outlines for ``members``.

    Returns ``(diagram_mesh, diagram_outline, scalar_range, auto_scale_used)``.
    """
    if model.results is None or not case_name:
        return None, None, (0.0, 0.0), 1.0

    case_forces = model.results.member_forces.get(case_name)
    if not case_forces:
        return None, None, (0.0, 0.0), 1.0

    node_map = {n.id: n for n in model.nodes}
    attr = component.value

    prepared: list[tuple[int, np.ndarray, np.ndarray, np.ndarray]] = []
    min_val = float("inf")
    max_val = float("-inf")

    for mem in members:
        res = case_forces.get(mem.id)
        if res is None:
            continue
        stations = np.asarray(res.stations, dtype=np.float64)
        values = np.asarray(getattr(res, attr), dtype=np.float64)
        if len(stations) < 2 or len(values) != len(stations):
            continue

        ni = node_map.get(mem.i_node)
        nj = node_map.get(mem.j_node)
        if ni is None or nj is None:
            continue

        p_i = np.asarray(ni.xyz, dtype=np.float64)
        p_j = np.asarray(nj.xyz, dtype=np.float64)
        if float(np.linalg.norm(p_j - p_i)) < 1e-9:
            continue

        s_span = float(stations[-1] - stations[0])
        if abs(s_span) > 1e-9:
            t = (stations - stations[0]) / s_span
        else:
            t = np.linspace(0.0, 1.0, len(stations), dtype=np.float64)

        baselines = (1.0 - t)[:, None] * p_i + t[:, None] * p_j
        dir_vec = _extrusion_direction(mem, p_i, p_j, component)
        mem_idx = member_id_to_index.get(mem.id, -1)

        min_val = min(min_val, float(np.min(values)))
        max_val = max(max_val, float(np.max(values)))
        prepared.append((mem_idx, baselines, values, dir_vec))

    if not prepared:
        return None, None, (0.0, 0.0), 1.0

    max_abs = max(abs(min_val), abs(max_val))
    used_scale = (0.08 * max(float(span), 1e-3)) / max(max_abs, 1e-9) if scale is None else float(scale)
    scalar_range = (min_val, max_val)

    pts_chunks: list[np.ndarray] = []
    scalar_chunks: list[np.ndarray] = []
    face_tokens: list[int] = []
    face_member_idx: list[int] = []
    line_tokens: list[int] = []

    pt_offset = 0
    for mem_idx, baselines, values, dir_vec in prepared:
        n_st = len(values)
        tips = baselines + (used_scale * values)[:, None] * dir_vec

        # Interleave baseline and tip points: base_k = pt_offset + 2*k, tip_k = pt_offset + 2*k + 1
        pair_pts = np.empty((2 * n_st, 3), dtype=np.float32)
        pair_pts[0::2] = baselines.astype(np.float32)
        pair_pts[1::2] = tips.astype(np.float32)
        pair_scalars = np.repeat(values.astype(np.float32), 2)

        pts_chunks.append(pair_pts)
        scalar_chunks.append(pair_scalars)

        # End risers for outline
        line_tokens.extend((2, pt_offset, pt_offset + 1))
        end_base = pt_offset + 2 * (n_st - 1)
        line_tokens.extend((2, end_base, end_base + 1))

        zero_pts: list[np.ndarray] = []
        next_extra = pt_offset + 2 * n_st

        for k in range(n_st - 1):
            b0 = pt_offset + 2 * k
            t0 = b0 + 1
            b1 = b0 + 2
            t1 = b0 + 3
            v0 = values[k]
            v1 = values[k + 1]

            if v0 * v1 < 0.0:
                alpha = abs(v0) / (abs(v0) + abs(v1))
                p_zero = ((1.0 - alpha) * baselines[k] + alpha * baselines[k + 1]).astype(np.float32)
                z_idx = next_extra
                next_extra += 1
                zero_pts.append(p_zero)

                face_tokens.extend((3, b0, t0, z_idx))
                face_member_idx.append(mem_idx)
                face_tokens.extend((3, z_idx, t1, b1))
                face_member_idx.append(mem_idx)

                line_tokens.extend((2, t0, z_idx, 2, z_idx, t1))
            else:
                face_tokens.extend((4, b0, t0, t1, b1))
                face_member_idx.append(mem_idx)
                line_tokens.extend((2, t0, t1))

        if zero_pts:
            pts_chunks.append(np.asarray(zero_pts, dtype=np.float32))
            scalar_chunks.append(np.zeros(len(zero_pts), dtype=np.float32))

        pt_offset = next_extra

    all_pts = np.concatenate(pts_chunks, axis=0)
    all_scalars = np.concatenate(scalar_chunks, axis=0)

    diagram_mesh: pv.PolyData | None = None
    if face_tokens:
        faces_arr = np.asarray(face_tokens, dtype=np.int64)
        diagram_mesh = pv.PolyData(all_pts, faces_arr)
        diagram_mesh.point_data["force_value"] = all_scalars
        diagram_mesh.cell_data["member_index"] = np.asarray(face_member_idx, dtype=np.int32)

    diagram_outline: pv.PolyData | None = None
    if line_tokens:
        lines_arr = np.asarray(line_tokens, dtype=np.int64)
        diagram_outline = pv.PolyData(all_pts, lines=lines_arr)
        diagram_outline.point_data["force_value"] = all_scalars

    return diagram_mesh, diagram_outline, scalar_range, used_scale


def _resolve_section(member: Member, section_map: dict[str, Section]) -> Section | None:
    sec = section_map.get(member.section_id)
    if sec is not None:
        return sec
    try:
        return parse_section(member.section_id, "DEFAULT")
    except ValueError:
        return None


def _section_depths(sec: Section) -> tuple[float, float]:
    dims = sec.dims
    shape = sec.shape.strip().lower()
    if shape == "pipe":
        od = float(dims.get("od", dims.get("d", 0.35)))
        return od, od
    if shape == "i_section":
        h = float(dims.get("h", 0.35))
        b = float(dims.get("bf", dims.get("b", 0.25)))
        return h, b
    h = float(dims.get("h", dims.get("t3", 0.35)))
    b = float(dims.get("b", dims.get("t2", 0.35)))
    return h, b


def _material_strength_kpa(material: Material | None) -> float:
    if material is None:
        return 345.0e3
    if material.type == "steel":
        return float(material.fy) if material.fy and material.fy > 0.0 else 345.0e3
    if material.type == "concrete":
        return float(material.fc) if material.fc and material.fc > 0.0 else 30.0e3
    if material.fy and material.fy > 0.0:
        return float(material.fy)
    if material.fc and material.fc > 0.0:
        return float(material.fc)
    return 345.0e3


def compute_member_utilization(
    model: UsmModel,
    member: Member,
    case_name: str,
    *,
    section_map: dict[str, Section] | None = None,
    material_map: dict[str, Material] | None = None,
) -> float:
    """Compute approximate axial + biaxial bending D/C interaction ratio (>= 0.0)."""
    if model.results is None or not case_name:
        return 0.0

    case_forces = model.results.member_forces.get(case_name)
    if not case_forces:
        return 0.0
    res = case_forces.get(member.id)
    if res is None or not res.stations:
        return 0.0

    sec_lookup = section_map if section_map is not None else {s.id: s for s in model.sections}
    mat_lookup = material_map if material_map is not None else {m.id: m for m in model.materials}

    sec = _resolve_section(member, sec_lookup)
    if sec is None:
        return 0.0

    try:
        area = section_area_m2(sec)
        i3, i2 = section_inertias_m4(sec)
    except ValueError:
        return 0.0

    if area <= 0.0 or i3 <= 0.0 or i2 <= 0.0:
        return 0.0

    h, b = _section_depths(sec)
    w3 = i3 / max(0.5 * h, 1e-6)
    w2 = i2 / max(0.5 * b, 1e-6)
    sigma_allow = _material_strength_kpa(mat_lookup.get(sec.material_id))

    n_cap = max(area * sigma_allow, 1e-6)
    m3_cap = max(w3 * sigma_allow, 1e-6)
    m2_cap = max(w2 * sigma_allow, 1e-6)

    p_arr = np.abs(np.asarray(res.p, dtype=np.float64))
    m3_arr = np.abs(np.asarray(res.m3, dtype=np.float64))
    m2_arr = np.abs(np.asarray(res.m2, dtype=np.float64))
    if len(p_arr) == 0:
        return 0.0

    dc = p_arr / n_cap + m3_arr / m3_cap + m2_arr / m2_cap
    return float(max(0.0, float(np.max(dc))))


__all__ = [
    "FORCE_UNITS",
    "build_force_diagrams",
    "compute_member_utilization",
]
