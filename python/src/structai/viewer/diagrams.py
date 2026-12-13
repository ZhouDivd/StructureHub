"""Internal force diagram meshing and member utilization calculations."""

from __future__ import annotations

import re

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
from structai.viewer.state import GOVERNING_CASE_KEY, ForceComponent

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
        unit = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    else:
        unit = vec / norm
    # Tension-side bending moment convention (ETABS / GB / YJK):
    # Positive M3 puts -e2 (bottom) in tension -> draw downward; negative support M3 -> draw upward.
    # Positive M2 puts -e3 in tension -> draw along -e3.
    if comp in (ForceComponent.M3, ForceComponent.M2):
        return -unit
    return unit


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
    # Size auto diagram peak height proportionally to typical member length (not total factory span),
    # so 200 m industrial roofs never get 17 m giant spikes.
    mem_lens = [
        float(np.linalg.norm(baselines[-1] - baselines[0]))
        for _, baselines, _, _ in prepared
        if len(baselines) >= 2
    ]
    median_len = float(np.median(mem_lens)) if mem_lens else max(float(span) * 0.1, 1.0)
    target_height = min(0.22 * median_len, max(0.4, min(3.0, 0.03 * max(float(span), 1e-3))))
    target_height = max(target_height, 0.15)
    auto_scale = target_height / max(max_abs, 1e-9)
    used_scale = auto_scale if scale is None else float(scale)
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
    if shape == "tapered":
        h_i = float(dims.get("h_i", dims.get("h", 0.35)))
        h_j = float(dims.get("h_j", h_i))
        b_i = float(dims.get("bf_i", dims.get("b_i", dims.get("bf", dims.get("b", 0.25)))))
        b_j = float(dims.get("bf_j", dims.get("b_j", b_i)))
        return 0.5 * (h_i + h_j), 0.5 * (b_i + b_j)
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


def is_steel_member(
    member: Member,
    section_map: dict[str, Section],
    material_map: dict[str, Material],
) -> bool:
    """Return True only when ``member`` resolves to a steel structural material."""
    sec = _resolve_section(member, section_map)
    if sec is None:
        return False
    mat = material_map.get(sec.material_id)
    if mat is not None:
        return mat.type == "steel"
    mat_id = (sec.material_id or "").strip().upper()
    if re.match(r"^C\d{2,3}$", mat_id):
        return False
    return sec.shape in ("i_section", "box", "pipe", "tapered")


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


def _elastic_dc_for_case(
    model: UsmModel,
    member: Member,
    case_name: str,
    *,
    section_map: dict[str, Section],
    material_map: dict[str, Material],
) -> float:
    if not is_steel_member(member, section_map, material_map):
        return 0.0
    if model.results is None or not case_name:
        return 0.0
    case_forces = model.results.member_forces.get(case_name)
    if not case_forces:
        return 0.0
    res = case_forces.get(member.id)
    if res is None or not res.stations:
        return 0.0

    sec = _resolve_section(member, section_map)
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
    sigma_allow = _material_strength_kpa(material_map.get(sec.material_id))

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


def compute_member_governing_utilization(
    model: UsmModel,
    member: Member,
    *,
    section_map: dict[str, Section] | None = None,
    material_map: dict[str, Material] | None = None,
) -> tuple[float, str]:
    """Return ``(max_dc, governing_case)`` across native design and combinations (steel only)."""
    if model.results is None:
        return 0.0, ""

    sec_lookup = section_map if section_map is not None else {s.id: s for s in model.sections}
    mat_lookup = material_map if material_map is not None else {m.id: m for m in model.materials}
    if not is_steel_member(member, sec_lookup, mat_lookup):
        return 0.0, ""

    native_steel = model.results.steel_design.get(member.id)
    if native_steel is not None and native_steel.pmm_ratio > 0.0:
        return float(max(0.0, native_steel.pmm_ratio)), native_steel.pmm_combo

    all_cases = list(model.results.member_forces.keys())
    combo_cases = [c.id for c in model.combinations if c.id in model.results.member_forces]
    pool = combo_cases or all_cases

    best_dc = 0.0
    best_case = pool[0] if pool else ""
    for cname in pool:
        dc = _elastic_dc_for_case(
            model, member, cname, section_map=sec_lookup, material_map=mat_lookup
        )
        if dc > best_dc:
            best_dc = dc
            best_case = cname
    return best_dc, best_case


