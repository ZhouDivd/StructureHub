"""Global-to-local joint force extraction, coordinate transformation, and equilibrium check."""

from __future__ import annotations

import math
from typing import Literal

import numpy as np

from structai.abaqus.handoff.models import (
    _DEFAULT_CASE_PRIORITY,
    _GOVERNING_ALIASES,
    BALANCE_TOLERANCE,
    EXEMPTION_ATTACHED_AREAS,
    EXEMPTION_RESTRAINED_NODE,
    EquilibriumCheck,
    JointHandoffSpec,
    JointType,
    StubLoad,
)
from structai.usm import (
    Material,
    Member,
    MemberForceResult,
    Node,
    Section,
    UsmModel,
    compute_csi_axes,
)


def _member_axes_arrays(
    member: Member,
    p_i: np.ndarray,
    p_j: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    ax = member.local_axes
    if ax is None:
        ax = compute_csi_axes(
            (float(p_i[0]), float(p_i[1]), float(p_i[2])),
            (float(p_j[0]), float(p_j[1]), float(p_j[2])),
            beta=float(member.beta),
        )
    return (
        np.asarray(ax.e1, dtype=np.float64),
        np.asarray(ax.e2, dtype=np.float64),
        np.asarray(ax.e3, dtype=np.float64),
    )


def csi_end_forces_on_joint(
    p_kn: float,
    v2_kn: float,
    v3_kn: float,
    t_knm: float,
    m2_knm: float,
    m3_knm: float,
    end: Literal["i", "j"],
    e1: np.ndarray,
    e2: np.ndarray,
    e3: np.ndarray,
    station_offset_m: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Convert CSI/ETABS member-end internal forces to global forces/moments acting ON the joint.

    Verified against ETABS OAPI output where ``dM3/dx = -V2`` and ``dM2/dx = -V3``:
      * At ``i``-end: ``F = +P*e1 + V2*e2 + V3*e3``, ``M_sta = +T*e1 - M2*e2 + M3*e3``
      * At ``j``-end: negated relative to ``i``-end
      * Rigid-offset transfer to joint center: ``M_joint = M_sta + r_offset x F``

    Returns ``(force_N, moment_Nmm)`` in Abaqus ``N-mm`` units.
    """
    sign = 1.0 if end == "i" else -1.0
    f_kn = sign * (p_kn * e1 + v2_kn * e2 + v3_kn * e3)
    m_sta_knm = sign * (t_knm * e1 - m2_knm * e2 + m3_knm * e3)
    if station_offset_m is not None:
        m_joint_knm = m_sta_knm + np.cross(station_offset_m, f_kn)
    else:
        m_joint_knm = m_sta_knm
    return f_kn * 1000.0, m_joint_knm * 1.0e6


def _resolve_case_forces_for_members(
    model: UsmModel,
    case_name: str,
    member_ids: set[str] | None = None,
) -> dict[str, MemberForceResult]:
    """Return member forces for ``case_name``, superposing ``model.combinations`` if needed."""
    if model.results is None or not case_name:
        return {}
    forces = model.results.member_forces
    if case_name in forces:
        cmap = forces[case_name]
        if member_ids is None:
            return cmap
        return {mid: cmap[mid] for mid in member_ids if mid in cmap}

    comb = next((c for c in model.combinations if c.id == case_name), None)
    if comb is None:
        return {}
    active = [
        (float(fac), forces[pat])
        for pat, fac in comb.factors.items()
        if abs(float(fac)) > 1e-12 and pat in forces
    ]
    if not active:
        return {}

    target_mids = (
        member_ids
        if member_ids is not None
        else {mid for _, cmap in active for mid in cmap}
    )
    out: dict[str, MemberForceResult] = {}
    for mid in target_mids:
        ref = next(
            (cmap[mid] for _, cmap in active if mid in cmap and cmap[mid].stations),
            None,
        )
        if ref is None:
            continue
        base_st = np.asarray(ref.stations, dtype=np.float64)
        n_st = len(base_st)
        acc = {
            attr: np.zeros(n_st, dtype=np.float64)
            for attr in ("p", "v2", "v3", "t", "m2", "m3")
        }
        for fac, cmap in active:
            mf = cmap.get(mid)
            if mf is None or not mf.stations:
                continue
            st_arr = np.asarray(mf.stations, dtype=np.float64)
            same_grid = len(st_arr) == n_st and np.allclose(st_arr, base_st, atol=1e-6)
            for attr in acc:
                vals = getattr(mf, attr, None)
                if not vals or len(vals) != len(st_arr):
                    continue
                arr = np.asarray(vals, dtype=np.float64)
                if same_grid:
                    acc[attr] += fac * arr
                elif len(st_arr) == 1:
                    acc[attr] += fac * float(arr[0])
                else:
                    acc[attr] += fac * np.interp(base_st, st_arr, arr)
        out[mid] = MemberForceResult.model_construct(
            stations=list(ref.stations),
            p=acc["p"].tolist(),
            v2=acc["v2"].tolist(),
            v3=acc["v3"].tolist(),
            t=acc["t"].tolist(),
            m2=acc["m2"].tolist(),
            m3=acc["m3"].tolist(),
        )
    return out


def _resolve_force_case(
    model: UsmModel,
    requested: str = "",
    *,
    node_id: str | None = None,
) -> str:
    forces = model.results.member_forces if model.results is not None else {}
    if not forces:
        raise ValueError("Model does not contain any member_forces results for handoff.")

    evaluable_combos = [
        c.id
        for c in model.combinations
        if c.id in forces or any(pat in forces for pat in c.factors)
    ]

    clean = (requested or "").strip()
    if clean.lower() not in _GOVERNING_ALIASES:
        if clean in forces or clean in evaluable_combos:
            return clean
        raise ValueError(
            f"Requested case '{clean}' not found in member_forces or combinations: "
            f"{list(forces.keys())}"
        )

    candidate_cases = evaluable_combos if evaluable_combos else list(forces.keys())

    if node_id is not None:
        connected_ends: list[tuple[str, int]] = []
        for m in model.members:
            if m.i_node == node_id:
                connected_ends.append((m.id, 0))
            if m.j_node == node_id:
                connected_ends.append((m.id, -1))
        connected_mids = {mid for mid, _ in connected_ends}

        if connected_ends:
            best_case: str | None = None
            best_key: tuple[float, int] = (0.0, -1)
            for cname in candidate_cases:
                mf_map = _resolve_case_forces_for_members(model, cname, connected_mids)
                if not mf_map:
                    continue
                total_demand = 0.0
                has_member_force = False
                for mid, idx in connected_ends:
                    fr = mf_map.get(mid)
                    if fr is None or not fr.p:
                        continue
                    has_member_force = True
                    total_demand += (
                        abs(fr.p[idx])
                        + (abs(fr.v2[idx]) if fr.v2 else 0.0)
                        + (abs(fr.v3[idx]) if fr.v3 else 0.0)
                        + 0.5
                        * (
                            (abs(fr.m2[idx]) if fr.m2 else 0.0)
                            + (abs(fr.m3[idx]) if fr.m3 else 0.0)
                        )
                    )
                if not has_member_force or total_demand <= 0.0:
                    continue
                upper = cname.upper()
                tier = 2 if upper.startswith("ULS") else (1 if upper.startswith("YJK_C") else 0)
                key = (total_demand, tier)
                if best_case is None or key > best_key:
                    best_key = key
                    best_case = cname
            if best_case is not None:
                return best_case

    for cand in _DEFAULT_CASE_PRIORITY:
        if forces.get(cand) or cand in evaluable_combos:
            return cand
    if evaluable_combos:
        return evaluable_combos[0]
    for cname, mf_map in forces.items():
        if mf_map:
            return cname
    return next(iter(forces))


def _factored_external_point_load(
    model: UsmModel,
    node_id: str,
    case_name: str,
) -> tuple[np.ndarray, np.ndarray]:
    combo_map = {c.id: c for c in model.combinations}
    if case_name in combo_map:
        factors = dict(combo_map[case_name].factors)
    else:
        factors = {case_name: 1.0}

    f_kn = np.zeros(3, dtype=np.float64)
    m_knm = np.zeros(3, dtype=np.float64)
    for pl in model.loads.point:
        if pl.node_id != node_id:
            continue
        fac = factors.get(pl.pattern)
        if fac is None:
            continue
        f_kn += fac * np.asarray(pl.forces[:3], dtype=np.float64)
        m_knm += fac * np.asarray(pl.forces[3:6], dtype=np.float64)
    return f_kn * 1000.0, m_knm * 1.0e6


def _factored_endzone_gravity_N(
    model: UsmModel,
    case_name: str,
    connected_offsets: list[tuple[Member, Literal["i", "j"], float, float]],
    section_map: dict[str, Section],
    material_map: dict[str, Material],
) -> np.ndarray:
    """Integrate factored line loads & self-weight inside ETABS rigid end-zones [0, offset_m]."""
    from structai.usm.sections import section_area_m2

    combo_map = {c.id: c for c in model.combinations}
    factors = dict(combo_map[case_name].factors) if case_name in combo_map else {case_name: 1.0}
    sw_factor_total = sum(
        float(factors.get(pat.id, 0.0)) * float(pat.self_weight_factor)
        for pat in model.load_patterns
    )
    line_by_mem: dict[str, list] = {}
    for ll in model.loads.line:
        line_by_mem.setdefault(ll.member_id, []).append(ll)

    fz_kn = 0.0
    for mem, end, offset_m, mem_len_m in connected_offsets:
        if offset_m <= 1e-5 or mem_len_m <= 1e-6:
            continue
        frac_off = min(1.0, offset_m / mem_len_m)
        ez_a, ez_b = (0.0, frac_off) if end == "i" else (1.0 - frac_off, 1.0)
        for ll in line_by_mem.get(mem.id, ()):
            fac = factors.get(ll.pattern)
            if fac is None or abs(fac) < 1e-12:
                continue
            if ll.direction.strip().lower() not in ("gravity", "-z", "down"):
                continue
            ov_a = max(ez_a, float(ll.dist_i))
            ov_b = min(ez_b, float(ll.dist_j))
            if ov_b > ov_a:
                q_avg = 0.5 * (float(ll.val_i) + float(ll.val_j))
                fz_kn -= fac * q_avg * (ov_b - ov_a) * mem_len_m
        if abs(sw_factor_total) > 1e-12:
            sec = section_map.get(mem.section_id)
            mat = material_map.get(sec.material_id) if sec is not None else None
            if sec is not None and mat is not None:
                try:
                    area_m2 = section_area_m2(sec)
                    fz_kn -= sw_factor_total * area_m2 * float(mat.density) * offset_m
                except ValueError:
                    pass
    return np.array([0.0, 0.0, fz_kn * 1000.0], dtype=np.float64)


def _pick_material_by_type(
    members: list[Member],
    sections: dict[str, Section],
    materials: dict[str, Material],
    mat_type: str,
) -> Material | None:
    for m in members:
        sec = sections.get(m.section_id)
        if sec is None:
            continue
        mat = materials.get(sec.material_id)
        if mat is not None and mat.type == mat_type:
            return mat
    for mat in materials.values():
        if mat.type == mat_type:
            return mat
    return None


def _extract_steel_material(
    members: list[Member],
    sections: dict[str, Section],
    materials: dict[str, Material],
) -> tuple[float, float, float, float]:
    chosen = _pick_material_by_type(members, sections, materials, "steel")
    if chosen is None:
        return 206000.0, 0.3, 345.0, 470.0

    # USM stores stress/modulus in kPa (e.g. 2.06e8 kPa -> 206000 MPa)
    e_mpa = float(chosen.e) * 1e-3 if chosen.e > 1e6 else float(chosen.e)
    nu = float(chosen.nu)
    if chosen.fy is not None and chosen.fy > 0.0:
        fy_mpa = float(chosen.fy) * 1e-3 if chosen.fy > 1e4 else float(chosen.fy)
    else:
        fy_mpa = 345.0
    fu_mpa = max(fy_mpa * 1.35, 470.0 if fy_mpa >= 340.0 else 375.0)
    return e_mpa, nu, fy_mpa, fu_mpa


def _is_concrete_member(
    member: Member,
    sections: dict[str, Section],
    materials: dict[str, Material],
) -> bool:
    sec = sections.get(member.section_id)
    if sec is None:
        return False
    mat = materials.get(sec.material_id)
    if mat is not None:
        return mat.type == "concrete"
    mat_id = (sec.material_id or "").strip().upper()
    return mat_id.startswith("C") and mat_id[1:].isdigit()


def _extract_concrete_material(
    members: list[Member],
    sections: dict[str, Section],
    materials: dict[str, Material],
) -> tuple[float, float, float, float]:
    chosen = _pick_material_by_type(members, sections, materials, "concrete")
    if chosen is None:
        return 30000.0, 0.2, 14.3, 20.1

    e_mpa = float(chosen.e) * 1e-3 if chosen.e > 1e6 else float(chosen.e)
    nu = float(chosen.nu) if 0.05 < float(chosen.nu) < 0.45 else 0.2
    if chosen.fc is not None and chosen.fc > 0.0:
        fc_mpa = float(chosen.fc) * 1e-3 if chosen.fc > 1e3 else float(chosen.fc)
    else:
        fc_mpa = 14.3
    fu_mpa = max(fc_mpa * 1.4, 20.1)
    return e_mpa, nu, fc_mpa, fu_mpa


def _infer_joint_type(
    connected: list[tuple[Member, Literal["i", "j"]]],
    sections: dict[str, Section],
    materials: dict[str, Material] | None = None,
) -> JointType:
    mats = materials or {}
    shapes = [
        sections[m.section_id].shape if m.section_id in sections else "rect"
        for m, _ in connected
    ]
    n_conc = sum(1 for m, _ in connected if _is_concrete_member(m, sections, mats))
    if n_conc > 0 and n_conc >= len(connected) / 2.0:
        return JointType.CONCRETE_SOLID

    roles = {m.role for m, _ in connected}
    n_pipes = sum(1 for s in shapes if s == "pipe")
    if n_pipes == len(connected):
        if len(connected) >= 5 or "truss" in roles:
            return JointType.WELDED_HOLLOW_SPHERE
        return JointType.TUBULAR_CH_BRACE
    if any(s in ("i_section", "box", "rect") for s in shapes):
        return JointType.BEAM_COLUMN_BOX
    return JointType.WELDED_HOLLOW_SPHERE


def _size_welded_sphere(
    stubs_dirs: list[np.ndarray],
    max_od_mm: float,
    max_tw_mm: float,
    stub_length_mm: float,
) -> dict[str, float]:
    standard_diameters = (
        200.0,
        250.0,
        300.0,
        350.0,
        400.0,
        450.0,
        500.0,
        550.0,
        600.0,
        700.0,
        800.0,
    )
    min_theta = math.pi
    for i in range(len(stubs_dirs)):
        for j in range(i + 1, len(stubs_dirs)):
            dot = float(np.clip(np.dot(stubs_dirs[i], stubs_dirs[j]), -1.0, 1.0))
            theta = math.acos(dot)
            if theta > 0.05:
                min_theta = min(min_theta, theta)

    chosen_d = standard_diameters[-1]
    for d_cand in standard_diameters:
        if d_cand < max(2.6 * max_od_mm, 200.0):
            continue
        # Surface clearance between adjacent pipes of diameter <= max_od_mm
        chord_clear = d_cand * math.sin(0.5 * min_theta) - max_od_mm
        if chord_clear >= 10.0 or len(stubs_dirs) <= 1:
            chosen_d = d_cand
            break

    t_raw = max(10.0, chosen_d / 32.0, 1.5 * max_tw_mm)
    t_mm = float(math.ceil(t_raw / 2.0) * 2.0)
    has_rib = 1.0 if chosen_d >= 500.0 else 0.0
    return {
        "D_mm": chosen_d,
        "t_mm": t_mm,
        "has_rib": has_rib,
        "rib_t_mm": t_mm,
        "stub_length_mm": float(stub_length_mm),
    }


def _default_geometry_params(
    joint_type: JointType,
    stubs: list[StubLoad],
    stub_length_mm: float,
) -> dict[str, float]:
    if joint_type == JointType.WELDED_HOLLOW_SPHERE:
        ods = [s.dims_mm.get("od", 89.0) for s in stubs]
        tws = [s.dims_mm.get("tw", 6.0) for s in stubs]
        dirs = [np.asarray(s.direction_global, dtype=np.float64) for s in stubs]
        return _size_welded_sphere(
            dirs, max(ods, default=89.0), max(tws, default=6.0), stub_length_mm
        )

    if joint_type == JointType.TUBULAR_CH_BRACE:
        ods = [s.dims_mm.get("od", 168.0) for s in stubs]
        tws = [s.dims_mm.get("tw", 8.0) for s in stubs]
        return {
            "chord_od_mm": max(ods, default=168.0),
            "chord_tw_mm": max(tws, default=8.0),
            "chord_half_length_mm": 600.0,
            "stub_length_mm": float(stub_length_mm),
        }

    if joint_type == JointType.CONCRETE_SOLID:
        col_hs = [
            s.dims_mm.get("h", s.dims_mm.get("od", 500.0))
            for s in stubs
            if s.role == "column"
        ]
        col_bs = [
            s.dims_mm.get("b", s.dims_mm.get("bf", s.dims_mm.get("od", 500.0)))
            for s in stubs
            if s.role == "column"
        ]
        return {
            "col_h_mm": max(col_hs, default=500.0),
            "col_b_mm": max(col_bs, default=500.0),
            "col_half_height_mm": 900.0,
            "stub_length_mm": max(float(stub_length_mm), 500.0),
            "use_solid_elements": 1.0,
            "is_concrete": 1.0,
        }

    # BEAM_COLUMN_BOX
    col_hs = [s.dims_mm.get("h", 400.0) for s in stubs if s.role == "column"]
    col_bs = [
        s.dims_mm.get("b", s.dims_mm.get("bf", 400.0)) for s in stubs if s.role == "column"
    ]
    col_ts = [s.dims_mm.get("tw", 16.0) for s in stubs if s.role == "column"]
    return {
        "col_h_mm": max(col_hs, default=400.0),
        "col_b_mm": max(col_bs, default=400.0),
        "col_t_mm": max(col_ts, default=16.0),
        "col_half_height_mm": 900.0,
        "diaphragm_t_mm": 16.0,
        "stub_length_mm": max(float(stub_length_mm), 500.0),
    }


def select_critical_joint(
    model: UsmModel,
    case_name: str = "",
    *,
    prefer_unrestrained: bool = True,
) -> str:
    """Select the joint ID carrying the highest total member-end force/moment demand."""
    resolved_case = _resolve_force_case(model, case_name)
    mf = _resolve_case_forces_for_members(model, resolved_case)
    node_map: dict[str, Node] = {n.id: n for n in model.nodes}

    degree: dict[str, int] = {}
    score: dict[str, float] = {}
    for m in model.members:
        fr = mf.get(m.id)
        if fr is None or not fr.p:
            continue
        for nid, idx in ((m.i_node, 0), (m.j_node, -1)):
            degree[nid] = degree.get(nid, 0) + 1
            demand = (
                abs(fr.p[idx])
                + abs(fr.v2[idx])
                + abs(fr.v3[idx])
                + 0.5 * (abs(fr.m2[idx]) + abs(fr.m3[idx]))
            )
            score[nid] = score.get(nid, 0.0) + demand

    if not score:
        raise ValueError(f"No member forces mapped to nodes for case '{resolved_case}'.")

    candidates = [nid for nid in score if degree.get(nid, 0) >= 2] or list(score.keys())
    if prefer_unrestrained:
        free = [
            nid
            for nid in candidates
            if nid in node_map and not any(node_map[nid].restraint)
        ]
        if free:
            candidates = free

    return max(candidates, key=lambda nid: (score[nid], degree.get(nid, 0)))


def resolve_target_node_from_selection(
    model: UsmModel,
    selected: list[tuple[str, str]],
    last_pick: tuple[str, str] | None = None,
    case_name: str = "",
) -> str:
    """Resolve the target joint node ID from selection, last pick, or critical joint."""
    node_map: dict[str, Node] = {n.id: n for n in model.nodes}
    member_map: dict[str, Member] = {m.id: m for m in model.members}
    degree: dict[str, int] = {}
    for m in model.members:
        degree[m.i_node] = degree.get(m.i_node, 0) + 1
        degree[m.j_node] = degree.get(m.j_node, 0) + 1

    for obj_type, obj_id in selected:
        if obj_type == "node" and obj_id in node_map:
            return obj_id

    if last_pick is not None and last_pick[0] == "node" and last_pick[1] in node_map:
        return last_pick[1]

    selected_mids = [
        obj_id
        for obj_type, obj_id in selected
        if obj_type == "member" and obj_id in member_map
    ]
    if (
        not selected_mids
        and last_pick is not None
        and last_pick[0] == "member"
        and last_pick[1] in member_map
    ):
        selected_mids = [last_pick[1]]

    if len(selected_mids) >= 2:
        shared_counts: dict[str, int] = {}
        for mid in selected_mids:
            mem = member_map[mid]
            for nid in {mem.i_node, mem.j_node}:
                if nid in node_map:
                    shared_counts[nid] = shared_counts.get(nid, 0) + 1
        shared_nodes = [nid for nid, cnt in shared_counts.items() if cnt >= 2]
        if shared_nodes:
            return max(
                shared_nodes,
                key=lambda nid: (degree.get(nid, 0), node_map[nid].xyz[2]),
            )

    if selected_mids:
        first_mem = member_map[selected_mids[0]]
        ends = [nid for nid in (first_mem.i_node, first_mem.j_node) if nid in node_map]
        if ends:
            if len(ends) == 2 and first_mem.role == "column":
                z0 = node_map[ends[0]].xyz[2]
                z1 = node_map[ends[1]].xyz[2]
                if abs(z0 - z1) > 1e-6:
                    top_nid = ends[0] if z0 > z1 else ends[1]
                    if degree.get(top_nid, 0) >= 2:
                        return top_nid
            return max(ends, key=lambda nid: (degree.get(nid, 0), node_map[nid].xyz[2]))

    return select_critical_joint(model, case_name)


def extract_joint_handoff(
    model: UsmModel,
    node_id: str,
    case_name: str = "",
    *,
    joint_type: JointType | str | None = None,
    geometry_overrides: dict[str, float] | None = None,
    stub_length_mm: float = 400.0,
) -> JointHandoffSpec:
    """Extract a balanced, unit-converted ``N-mm-MPa`` submodel handoff spec at ``node_id``."""
    node_map = {n.id: n for n in model.nodes}
    if node_id not in node_map:
        raise ValueError(f"Node '{node_id}' does not exist in USM model.")
    target_node = node_map[node_id]

    resolved_case = _resolve_force_case(model, case_name, node_id=node_id)

    connected: list[tuple[Member, Literal["i", "j"]]] = []
    for m in model.members:
        if m.i_node == node_id:
            connected.append((m, "i"))
        elif m.j_node == node_id:
            connected.append((m, "j"))

    if not connected:
        raise ValueError(f"Node '{node_id}' has no connected frame members.")

    mf_case = _resolve_case_forces_for_members(
        model, resolved_case, {m.id for m, _ in connected}
    )

    section_map = {s.id: s for s in model.sections}
    material_map = {m.id: m for m in model.materials}

    resolved_type = (
        JointType(joint_type)
        if joint_type is not None
        else _infer_joint_type(connected, section_map, material_map)
    )
    if resolved_type == JointType.CONCRETE_SOLID:
        e_mpa, nu, fy_mpa, fu_mpa = _extract_concrete_material(
            [m for m, _ in connected], section_map, material_map
        )
    else:
        e_mpa, nu, fy_mpa, fu_mpa = _extract_steel_material(
            [m for m, _ in connected], section_map, material_map
        )

    p_joint_m = np.asarray(target_node.xyz, dtype=np.float64)
    preliminary_stubs: list[StubLoad] = []
    sum_f_N = np.zeros(3, dtype=np.float64)
    sum_m_Nmm = np.zeros(3, dtype=np.float64)
    sum_abs_f_N = 0.0
    sum_abs_m_Nmm = 0.0

    for member, end in connected:
        ni = node_map.get(member.i_node)
        nj = node_map.get(member.j_node)
        if ni is None or nj is None:
            continue
        p_i = np.asarray(ni.xyz, dtype=np.float64)
        p_j = np.asarray(nj.xyz, dtype=np.float64)
        e1, e2, e3 = _member_axes_arrays(member, p_i, p_j)

        # Unit vector pointing outward from the joint along the stub centerline
        dir_global = e1 if end == "i" else -e1

        fr = mf_case.get(member.id)
        if fr is not None and fr.stations:
            idx = 0 if end == "i" else -1
            sta_m = float(fr.stations[idx])
            p_kn = float(fr.p[idx])
            v2_kn = float(fr.v2[idx])
            v3_kn = float(fr.v3[idx])
            t_knm = float(fr.t[idx])
            m2_knm = float(fr.m2[idx])
            m3_knm = float(fr.m3[idx])
            p_sta_m = p_i + sta_m * e1
            offset_m = p_sta_m - p_joint_m
        else:
            sta_m = 0.0
            p_kn = v2_kn = v3_kn = t_knm = m2_knm = m3_knm = 0.0
            offset_m = np.zeros(3, dtype=np.float64)

        f_joint_N, m_joint_Nmm = csi_end_forces_on_joint(
            p_kn,
            v2_kn,
            v3_kn,
            t_knm,
            m2_knm,
            m3_knm,
            end,
            e1,
            e2,
            e3,
            station_offset_m=offset_m,
        )

        # Statically equivalent load applied at outer end of stub (r_rp = L_stub * dir_global)
        r_rp_mm = float(stub_length_mm) * dir_global
        f_rp_N = f_joint_N.copy()
        m_rp_Nmm = m_joint_Nmm - np.cross(r_rp_mm, f_rp_N)

        sum_f_N += f_joint_N
        sum_m_Nmm += m_joint_Nmm
        sum_abs_f_N += float(np.linalg.norm(f_joint_N))
        sum_abs_m_Nmm += float(np.linalg.norm(m_joint_Nmm))

        sec = section_map.get(member.section_id)
        dims_mm = (
            {k: float(v) * 1000.0 for k, v in sec.dims.items()} if sec is not None else {}
        )
        preliminary_stubs.append(
            StubLoad(
                member_id=member.id,
                end=end,
                role=member.role,
                section_id=member.section_id,
                shape=sec.shape if sec is not None else "user",
                dims_mm=dims_mm,
                material_id=sec.material_id if sec is not None else "",
                direction_global=(
                    float(dir_global[0]),
                    float(dir_global[1]),
                    float(dir_global[2]),
                ),
                local_e1=(float(e1[0]), float(e1[1]), float(e1[2])),
                local_e2=(float(e2[0]), float(e2[1]), float(e2[2])),
                local_e3=(float(e3[0]), float(e3[1]), float(e3[2])),
                station_m=sta_m,
                stub_length_mm=float(stub_length_mm),
                forces_local_kN_kNm={
                    "P": p_kn,
                    "V2": v2_kn,
                    "V3": v3_kn,
                    "T": t_knm,
                    "M2": m2_knm,
                    "M3": m3_knm,
                },
                force_on_joint_global_N=(
                    float(f_joint_N[0]),
                    float(f_joint_N[1]),
                    float(f_joint_N[2]),
                ),
                moment_on_joint_global_Nmm=(
                    float(m_joint_Nmm[0]),
                    float(m_joint_Nmm[1]),
                    float(m_joint_Nmm[2]),
                ),
                force_at_stub_end_N=(float(f_rp_N[0]), float(f_rp_N[1]), float(f_rp_N[2])),
                moment_at_stub_end_Nmm=(
                    float(m_rp_Nmm[0]),
                    float(m_rp_Nmm[1]),
                    float(m_rp_Nmm[2]),
                ),
            )
        )

    geom_params = _default_geometry_params(resolved_type, preliminary_stubs, stub_length_mm)
    if geometry_overrides:
        geom_params.update({k: float(v) for k, v in geometry_overrides.items()})

    eff_stub_len = float(geom_params.get("stub_length_mm", stub_length_mm))
    final_stubs: list[StubLoad] = []
    for stub in preliminary_stubs:
        if abs(eff_stub_len - stub.stub_length_mm) > 1e-6:
            d_vec = np.asarray(stub.direction_global, dtype=np.float64)
            f_j = np.asarray(stub.force_on_joint_global_N, dtype=np.float64)
            m_j = np.asarray(stub.moment_on_joint_global_Nmm, dtype=np.float64)
            m_rp = m_j - np.cross(eff_stub_len * d_vec, f_j)
            stub = stub.model_copy(
                update={
                    "stub_length_mm": eff_stub_len,
                    "moment_at_stub_end_Nmm": (
                        float(m_rp[0]),
                        float(m_rp[1]),
                        float(m_rp[2]),
                    ),
                }
            )
        final_stubs.append(stub)

    ext_f_N, ext_m_Nmm = _factored_external_point_load(model, node_id, resolved_case)
    forces_for_case = (
        model.results.member_forces.get(resolved_case, {})
        if model.results is not None
        else {}
    )
    connected_offsets: list[tuple[Member, Literal["i", "j"], float, float]] = []
    for member, end in connected:
        mf = forces_for_case.get(member.id)
        if mf is None or not mf.stations:
            continue
        p_i = np.asarray(node_map[member.i_node].xyz, dtype=np.float64)
        p_j = np.asarray(node_map[member.j_node].xyz, dtype=np.float64)
        mem_len_m = float(np.linalg.norm(p_j - p_i))
        sta_m = float(mf.stations[0]) if end == "i" else float(mf.stations[-1])
        off_m = max(0.0, sta_m) if end == "i" else max(0.0, mem_len_m - sta_m)
        connected_offsets.append((member, end, off_m, mem_len_m))
    ext_f_N = ext_f_N + _factored_endzone_gravity_N(
        model, resolved_case, connected_offsets, section_map, material_map
    )
    res_f_N = sum_f_N + ext_f_N
    res_m_Nmm = sum_m_Nmm + ext_m_Nmm
    res_f_norm = float(np.linalg.norm(res_f_N))
    res_m_norm = float(np.linalg.norm(res_m_Nmm))
    f_denom = max(sum_abs_f_N + float(np.linalg.norm(ext_f_N)), 1.0)
    m_denom = max(sum_abs_m_Nmm + float(np.linalg.norm(ext_m_Nmm)), 1.0)
    f_ratio = res_f_norm / f_denom
    m_ratio = res_m_norm / m_denom
    has_areas = any(node_id in a.node_ids for a in model.areas)
    is_restrained = any(target_node.restraint)
    # Exemption rationale: slab/wall forces are not part of the member-force summation,
    # and support reactions close the balance at restrained nodes. Exemption is recorded
    # explicitly so downstream reports never present it as a verified free-joint balance.
    exemption = (
        EXEMPTION_ATTACHED_AREAS
        if has_areas
        else EXEMPTION_RESTRAINED_NODE
        if is_restrained
        else None
    )
    is_balanced = True if exemption is not None else (f_ratio <= BALANCE_TOLERANCE)

    anchor_stub = max(
        final_stubs,
        key=lambda s: (
            1
            if (
                resolved_type == JointType.BEAM_COLUMN_BOX
                and s.role == "column"
                and s.end == "j"
            )
            else 0,
            float(np.linalg.norm(s.force_on_joint_global_N)),
        ),
    )

    equilibrium = EquilibriumCheck(
        sum_member_force_N=(float(sum_f_N[0]), float(sum_f_N[1]), float(sum_f_N[2])),
        external_point_load_N=(float(ext_f_N[0]), float(ext_f_N[1]), float(ext_f_N[2])),
        residual_force_N=(float(res_f_N[0]), float(res_f_N[1]), float(res_f_N[2])),
        residual_force_ratio=f_ratio,
        sum_member_moment_Nmm=(
            float(sum_m_Nmm[0]),
            float(sum_m_Nmm[1]),
            float(sum_m_Nmm[2]),
        ),
        external_point_moment_Nmm=(
            float(ext_m_Nmm[0]),
            float(ext_m_Nmm[1]),
            float(ext_m_Nmm[2]),
        ),
        residual_moment_Nmm=(
            float(res_m_Nmm[0]),
            float(res_m_Nmm[1]),
            float(res_m_Nmm[2]),
        ),
        residual_moment_ratio=m_ratio,
        has_attached_areas=has_areas,
        is_balanced=is_balanced,
        is_restrained=is_restrained,
        exemption_reason=exemption,
        tolerance=BALANCE_TOLERANCE,
    )

    return JointHandoffSpec(
        project=model.meta.project,
        node_id=node_id,
        joint_type=resolved_type,
        case_name=resolved_case,
        node_xyz_m=target_node.xyz,
        node_xyz_mm=(
            float(target_node.xyz[0]) * 1000.0,
            float(target_node.xyz[1]) * 1000.0,
            float(target_node.xyz[2]) * 1000.0,
        ),
        material_e_mpa=e_mpa,
        material_nu=nu,
        material_fy_mpa=fy_mpa,
        material_fu_mpa=fu_mpa,
        geometry_params_mm=geom_params,
        stubs=final_stubs,
        equilibrium=equilibrium,
        anchor_stub_member_id=anchor_stub.member_id,
        external_point_load_N=(float(ext_f_N[0]), float(ext_f_N[1]), float(ext_f_N[2])),
        external_point_moment_Nmm=(
            float(ext_m_Nmm[0]),
            float(ext_m_Nmm[1]),
            float(ext_m_Nmm[2]),
        ),
    )
