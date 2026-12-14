"""Internal force diagram meshing and member utilization calculations."""

from __future__ import annotations

import re
import weakref

import numpy as np
import pyvista as pv

from structai.usm import (
    Material,
    Member,
    MemberForceResult,
    Section,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    parse_section,
    section_area_m2,
    section_inertias_m4,
)
from structai.viewer.state import GOVERNING_CASE_KEY, ForceComponent

_FORCE_ATTRS: tuple[str, ...] = ("p", "v2", "v3", "t", "m2", "m3")
_RESOLVED_FORCE_CACHE: dict[
    tuple[int, str],
    tuple[weakref.ref[UsmResults], tuple[object, ...], dict[str, MemberForceResult]],
] = {}
_GOVERNING_DC_CACHE: dict[
    int,
    tuple[weakref.ref[UsmResults], tuple[object, ...], dict[str, tuple[float, str]]],
] = {}


def _build_primary_force_pack(
    res_obj: UsmResults,
) -> tuple[
    list[str],
    dict[str, int],
    list[tuple[str, list[float], int, int]],
    dict[str, np.ndarray],
]:
    """Pack all primary load-case member forces into contiguous ``(N_cases, N_stations)`` arrays."""
    pat_names = list(res_obj.member_forces.keys())
    pat_to_idx = {name: i for i, name in enumerate(pat_names)}
    n_pat = len(pat_names)

    mem_refs: dict[str, list[float]] = {}
    for pname in pat_names:
        for mid, mf in res_obj.member_forces[pname].items():
            if mid not in mem_refs and mf.stations:
                mem_refs[mid] = list(mf.stations)

    mem_slices: list[tuple[str, list[float], int, int]] = []
    cursor = 0
    for mid, st in mem_refs.items():
        n_st = len(st)
        mem_slices.append((mid, st, cursor, cursor + n_st))
        cursor += n_st

    p_mats: dict[str, np.ndarray] = {
        attr: np.zeros((n_pat, cursor), dtype=np.float64) for attr in _FORCE_ATTRS
    }
    if n_pat == 0 or cursor == 0:
        return pat_names, pat_to_idx, mem_slices, p_mats

    for p_idx, pname in enumerate(pat_names):
        cmap = res_obj.member_forces[pname]
        for mid, base_st, s0, s1 in mem_slices:
            mf = cmap.get(mid)
            if mf is None or not mf.stations:
                continue
            n_st = s1 - s0
            st_arr = np.asarray(mf.stations, dtype=np.float64)
            same_grid = len(st_arr) == n_st and np.allclose(
                st_arr, np.asarray(base_st, dtype=np.float64), atol=1e-6
            )
            base_arr = None if same_grid else np.asarray(base_st, dtype=np.float64)
            for attr in _FORCE_ATTRS:
                vals = getattr(mf, attr, None)
                if not vals or len(vals) != len(st_arr):
                    continue
                arr = np.asarray(vals, dtype=np.float64)
                if same_grid:
                    p_mats[attr][p_idx, s0:s1] = arr
                elif len(st_arr) == 1:
                    p_mats[attr][p_idx, s0:s1] = float(arr[0])
                else:
                    assert base_arr is not None
                    p_mats[attr][p_idx, s0:s1] = np.interp(base_arr, st_arr, arr)

    return pat_names, pat_to_idx, mem_slices, p_mats


def _build_weight_matrix(
    model: UsmModel,
    pat_names: list[str],
    pat_to_idx: dict[str, int],
) -> tuple[list[str], np.ndarray]:
    """Return ``(case_names, weight_matrix)`` of shape ``(N_cases, N_primary)``."""
    n_pat = len(pat_names)
    if n_pat == 0:
        return [], np.zeros((0, 0), dtype=np.float64)

    evaluable_combos = [
        c for c in model.combinations if any(pat in pat_to_idx for pat in c.factors)
    ]
    if evaluable_combos:
        w = np.zeros((len(evaluable_combos), n_pat), dtype=np.float64)
        names: list[str] = []
        for row_idx, comb in enumerate(evaluable_combos):
            names.append(comb.id)
            for pat, fac in comb.factors.items():
                p_idx = pat_to_idx.get(pat)
                if p_idx is not None:
                    w[row_idx, p_idx] += float(fac)
        return names, w

    return list(pat_names), np.eye(n_pat, dtype=np.float64)