def compute_member_utilization(
    model: UsmModel,
    member: Member,
    case_name: str,
    *,
    section_map: dict[str, Section] | None = None,
    material_map: dict[str, Material] | None = None,
) -> float:
    """Return D/C ratio for ``case_name`` (or worst-case envelope); ``0.0`` for concrete."""
    if model.results is None:
        return 0.0

    sec_lookup = section_map if section_map is not None else {s.id: s for s in model.sections}
    mat_lookup = material_map if material_map is not None else {m.id: m for m in model.materials}
    if not is_steel_member(member, sec_lookup, mat_lookup):
        return 0.0

    if not case_name or case_name == GOVERNING_CASE_KEY:
        dc, _ = compute_member_governing_utilization(
            model, member, section_map=sec_lookup, material_map=mat_lookup
        )
        return dc

    # Prefer ETABS native steel design PMM ratio when querying the governing combo or empty combo
    native_steel = model.results.steel_design.get(member.id)
    if native_steel is not None and native_steel.pmm_ratio > 0.0:
        if not native_steel.pmm_combo or native_steel.pmm_combo == case_name:
            return float(max(0.0, native_steel.pmm_ratio))

    return _elastic_dc_for_case(
        model, member, case_name, section_map=sec_lookup, material_map=mat_lookup
    )


