"""Fiber-section P-M2-M3 interaction surface & curve engine for RC and Steel columns.

Sign conventions (matching ETABS / YJK column PMM diagrams):
- Axial force ``N`` (kN): **compression > 0**, tension < 0 (``N = -P`` from USM).
- ``M3`` (kN*m): major-axis bending about local 3-axis (depth ``h`` along local 2-axis).
- ``M2`` (kN*m): minor-axis bending about local 2-axis (width ``b`` along local 3-axis).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from structai.usm import Material, Member, Section, UsmModel
from structai.viewer.diagrams import _resolve_section, _section_depths, compute_rc_member_rebar_cm2


@dataclass
class PmmDemandPoint:
    case_name: str
    n_kn: float
    m2_knm: float
    m3_knm: float
    dc_ratio: float


@dataclass
class PmmResult:
    member_id: str
    section_id: str
    material_type: str
    h_m: float
    b_m: float
    as_b_cm2: float
    as_h_cm2: float
    p_max_comp_kn: float
    p_max_tens_kn: float
    surface_p: np.ndarray      # shape (n_angles, n_levels)
    surface_m2: np.ndarray     # shape (n_angles, n_levels)
    surface_m3: np.ndarray     # shape (n_angles, n_levels)
    pm3_m: np.ndarray          # closed 2D P-M3 loop M3 values (kN*m)
    pm3_p: np.ndarray          # closed 2D P-M3 loop N values (kN)
    pm2_m: np.ndarray          # closed 2D P-M2 loop M2 values (kN*m)
    pm2_p: np.ndarray          # closed 2D P-M2 loop N values (kN)
    slice_n_kn: float          # axial force level for M2-M3 contour
    slice_m2: np.ndarray       # closed M2-M3 contour M2 values
    slice_m3: np.ndarray       # closed M2-M3 contour M3 values
    demands: list[PmmDemandPoint] = field(default_factory=list)
    max_dc_ratio: float = 0.0


def _concrete_stress_kpa(eps: np.ndarray, fc_kpa: float) -> np.ndarray:
    """GB 50010 parabolic-rectangular compression stress-strain curve (tension = 0)."""
    eps0 = 0.002
    eps_u = 0.0033
    sigma = np.zeros_like(eps, dtype=np.float64)
    in_parab = (eps > 0.0) & (eps <= eps0)
    in_plat = (eps > eps0) & (eps <= eps_u * 1.05)
    ratio = np.clip(eps[in_parab] / eps0, 0.0, 1.0)
    sigma[in_parab] = fc_kpa * (1.0 - (1.0 - ratio) ** 2)
    sigma[in_plat] = fc_kpa
    return sigma


def _steel_stress_kpa(eps: np.ndarray, fy_kpa: float, es_kpa: float = 2.0e8) -> np.ndarray:
    """Elastic-perfectly plastic stress-strain curve (compression > 0, tension < 0)."""
    return np.clip(es_kpa * eps, -fy_kpa, fy_kpa)


def _discretize_rc_rect(
    h_m: float,
    b_m: float,
    as_b_cm2: float,
    as_h_cm2: float,
    cover_m: float = 0.04,
    ny: int = 22,
    nz: int = 22,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return concrete fibers (cy, cz, ca) and perimeter rebar fibers (sy, sz, sa) in meters."""
    dy = h_m / ny
    dz = b_m / nz
    ys = np.linspace(-0.5 * h_m + 0.5 * dy, 0.5 * h_m - 0.5 * dy, ny)
    zs = np.linspace(-0.5 * b_m + 0.5 * dz, 0.5 * b_m - 0.5 * dz, nz)
    yy, zz = np.meshgrid(ys, zs, indexing="ij")
    cy = yy.ravel()
    cz = zz.ravel()
    ca = np.full(cy.shape, dy * dz, dtype=np.float64)

    # Perimeter rebar: 4 corners + 3 interior bars per B-edge + 3 interior bars per H-edge
    y_edge = max(0.5 * h_m - cover_m, 0.25 * h_m)
    z_edge = max(0.5 * b_m - cover_m, 0.25 * b_m)

    as_b_m2 = max(as_b_cm2, 0.5) * 1e-4
    as_h_m2 = max(as_h_cm2, 0.5) * 1e-4
    # Corner bar area shared by adjacent B-edge and H-edge (YJK convention: AsB/AsH include corner bars)
    a_corner = min(as_b_m2, as_h_m2) / 5.0
    a_b_int = max(as_b_m2 - 2.0 * a_corner, 0.0) / 3.0
    a_h_int = max(as_h_m2 - 2.0 * a_corner, 0.0) / 3.0

    bar_y: list[float] = []
    bar_z: list[float] = []
    bar_a: list[float] = []

    # 4 corner bars
    for sy in (-y_edge, y_edge):
        for sz in (-z_edge, z_edge):
            bar_y.append(sy)
            bar_z.append(sz)
            bar_a.append(a_corner)
    # Interior bars on the two B-edges (at y = +/- y_edge, distributed along z)
    if a_b_int > 0.0:
        for sy in (-y_edge, y_edge):
            for sz in np.linspace(-z_edge, z_edge, 5)[1:-1]:
                bar_y.append(sy)
                bar_z.append(float(sz))
                bar_a.append(a_b_int)
    # Interior bars on the two H-edges (at z = +/- z_edge, distributed along y)
    if a_h_int > 0.0:
        for sz in (-z_edge, z_edge):
            for sy in np.linspace(-y_edge, y_edge, 5)[1:-1]:
                bar_y.append(float(sy))
                bar_z.append(sz)
                bar_a.append(a_h_int)

    return cy, cz, ca, np.asarray(bar_y), np.asarray(bar_z), np.asarray(bar_a)