def _materialize_force_map(
    mem_slices: list[tuple[str, list[float], int, int]],
    arrays: dict[str, np.ndarray],
) -> dict[str, MemberForceResult]:
    out: dict[str, MemberForceResult] = {}
    p_arr = arrays["p"]
    v2_arr = arrays["v2"]
    v3_arr = arrays["v3"]
    t_arr = arrays["t"]
    m2_arr = arrays["m2"]
    m3_arr = arrays["m3"]
    for mid, st, s0, s1 in mem_slices:
        out[mid] = MemberForceResult.model_construct(
            stations=st,
            p=p_arr[s0:s1].tolist(),
            v2=v2_arr[s0:s1].tolist(),
            v3=v3_arr[s0:s1].tolist(),
            t=t_arr[s0:s1].tolist(),
            m2=m2_arr[s0:s1].tolist(),
            m3=m3_arr[s0:s1].tolist(),
        )
    return out


def resolve_case_member_forces(
    model: UsmModel,
    case_name: str,
) -> dict[str, MemberForceResult]:
    """Return member forces for a primary case, linear combination, or governing envelope."""
    if model.results is None or not case_name:
        return {}
    if case_name in model.results.member_forces:
        return model.results.member_forces[case_name]

    res_obj = model.results
    cache_key = (id(res_obj), case_name)
    sig = (
        len(res_obj.member_forces),
        tuple(sorted(res_obj.member_forces.keys())),
        tuple((c.id, tuple(sorted(c.factors.items()))) for c in model.combinations),
    )
    cached = _RESOLVED_FORCE_CACHE.get(cache_key)
    if cached is not None:
        ref, cached_sig, cached_map = cached
        if ref() is res_obj and cached_sig == sig:
            return cached_map

    pat_names, pat_to_idx, mem_slices, p_mats = _build_primary_force_pack(res_obj)
    if not mem_slices or not pat_names:
        return {}

    total_st = p_mats["p"].shape[1]
    if case_name == GOVERNING_CASE_KEY:
        _, w_mat = _build_weight_matrix(model, pat_names, pat_to_idx)
        st_arange = np.arange(total_st)
        env_arrays: dict[str, np.ndarray] = {}
        for attr in _FORCE_ATTRS:
            p_mat = p_mats[attr]
            best_val = np.zeros(total_st, dtype=np.float64)
            best_abs = np.full(total_st, -1.0, dtype=np.float64)
            for row0 in range(0, len(w_mat), 64):
                block = w_mat[row0 : row0 + 64] @ p_mat
                abs_block = np.abs(block)
                local_idx = np.argmax(abs_block, axis=0)
                local_max = abs_block[local_idx, st_arange]
                improve = local_max > best_abs
                if np.any(improve):
                    best_abs[improve] = local_max[improve]
                    best_val[improve] = block[local_idx[improve], st_arange[improve]]
            env_arrays[attr] = best_val
        resolved = _materialize_force_map(mem_slices, env_arrays)
    else:
        comb = next((c for c in model.combinations if c.id == case_name), None)
        if comb is None:
            resolved = {}
        else:
            w_row = np.zeros(len(pat_names), dtype=np.float64)
            for pat, fac in comb.factors.items():
                p_idx = pat_to_idx.get(pat)
                if p_idx is not None:
                    w_row[p_idx] += float(fac)
            if not np.any(w_row):
                resolved = {}
            else:
                comb_arrays = {attr: w_row @ p_mats[attr] for attr in _FORCE_ATTRS}
                resolved = _materialize_force_map(mem_slices, comb_arrays)

    if len(_RESOLVED_FORCE_CACHE) > 16:
        _RESOLVED_FORCE_CACHE.clear()
    _RESOLVED_FORCE_CACHE[cache_key] = (weakref.ref(res_obj), sig, resolved)
    return resolved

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

    case_forces = resolve_case_member_forces(model, case_name)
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
    case_forces = resolve_case_member_forces(model, case_name)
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