def compute_rc_member_rebar_cm2(
    model: UsmModel,
    member: Member,
    case_name: str,
    *,
    section_map: dict[str, Section] | None = None,
    material_map: dict[str, Material] | None = None,
) -> dict[str, float | str] | None:
    """Estimate YJK-style RC rebar areas (cm^2) and column axial ratio ``Uc`` for concrete members.

    Returns ``None`` for non-concrete (e.g. steel) members.
    """
    sec_lookup = section_map if section_map is not None else {s.id: s for s in model.sections}
    mat_lookup = material_map if material_map is not None else {m.id: m for m in model.materials}
    sec = _resolve_section(member, sec_lookup)
    if sec is None:
        return None
    mat = mat_lookup.get(sec.material_id)
    if mat is None or mat.type != "concrete":
        return None

    h_m, b_m = _section_depths(sec)
    h_mm = max(h_m * 1000.0, 100.0)
    b_mm = max(b_m * 1000.0, 100.0)
    h0_mm = max(h_mm - 40.0, 0.85 * h_mm)
    area_m2 = max(h_m * b_m, 1e-4)
    area_mm2 = area_m2 * 1e6
    fy_mpa = 360.0  # HRB400 design strength (GB 50010)
    fc_kpa = float(mat.fc) if (mat.fc and mat.fc > 0.0) else 14.3e3  # C30 design fc default

    if model.results is not None and (not case_name or case_name == GOVERNING_CASE_KEY):
        combo_cases = [c.id for c in model.combinations if c.id in model.results.member_forces]
        pool = combo_cases or list(model.results.member_forces.keys())
        m3_list, m2_list, p_list = [], [], []
        for cname in pool:
            r = model.results.member_forces.get(cname, {}).get(member.id)
            if r is not None and r.stations:
                m3_list.extend(r.m3)
                m2_list.extend(r.m2)
                p_list.extend(r.p)
        m3_vals = np.asarray(m3_list, dtype=np.float64) if m3_list else np.zeros(1)
        m2_vals = np.asarray(m2_list, dtype=np.float64) if m2_list else np.zeros(1)
        p_vals = np.asarray(p_list, dtype=np.float64) if p_list else np.zeros(1)
    else:
        res = (
            model.results.member_forces.get(case_name, {}).get(member.id)
            if (model.results is not None and case_name)
            else None
        )
        m3_vals = np.asarray(res.m3, dtype=np.float64) if (res is not None and res.m3) else np.zeros(1)
        m2_vals = np.asarray(res.m2, dtype=np.float64) if (res is not None and res.m2) else np.zeros(1)
        p_vals = np.asarray(res.p, dtype=np.float64) if (res is not None and res.p) else np.zeros(1)

    if member.role == "column":
        # Axial compression N > 0 when P < 0
        n_comp_kn = float(max(0.0, float(np.max(-p_vals))))
        uc = n_comp_kn / max(fc_kpa * area_m2, 1e-6)

        native_rc = model.results.concrete_design.get(member.id) if model.results is not None else None
        if native_rc is not None and native_rc.as_col_cm2 > 0.0:
            total_cm2 = float(native_rc.as_col_cm2)
            # Split total longitudinal rebar into B-edge & H-edge single-side areas
            m3_peak = float(np.max(np.abs(m3_vals)))
            m2_peak = float(np.max(np.abs(m2_vals)))
            w_sum = m3_peak + m2_peak
            w_b = 0.5 if w_sum <= 1e-6 else (0.35 + 0.30 * (m3_peak / w_sum))
            as_b_cm2 = total_cm2 * w_b * 0.65
            as_h_cm2 = total_cm2 * (1.0 - w_b) * 0.65
            return {
                "kind": "column",
                "source": "etabs_design",
                "uc": uc,
                "pmm_ratio": float(native_rc.pmm_ratio),
                "as_b_cm2": as_b_cm2,
                "as_h_cm2": as_h_cm2,
                "as_cm2": total_cm2,
                "label": f"Uc={uc:.2f} B:{as_b_cm2:.1f} H:{as_h_cm2:.1f}",
            }

        # B-edge single-side rebar As_B resists M3 (lever arm h0 along H-direction)
        # H-edge single-side rebar As_H resists M2 (lever arm b0 along B-direction)
        b0_mm = max(b_mm - 40.0, 0.85 * b_mm)
        m3_peak = float(np.max(np.abs(m3_vals)))
        m2_peak = float(np.max(np.abs(m2_vals)))
        as_min_side_mm2 = 0.002 * area_mm2  # GB 50010 >= 0.2% per side
        as_b_mm2 = max((m3_peak * 1e6) / max(0.9 * fy_mpa * h0_mm, 1e-6), as_min_side_mm2)
        as_h_mm2 = max((m2_peak * 1e6) / max(0.9 * fy_mpa * b0_mm, 1e-6), as_min_side_mm2)
        # Ensure total longitudinal rebar >= 0.6% Ac (corner bars shared between B & H edges)
        as_b_cm2 = as_b_mm2 / 100.0
        as_h_cm2 = as_h_mm2 / 100.0
        as_min_total_cm2 = 0.006 * area_mm2 / 100.0
        est_total_cm2 = max(2.0 * (as_b_cm2 + as_h_cm2) * 0.75, as_min_total_cm2)
        return {
            "kind": "column",
            "uc": uc,
            "as_b_cm2": as_b_cm2,
            "as_h_cm2": as_h_cm2,
            "as_cm2": est_total_cm2,
            "label": f"Uc={uc:.2f} B:{as_b_cm2:.1f} H:{as_h_cm2:.1f}",
        }

    # Beam: prefer ETABS native concrete beam design rebar when available
    native_rc = model.results.concrete_design.get(member.id) if model.results is not None else None
    if native_rc is not None and (native_rc.as_top_cm2 > 0.0 or native_rc.as_bot_cm2 > 0.0):
        as_top_cm2 = float(native_rc.as_top_cm2)
        as_bot_cm2 = float(native_rc.as_bot_cm2)
        return {
            "kind": "beam",
            "source": "etabs_design",
            "as_top_cm2": as_top_cm2,
            "as_bot_cm2": as_bot_cm2,
            "label": f"T:{as_top_cm2:.1f}/B:{as_bot_cm2:.1f}",
        }

    # Fallback: negative M3 -> top rebar (As_top), positive M3 -> bottom rebar (As_bot)
    m_neg_knm = float(max(0.0, float(np.max(-m3_vals))))
    m_pos_knm = float(max(0.0, float(np.max(m3_vals))))
    as_min_mm2 = 0.002 * b_mm * h_mm
    as_top_cm2 = max((m_neg_knm * 1e6) / max(0.9 * fy_mpa * h0_mm, 1e-6), as_min_mm2) / 100.0
    as_bot_cm2 = max((m_pos_knm * 1e6) / max(0.9 * fy_mpa * h0_mm, 1e-6), as_min_mm2) / 100.0
    return {
        "kind": "beam",
        "as_top_cm2": as_top_cm2,
        "as_bot_cm2": as_bot_cm2,
        "label": f"T:{as_top_cm2:.1f}/B:{as_bot_cm2:.1f}",
    }


__all__ = [
    "FORCE_UNITS",
    "build_force_diagrams",
    "compute_member_governing_utilization",
    "compute_member_utilization",
    "compute_rc_member_rebar_cm2",
    "is_steel_member",
]