def _discretize_steel_section(sec: Section) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Discretize steel box / i_section / pipe / rect section into fibers (y, z, area)."""
    shape = sec.shape.strip().lower()
    dims = sec.dims
    ys_list: list[np.ndarray] = []
    zs_list: list[np.ndarray] = []
    as_list: list[np.ndarray] = []

    def _add_rect(y0: float, y1: float, z0: float, z1: float, ny: int, nz: int) -> None:
        if y1 <= y0 or z1 <= z0:
            return
        dy = (y1 - y0) / ny
        dz = (z1 - z0) / nz
        yy, zz = np.meshgrid(
            np.linspace(y0 + 0.5 * dy, y1 - 0.5 * dy, ny),
            np.linspace(z0 + 0.5 * dz, z1 - 0.5 * dz, nz),
            indexing="ij",
        )
        ys_list.append(yy.ravel())
        zs_list.append(zz.ravel())
        as_list.append(np.full(yy.size, dy * dz, dtype=np.float64))

    if shape == "pipe":
        od = float(dims.get("od", dims.get("d", 0.4)))
        tw = min(float(dims.get("tw", dims.get("t", 0.012))), 0.48 * od)
        r_mid = 0.5 * (od - tw)
        n_ang = 48
        ang = np.linspace(0.0, 2.0 * math.pi, n_ang, endpoint=False)
        d_area = math.pi * (0.25 * od * od - (0.5 * od - tw) ** 2) / n_ang
        ys_list.append(r_mid * np.cos(ang))
        zs_list.append(r_mid * np.sin(ang))
        as_list.append(np.full(n_ang, d_area, dtype=np.float64))
    elif shape == "box":
        h = float(dims.get("h", 0.4))
        b = float(dims.get("b", h))
        tf = min(float(dims.get("tf", 0.016)), 0.45 * h)
        tw = min(float(dims.get("tw", tf)), 0.45 * b)
        _add_rect(0.5 * h - tf, 0.5 * h, -0.5 * b, 0.5 * b, 3, 14)
        _add_rect(-0.5 * h, -0.5 * h + tf, -0.5 * b, 0.5 * b, 3, 14)
        _add_rect(-0.5 * h + tf, 0.5 * h - tf, -0.5 * b, -0.5 * b + tw, 12, 3)
        _add_rect(-0.5 * h + tf, 0.5 * h - tf, 0.5 * b - tw, 0.5 * b, 12, 3)
    elif shape == "i_section":
        h = float(dims.get("h", 0.4))
        bf = float(dims.get("bf", 0.2))
        tf = min(float(dims.get("tf", 0.014)), 0.45 * h)
        tw = min(float(dims.get("tw", 0.010)), 0.45 * bf)
        _add_rect(0.5 * h - tf, 0.5 * h, -0.5 * bf, 0.5 * bf, 3, 14)
        _add_rect(-0.5 * h, -0.5 * h + tf, -0.5 * bf, 0.5 * bf, 3, 14)
        _add_rect(-0.5 * h + tf, 0.5 * h - tf, -0.5 * tw, 0.5 * tw, 14, 3)
    else:
        h, b = _section_depths(sec)
        _add_rect(-0.5 * h, 0.5 * h, -0.5 * b, 0.5 * b, 16, 16)

    return np.concatenate(ys_list), np.concatenate(zs_list), np.concatenate(as_list)


def _sweep_meridian(
    theta: float,
    *,
    is_concrete: bool,
    cy: np.ndarray,
    cz: np.ndarray,
    ca: np.ndarray,
    sy: np.ndarray,
    sz: np.ndarray,
    sa: np.ndarray,
    fc_kpa: float,
    fy_kpa: float,
    n_levels: int = 33,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute one PMM meridian from pure compression to pure tension at neutral-axis angle ``theta``."""
    ct, st = math.cos(theta), math.sin(theta)
    cx = cy * ct + cz * st if len(cy) else np.empty(0)
    sx = sy * ct + sz * st
    all_x = np.concatenate([cx, sx]) if len(cx) else sx
    x_max = float(np.max(all_x))
    x_min = float(np.min(all_x))
    depth = max(x_max - x_min, 1e-6)

    eps_cu = 0.0033 if is_concrete else 0.012
    eps_y = max(fy_kpa / 2.0e8, 0.0015)

    # Parameterize strain profile linearly from pure compression to pure tension:
    # (eps_top, eps_bot) pairs spanning:
    # 1. pure compression (eps_top=eps_0, eps_bot=eps_0)
    # 2. crushing at top with bottom strain decreasing from +eps_0 down to -5*eps_y
    # 3. tension-controlled to pure tension (-eps_y, -eps_y)
    eps0 = 0.002 if is_concrete else eps_y
    n1 = max(4, n_levels // 4)
    n2 = max(10, n_levels // 2)
    n3 = max(4, n_levels - n1 - n2)

    seg1_top = np.linspace(eps0, eps_cu, n1, endpoint=False)
    seg1_bot = np.linspace(eps0, 0.0, n1, endpoint=False)
    seg2_top = np.full(n2, eps_cu)
    seg2_bot = np.linspace(0.0, -5.0 * eps_y, n2, endpoint=False)
    seg3_top = np.linspace(eps_cu, -eps_y, n3)
    seg3_bot = np.linspace(-5.0 * eps_y, -eps_y, n3)

    e_tops = np.concatenate([seg1_top, seg2_top, seg3_top])
    e_bots = np.concatenate([seg1_bot, seg2_bot, seg3_bot])

    p_out = np.empty(len(e_tops), dtype=np.float64)
    m2_out = np.empty(len(e_tops), dtype=np.float64)
    m3_out = np.empty(len(e_tops), dtype=np.float64)

    for k, (et, eb) in enumerate(zip(e_tops, e_bots)):
        n_val = 0.0
        m2_val = 0.0
        m3_val = 0.0
        if is_concrete and len(cy):
            eps_c = eb + (et - eb) * (cx - x_min) / depth
            sig_c = _concrete_stress_kpa(eps_c, fc_kpa)
            f_c = sig_c * ca
            n_val += float(np.sum(f_c))
            m3_val += float(np.sum(f_c * cy))
            m2_val += float(np.sum(f_c * cz))
        if len(sy):
            eps_s = eb + (et - eb) * (sx - x_min) / depth
            sig_s = _steel_stress_kpa(eps_s, fy_kpa)
            f_s = sig_s * sa
            n_val += float(np.sum(f_s))
            m3_val += float(np.sum(f_s * sy))
            m2_val += float(np.sum(f_s * sz))
        p_out[k] = n_val
        m2_out[k] = m2_val
        m3_out[k] = m3_val

    return p_out, m2_out, m3_out


def _slice_contour_at_n(
    surface_p: np.ndarray,
    surface_m2: np.ndarray,
    surface_m3: np.ndarray,
    target_n: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Interpolate a closed (M2, M3) interaction contour at axial force ``target_n``."""
    n_ang = surface_p.shape[0]
    m2_pts: list[float] = []
    m3_pts: list[float] = []
    for i in range(n_ang):
        ps = surface_p[i]
        m2s = surface_m2[i]
        m3s = surface_m3[i]
        # ps decreases monotonically from p_max_comp to p_max_tens
        idx = -1
        for j in range(len(ps) - 1):
            if (ps[j] >= target_n >= ps[j + 1]) or (ps[j] <= target_n <= ps[j + 1]):
                idx = j
                break
        if idx >= 0:
            denom = ps[idx + 1] - ps[idx]
            t = (target_n - ps[idx]) / denom if abs(denom) > 1e-9 else 0.0
            m2_pts.append(float(m2s[idx] + t * (m2s[idx + 1] - m2s[idx])))
            m3_pts.append(float(m3s[idx] + t * (m3s[idx + 1] - m3s[idx])))
        else:
            m2_pts.append(0.0)
            m3_pts.append(0.0)
    if m2_pts:
        m2_pts.append(m2_pts[0])
        m3_pts.append(m3_pts[0])
    return np.asarray(m2_pts, dtype=np.float64), np.asarray(m3_pts, dtype=np.float64)


def _pmm_radial_dc(
    surface_p: np.ndarray,
    surface_m2: np.ndarray,
    surface_m3: np.ndarray,
    n_kn: float,
    m2_knm: float,
    m3_knm: float,
) -> float:
    """Estimate radial P-M2-M3 capacity ratio D/C at demand ``(n_kn, m2_knm, m3_knm)``."""
    p_max = float(np.max(surface_p))
    p_min = float(np.min(surface_p))
    if n_kn > p_max and p_max > 1e-6:
        return n_kn / p_max
    if n_kn < p_min and abs(p_min) > 1e-6:
        return abs(n_kn / p_min)

    m_dem = math.hypot(m2_knm, m3_knm)
    if m_dem < 1e-9:
        return max(n_kn / max(p_max, 1e-6), 0.0) if n_kn >= 0 else abs(n_kn / min(p_min, -1e-6))

    c_m2, c_m3 = _slice_contour_at_n(surface_p, surface_m2, surface_m3, n_kn)
    if len(c_m2) < 3:
        return 0.0
    ang_dem = math.atan2(m2_knm, m3_knm)
    ang_con = np.arctan2(c_m2[:-1], c_m3[:-1])
    diff = np.abs(np.arctan2(np.sin(ang_con - ang_dem), np.cos(ang_con - ang_dem)))
    best = int(np.argmin(diff))
    m_cap = math.hypot(float(c_m2[best]), float(c_m3[best]))
    if m_cap < 1e-6:
        return 1.5
    return m_dem / m_cap


def compute_column_pmm_surface(
    model: UsmModel,
    member_id: str,
    *,
    as_b_cm2: float | None = None,
    as_h_cm2: float | None = None,
    n_angles: int = 24,
    n_levels: int = 33,
) -> PmmResult:
    """Compute full 3D P-M2-M3 interaction surface & demand ratios for a column member."""
    member = next((m for m in model.members if m.id == member_id), None)
    if member is None:
        raise ValueError(f"Member '{member_id}' not found in model.")

    sec_map = {s.id: s for s in model.sections}
    mat_map = {m.id: m for m in model.materials}
    sec = _resolve_section(member, sec_map)
    if sec is None:
        raise ValueError(f"Section '{member.section_id}' could not be resolved.")
    mat: Material | None = mat_map.get(sec.material_id)
    h_m, b_m = _section_depths(sec)
    is_concrete = mat is not None and mat.type == "concrete"

    if is_concrete:
        fc_kpa = float(mat.fc) if (mat.fc and mat.fc > 0.0) else 14.3e3
        fy_kpa = 360.0e3  # HRB400 design strength
        # Default AsB / AsH from governing case if not explicitly provided
        default_b = 0.003 * h_m * b_m * 1e4
        default_h = default_b
        if model.results is not None and model.results.member_forces:
            for cname in model.results.member_forces:
                rc = compute_rc_member_rebar_cm2(
                    model, member, cname, section_map=sec_map, material_map=mat_map
                )
                if rc is not None and rc.get("kind") == "column":
                    default_b = max(default_b, float(rc.get("as_b_cm2", default_b)))
                    default_h = max(default_h, float(rc.get("as_h_cm2", default_h)))
        used_as_b = float(as_b_cm2) if as_b_cm2 is not None else default_b
        used_as_h = float(as_h_cm2) if as_h_cm2 is not None else default_h
        cy, cz, ca, sy, sz, sa = _discretize_rc_rect(h_m, b_m, used_as_b, used_as_h)
    else:
        fc_kpa = 0.0
        fy_kpa = float(mat.fy) if (mat is not None and mat.fy and mat.fy > 0.0) else 345.0e3
        used_as_b = 0.0
        used_as_h = 0.0
        cy = cz = ca = np.empty(0, dtype=np.float64)
        sy, sz, sa = _discretize_steel_section(sec)

    thetas = np.linspace(0.0, 2.0 * math.pi, n_angles, endpoint=False)
    surf_p = np.empty((n_angles, n_levels), dtype=np.float64)
    surf_m2 = np.empty((n_angles, n_levels), dtype=np.float64)
    surf_m3 = np.empty((n_angles, n_levels), dtype=np.float64)
    for i, th in enumerate(thetas):
        p_row, m2_row, m3_row = _sweep_meridian(
            float(th),
            is_concrete=is_concrete,
            cy=cy,
            cz=cz,
            ca=ca,
            sy=sy,
            sz=sz,
            sa=sa,
            fc_kpa=fc_kpa,
            fy_kpa=fy_kpa,
            n_levels=n_levels,
        )
        surf_p[i] = p_row
        surf_m2[i] = m2_row
        surf_m3[i] = m3_row

    # 2D P-M3 loop (theta=0 and theta=pi) and 2D P-M2 loop (theta=pi/2 and 3*pi/2)
    p0, _, m3_pos = _sweep_meridian(
        0.0, is_concrete=is_concrete, cy=cy, cz=cz, ca=ca, sy=sy, sz=sz, sa=sa, fc_kpa=fc_kpa, fy_kpa=fy_kpa, n_levels=n_levels
    )
    ppi, _, m3_neg = _sweep_meridian(
        math.pi, is_concrete=is_concrete, cy=cy, cz=cz, ca=ca, sy=sy, sz=sz, sa=sa, fc_kpa=fc_kpa, fy_kpa=fy_kpa, n_levels=n_levels
    )
    pm3_m = np.concatenate([m3_pos, m3_neg[::-1], [m3_pos[0]]])
    pm3_p = np.concatenate([p0, ppi[::-1], [p0[0]]])

    p90, m2_pos, _ = _sweep_meridian(
        0.5 * math.pi, is_concrete=is_concrete, cy=cy, cz=cz, ca=ca, sy=sy, sz=sz, sa=sa, fc_kpa=fc_kpa, fy_kpa=fy_kpa, n_levels=n_levels
    )
    p270, m2_neg, _ = _sweep_meridian(
        1.5 * math.pi, is_concrete=is_concrete, cy=cy, cz=cz, ca=ca, sy=sy, sz=sz, sa=sa, fc_kpa=fc_kpa, fy_kpa=fy_kpa, n_levels=n_levels
    )
    pm2_m = np.concatenate([m2_pos, m2_neg[::-1], [m2_pos[0]]])
    pm2_p = np.concatenate([p90, p270[::-1], [p90[0]]])

    # Extract actual demand points across all load cases (N = -P so compression > 0)
    demands: list[PmmDemandPoint] = []
    if model.results is not None and model.results.member_forces:
        for cname, fmap in model.results.member_forces.items():
            mf = fmap.get(member_id)
            if mf is None or not mf.stations:
                continue
            # Check governing ends & peak stations
            idx_set = {0, len(mf.stations) - 1}
            if mf.m3:
                idx_set.add(int(np.argmax(np.abs(mf.m3))))
            if mf.m2:
                idx_set.add(int(np.argmax(np.abs(mf.m2))))
            best_pt: PmmDemandPoint | None = None
            for idx in idx_set:
                n_val = -float(mf.p[idx]) if idx < len(mf.p) else 0.0
                m2_val = float(mf.m2[idx]) if idx < len(mf.m2) else 0.0
                m3_val = float(mf.m3[idx]) if idx < len(mf.m3) else 0.0
                dc = _pmm_radial_dc(surf_p, surf_m2, surf_m3, n_val, m2_val, m3_val)
                pt = PmmDemandPoint(cname, n_val, m2_val, m3_val, dc)
                if best_pt is None or pt.dc_ratio > best_pt.dc_ratio:
                    best_pt = pt
            if best_pt is not None:
                demands.append(best_pt)

    max_dc = max((d.dc_ratio for d in demands), default=0.0)
    p_max_comp = float(np.max(surf_p))
    p_max_tens = float(np.min(surf_p))
    if demands:
        gov = max(demands, key=lambda d: d.dc_ratio)
        slice_n = gov.n_kn
    else:
        slice_n = 0.3 * p_max_comp
    slice_m2, slice_m3 = _slice_contour_at_n(surf_p, surf_m2, surf_m3, slice_n)

    return PmmResult(
        member_id=member_id,
        section_id=sec.id,
        material_type="concrete" if is_concrete else "steel",
        h_m=h_m,
        b_m=b_m,
        as_b_cm2=used_as_b,
        as_h_cm2=used_as_h,
        p_max_comp_kn=p_max_comp,
        p_max_tens_kn=p_max_tens,
        surface_p=surf_p,
        surface_m2=surf_m2,
        surface_m3=surf_m3,
        pm3_m=pm3_m,
        pm3_p=pm3_p,
        pm2_m=pm2_m,
        pm2_p=pm2_p,
        slice_n_kn=slice_n,
        slice_m2=slice_m2,
        slice_m3=slice_m3,
        demands=demands,
        max_dc_ratio=max_dc,
    )


__all__ = ["PmmDemandPoint", "PmmResult", "compute_column_pmm_surface"]