def _compute_all_governing_dc(
    model: UsmModel,
    sec_lookup: dict[str, Section],
    mat_lookup: dict[str, Material],
) -> dict[str, tuple[float, str]]:
    """Vectorized D/C envelope across all combinations/cases for every steel member."""
    if model.results is None:
        return {}
    res_obj = model.results
    cache_key = id(res_obj)
    sig = (
        len(res_obj.member_forces),
        tuple(sorted(res_obj.member_forces.keys())),
        tuple((c.id, tuple(sorted(c.factors.items()))) for c in model.combinations),
        len(model.members),
    )
    cached = _GOVERNING_DC_CACHE.get(cache_key)
    if cached is not None:
        ref, cached_sig, cached_map = cached
        if ref() is res_obj and cached_sig == sig:
            return cached_map

    pat_names, pat_to_idx, mem_slices, p_mats = _build_primary_force_pack(res_obj)
    case_names, w_mat = _build_weight_matrix(model, pat_names, pat_to_idx)
    if not case_names or not mem_slices:
        return {}

    slice_by_id = {mid: (s0, s1) for mid, _, s0, s1 in mem_slices}
    steel_entries: list[tuple[str, int, int, float, float, float]] = []
    for mem in model.members:
        if not is_steel_member(mem, sec_lookup, mat_lookup):
            continue
        sl = slice_by_id.get(mem.id)
        if sl is None:
            continue
        sec = _resolve_section(mem, sec_lookup)
        if sec is None:
            continue
        try:
            area = section_area_m2(sec)
            i3, i2 = section_inertias_m4(sec)
        except ValueError:
            continue
        if area <= 0.0 or i3 <= 0.0 or i2 <= 0.0:
            continue
        h, b = _section_depths(sec)
        w3 = i3 / max(0.5 * h, 1e-6)
        w2 = i2 / max(0.5 * b, 1e-6)
        sigma_allow = _material_strength_kpa(mat_lookup.get(sec.material_id))
        steel_entries.append(
            (
                mem.id,
                sl[0],
                sl[1],
                1.0 / max(area * sigma_allow, 1e-6),
                1.0 / max(w3 * sigma_allow, 1e-6),
                1.0 / max(w2 * sigma_allow, 1e-6),
            )
        )

    out: dict[str, tuple[float, str]] = {}
    if not steel_entries:
        return out

    total_st = p_mats["p"].shape[1]
    inv_n = np.zeros(total_st, dtype=np.float64)
    inv_m3 = np.zeros(total_st, dtype=np.float64)
    inv_m2 = np.zeros(total_st, dtype=np.float64)
    for _, s0, s1, kn, km3, km2 in steel_entries:
        inv_n[s0:s1] = kn
        inv_m3[s0:s1] = km3
        inv_m2[s0:s1] = km2

    p_mat = p_mats["p"]
    m3_mat = p_mats["m3"]
    m2_mat = p_mats["m2"]
    best_dc = np.zeros(len(steel_entries), dtype=np.float64)
    best_case_idx = np.zeros(len(steel_entries), dtype=np.int64)

    for row0 in range(0, len(w_mat), 64):
        w_blk = w_mat[row0 : row0 + 64]
        dc_blk = (
            np.abs(w_blk @ p_mat) * inv_n
            + np.abs(w_blk @ m3_mat) * inv_m3
            + np.abs(w_blk @ m2_mat) * inv_m2
        )
        for idx, (_, s0, s1, _, _, _) in enumerate(steel_entries):
            seg = dc_blk[:, s0:s1]
            if seg.shape[1] == 0:
                continue
            row_max = np.max(seg, axis=1)
            local_best = int(np.argmax(row_max))
            val = float(row_max[local_best])
            if val > best_dc[idx]:
                best_dc[idx] = val
                best_case_idx[idx] = row0 + local_best

    for idx, (mid, _, _, _, _, _) in enumerate(steel_entries):
        out[mid] = (float(best_dc[idx]), case_names[int(best_case_idx[idx])])

    if len(_GOVERNING_DC_CACHE) > 8:
        _GOVERNING_DC_CACHE.clear()
    _GOVERNING_DC_CACHE[cache_key] = (weakref.ref(res_obj), sig, out)
    return out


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

    dc_map = _compute_all_governing_dc(model, sec_lookup, mat_lookup)
    return dc_map.get(member.id, (0.0, ""))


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
        r = resolve_case_member_forces(model, GOVERNING_CASE_KEY).get(member.id)
        m3_vals = np.asarray(r.m3, dtype=np.float64) if (r is not None and r.m3) else np.zeros(1)
        m2_vals = np.asarray(r.m2, dtype=np.float64) if (r is not None and r.m2) else np.zeros(1)
        p_vals = np.asarray(r.p, dtype=np.float64) if (r is not None and r.p) else np.zeros(1)
    else:
        res = (
            resolve_case_member_forces(model, case_name).get(member.id)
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
        asv_cm2_m = float(getattr(native_rc, "av_maj_cm2_per_m", 0.0) or 0.0)
        lbl = f"T:{round(as_top_cm2)}/B:{round(as_bot_cm2)}"
        if asv_cm2_m > 0.0:
            # YJK beam drawings display stirrup area in cm^2 per 100 mm spacing (cm^2/m / 10).
            lbl += f" G:{asv_cm2_m / 10.0:.1f}"
        return {
            "kind": "beam",
            "source": "etabs_design",
            "as_top_cm2": as_top_cm2,
            "as_bot_cm2": as_bot_cm2,
            "av_maj_cm2_per_m": asv_cm2_m,
            "label": lbl,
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
        "label": f"T:{round(as_top_cm2)}/B:{round(as_bot_cm2)}",
    }


__all__ = [
    "FORCE_UNITS",
    "build_force_diagrams",
    "compute_member_governing_utilization",
    "compute_member_utilization",
    "compute_rc_member_rebar_cm2",
    "is_steel_member",
]
