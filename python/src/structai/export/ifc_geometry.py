"""IFC4 profile definitions, local-axes resolution, placement, and extruded geometry builders."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from structai.usm import (
    Area,
    Member,
    Section,
    compute_csi_axes,
    parse_section,
)

_PIPE_SHAPE_NAMES = frozenset({"pipe", "circle", "chs", "round", "rod", "tube"})


def vec_sub(
    a: tuple[float, float, float],
    b: tuple[float, float, float],
) -> tuple[float, float, float]:
    """Return vector difference ``a - b``."""
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def vec_dot(
    a: tuple[float, float, float],
    b: tuple[float, float, float],
) -> float:
    """Return 3D dot product ``a . b``."""
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def vec_cross(
    a: tuple[float, float, float],
    b: tuple[float, float, float],
) -> tuple[float, float, float]:
    """Return 3D cross product ``a x b``."""
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def vec_norm(v: tuple[float, float, float]) -> float:
    """Return Euclidean norm of ``v``."""
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def vec_unit(v: tuple[float, float, float]) -> tuple[float, float, float] | None:
    """Return unit vector of ``v``, or ``None`` if near zero."""
    n = vec_norm(v)
    if n < 1.0e-9:
        return None
    inv = 1.0 / n
    return (v[0] * inv, v[1] * inv, v[2] * inv)


def newell_normal(
    pts: Sequence[tuple[float, float, float]],
) -> tuple[float, float, float]:
    """Compute robust polygon normal via Newell's method."""
    nx = ny = nz = 0.0
    count = len(pts)
    for i in range(count):
        x1, y1, z1 = pts[i]
        x2, y2, z2 = pts[(i + 1) % count]
        nx += (y1 - y2) * (z1 + z2)
        ny += (z1 - z2) * (x1 + x2)
        nz += (x1 - x2) * (y1 + y2)
    return (nx, ny, nz)


def _resolve_section(
    section_id: str,
    section_map: dict[str, Section],
) -> Section | None:
    sec = section_map.get(section_id)
    if sec is not None:
        return sec
    try:
        return parse_section(section_id, "DEFAULT")
    except ValueError:
        return None


def get_or_create_member_profile(
    writer: Any,
    section_id: str,
    section_map: dict[str, Section],
    profile_cache: dict[str, tuple[int, float, float, str]],
) -> tuple[int, float, float, str]:
    """Return ``(profile_eid, depth_h, width_b, material_id)`` cached by ``section_id``."""
    cached = profile_cache.get(section_id)
    if cached is not None:
        return cached

    sec = _resolve_section(section_id, section_map)
    profile_name = writer.encode_str(section_id) if section_id else "$"
    if sec is None:
        h = 0.35
        b = 0.35
        pid = writer.add(
            "IFCRECTANGLEPROFILEDEF",
            ".AREA.",
            profile_name,
            "$",
            writer.format_real(b),
            writer.format_real(h),
        )
        info = (pid, h, b, "")
        profile_cache[section_id] = info
        return info

    dims = sec.dims
    shape = (sec.shape or "").strip().lower()
    mat_id = sec.material_id or ""

    if shape == "i_section":
        h = max(float(dims.get("h", 0.35)), 0.02)
        bf = max(float(dims.get("bf", dims.get("b", 0.25))), 0.02)
        tw = min(max(float(dims.get("tw", 0.01)), 0.002), 0.8 * bf)
        tf = min(max(float(dims.get("tf", 0.015)), 0.002), 0.45 * h)
        pid = writer.add(
            "IFCISHAPEPROFILEDEF",
            ".AREA.",
            profile_name,
            "$",
            writer.format_real(bf),
            writer.format_real(h),
            writer.format_real(tw),
            writer.format_real(tf),
            "$",
            "$",
            "$",
        )
        info = (pid, h, bf, mat_id)
    elif shape == "box":
        h = max(float(dims.get("h", dims.get("t3", 0.35))), 0.02)
        b = max(float(dims.get("b", dims.get("t2", 0.35))), 0.02)
        tw = max(float(dims.get("tw", dims.get("tf", 0.01))), 0.002)
        if tw >= 0.49 * min(b, h):
            pid = writer.add(
                "IFCRECTANGLEPROFILEDEF",
                ".AREA.",
                profile_name,
                "$",
                writer.format_real(b),
                writer.format_real(h),
            )
        else:
            pid = writer.add(
                "IFCRECTANGLEHOLLOWPROFILEDEF",
                ".AREA.",
                profile_name,
                "$",
                writer.format_real(b),
                writer.format_real(h),
                writer.format_real(tw),
                "$",
                "$",
            )
        info = (pid, h, b, mat_id)
    elif shape in _PIPE_SHAPE_NAMES:
        od = max(float(dims.get("od", dims.get("d", 0.35))), 0.02)
        tw = max(float(dims.get("tw", dims.get("t", 0.01))), 0.002)
        radius = 0.5 * od
        if tw >= 0.49 * od:
            pid = writer.add(
                "IFCCIRCLEPROFILEDEF",
                ".AREA.",
                profile_name,
                "$",
                writer.format_real(radius),
            )
        else:
            pid = writer.add(
                "IFCCIRCLEHOLLOWPROFILEDEF",
                ".AREA.",
                profile_name,
                "$",
                writer.format_real(radius),
                writer.format_real(tw),
            )
        info = (pid, od, od, mat_id)
    elif shape == "tapered":
        h_i = max(float(dims.get("h_i", dims.get("h", 0.35))), 0.02)
        h_j = max(float(dims.get("h_j", h_i)), 0.02)
        b_i = max(
            float(dims.get("bf_i", dims.get("b_i", dims.get("bf", dims.get("b", 0.25))))),
            0.02,
        )
        b_j = max(float(dims.get("bf_j", dims.get("b_j", b_i))), 0.02)
        h = 0.5 * (h_i + h_j)
        b = 0.5 * (b_i + b_j)
        pid = writer.add(
            "IFCRECTANGLEPROFILEDEF",
            ".AREA.",
            profile_name,
            "$",
            writer.format_real(b),
            writer.format_real(h),
        )
        info = (pid, h, b, mat_id)
    else:
        h = max(float(dims.get("h", dims.get("t3", 0.35))), 0.02)
        b = max(float(dims.get("b", dims.get("t2", 0.35))), 0.02)
        pid = writer.add(
            "IFCRECTANGLEPROFILEDEF",
            ".AREA.",
            profile_name,
            "$",
            writer.format_real(b),
            writer.format_real(h),
        )
        info = (pid, h, b, mat_id)

    profile_cache[section_id] = info
    return info


def cardinal_point_factors(cardinal_point: int) -> tuple[float, float]:
    """Return ``(cp_e2, cp_e3)`` shift multipliers matching ``mesh_builders.py``."""
    cp_e2 = 0.0
    cp_e3 = 0.0
    if cardinal_point in (1, 2, 3):
        cp_e2 = 0.5
    elif cardinal_point in (7, 8, 9):
        cp_e2 = -0.5
    if cardinal_point in (1, 4, 7):
        cp_e3 = 0.5
    elif cardinal_point in (3, 6, 9):
        cp_e3 = -0.5
    return cp_e2, cp_e3


def resolve_member_axes(
    member: Member,
    p_i: tuple[float, float, float],
    p_j: tuple[float, float, float],
) -> tuple[
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
]:
    """Return orthonormal CSI axes ``(e1, e2, e3)`` for a frame member."""
    axes = member.local_axes
    if axes is None:
        axes = compute_csi_axes(p_i, p_j, member.beta)

    e1 = vec_unit(tuple(float(c) for c in axes.e1))
    if e1 is None:
        axes = compute_csi_axes(p_i, p_j, member.beta)
        e1 = vec_unit(tuple(float(c) for c in axes.e1))
        assert e1 is not None

    e2_raw = tuple(float(c) for c in axes.e2)
    e2_proj = (
        e2_raw[0] - vec_dot(e2_raw, e1) * e1[0],
        e2_raw[1] - vec_dot(e2_raw, e1) * e1[1],
        e2_raw[2] - vec_dot(e2_raw, e1) * e1[2],
    )
    e2 = vec_unit(e2_proj)
    if e2 is None:
        fallback = compute_csi_axes(p_i, p_j, member.beta)
        e2 = vec_unit(tuple(float(c) for c in fallback.e2))
        assert e2 is not None

    e3 = vec_unit(vec_cross(e1, e2))
    assert e3 is not None
    return e1, e2, e3


def build_member_geometry(
    writer: Any,
    member: Member,
    p_i: tuple[float, float, float],
    p_j: tuple[float, float, float],
    length: float,
    section_map: dict[str, Section],
    profile_cache: dict[str, tuple[int, float, float, str]],
    storey_lp_id: int,
    storey_elev: float,
    body_subctx_id: int,
    world_ax2p_id: int,
    dir_pos_z_id: int,
) -> tuple[int, int, str]:
    """Build ``(local_placement_id, product_def_shape_id, material_id)`` for a frame member."""
    e1, e2, e3 = resolve_member_axes(member, p_i, p_j)
    profile_id, depth_h, width_b, mat_id = get_or_create_member_profile(
        writer,
        member.section_id,
        section_map,
        profile_cache,
    )

    # Cardinal point & local insertion offsets matching mesh_builders.py
    cp_e2, cp_e3 = cardinal_point_factors(int(getattr(member, "cardinal_point", 10)))
    off = getattr(member, "offset_local", (0.0, 0.0, 0.0))
    off_1 = float(off[0])
    off_2 = float(off[1]) + cp_e2 * depth_h
    off_3 = float(off[2]) + cp_e3 * width_b
    p_i_shifted = (
        p_i[0] + off_1 * e1[0] + off_2 * e2[0] + off_3 * e3[0],
        p_i[1] + off_1 * e1[1] + off_2 * e2[1] + off_3 * e3[1],
        p_i[2] + off_1 * e1[2] + off_2 * e2[2] + off_3 * e3[2],
    )

    loc_pt_id = writer.point3d(
        p_i_shifted[0],
        p_i_shifted[1],
        p_i_shifted[2] - storey_elev,
    )
    axis_dir_id = writer.direction3d(e1[0], e1[1], e1[2])
    ref_dir_id = writer.direction3d(e3[0], e3[1], e3[2])
    ax2p_id = writer.axis2placement3d(loc_pt_id, axis_dir_id, ref_dir_id)
    elem_lp_id = writer.local_placement(storey_lp_id, ax2p_id)

    solid_id = writer.add(
        "IFCEXTRUDEDAREASOLID",
        writer.ref(profile_id),
        writer.ref(world_ax2p_id),
        writer.ref(dir_pos_z_id),
        writer.format_real(length),
    )
    shape_rep_id = writer.add(
        "IFCSHAPEREPRESENTATION",
        writer.ref(body_subctx_id),
        "'Body'",
        "'SweptSolid'",
        writer.ref_list([solid_id]),
    )
    prod_shape_id = writer.add(
        "IFCPRODUCTDEFINITIONSHAPE",
        "$",
        "$",
        writer.ref_list([shape_rep_id]),
    )
    return elem_lp_id, prod_shape_id, mat_id


def build_area_geometry(
    writer: Any,
    area: Area,
    pts: list[tuple[float, float, float]],
    storey_lp_id: int,
    storey_elev: float,
    body_subctx_id: int,
    identity_ax2p_id: int,
    dir_pos_z_id: int,
    dir_neg_z_id: int,
) -> tuple[int, int] | None:
    """Build ``(local_placement_id, product_def_shape_id)`` for a slab or wall."""
    raw_normal = newell_normal(pts)
    n_hat = vec_unit(raw_normal)
    atype = (area.type or "").strip().lower()
    thickness = max(float(area.thickness), 0.01)

    if atype == "wall":
        if n_hat is None:
            return None
        if abs(n_hat[2]) < 0.9:
            u_cand = vec_cross((0.0, 0.0, 1.0), n_hat)
            u_axis = vec_unit(u_cand)
        else:
            ref = (1.0, 0.0, 0.0) if abs(n_hat[0]) < 0.9 else (0.0, 1.0, 0.0)
            dot_rn = vec_dot(ref, n_hat)
            u_axis = vec_unit(
                (ref[0] - dot_rn * n_hat[0], ref[1] - dot_rn * n_hat[1], ref[2] - dot_rn * n_hat[2])
            )
        if u_axis is None:
            return None
        v_axis = vec_unit(vec_cross(n_hat, u_axis))
        if v_axis is None:
            return None

        p0 = pts[0]
        origin = (
            p0[0] - 0.5 * thickness * n_hat[0],
            p0[1] - 0.5 * thickness * n_hat[1],
            p0[2] - 0.5 * thickness * n_hat[2],
        )
        extrude_dir_id = dir_pos_z_id
    else:
        if n_hat is None:
            n_hat = (0.0, 0.0, 1.0)
        elif n_hat[2] < 0.0:
            n_hat = (-n_hat[0], -n_hat[1], -n_hat[2])

        ref = (1.0, 0.0, 0.0) if abs(n_hat[0]) < 0.9 else (0.0, 1.0, 0.0)
        dot_rn = vec_dot(ref, n_hat)
        u_axis = vec_unit(
            (ref[0] - dot_rn * n_hat[0], ref[1] - dot_rn * n_hat[1], ref[2] - dot_rn * n_hat[2])
        )
        if u_axis is None:
            return None
        v_axis = vec_unit(vec_cross(n_hat, u_axis))
        if v_axis is None:
            return None

        p0 = pts[0]
        origin = p0
        extrude_dir_id = dir_neg_z_id

    # Project polygon vertices onto the 2D local plane (u_axis, v_axis)
    poly_2d: list[tuple[float, float]] = []
    for pt in pts:
        rel = vec_sub(pt, p0)
        x2 = vec_dot(rel, u_axis)
        y2 = vec_dot(rel, v_axis)
        if not poly_2d or math.hypot(x2 - poly_2d[-1][0], y2 - poly_2d[-1][1]) > 1.0e-6:
            poly_2d.append((x2, y2))
    if len(poly_2d) >= 2 and math.hypot(
        poly_2d[-1][0] - poly_2d[0][0], poly_2d[-1][1] - poly_2d[0][1]
    ) <= 1.0e-6:
        poly_2d.pop()
    if len(poly_2d) < 3:
        return None

    pt2d_ids = [writer.point2d(x2, y2) for x2, y2 in poly_2d]
    pt2d_ids.append(pt2d_ids[0])
    polyline_id = writer.add("IFCPOLYLINE", writer.ref_list(pt2d_ids))
    profile_name = writer.encode_str(area.section_id) if area.section_id else writer.encode_str(area.id)
    profile_id = writer.add(
        "IFCARBITRARYCLOSEDPROFILEDEF",
        ".AREA.",
        profile_name,
        writer.ref(polyline_id),
    )

    solid_id = writer.add(
        "IFCEXTRUDEDAREASOLID",
        writer.ref(profile_id),
        writer.ref(identity_ax2p_id),
        writer.ref(extrude_dir_id),
        writer.format_real(thickness),
    )
    shape_rep_id = writer.add(
        "IFCSHAPEREPRESENTATION",
        writer.ref(body_subctx_id),
        "'Body'",
        "'SweptSolid'",
        writer.ref_list([solid_id]),
    )
    prod_shape_id = writer.add(
        "IFCPRODUCTDEFINITIONSHAPE",
        "$",
        "$",
        writer.ref_list([shape_rep_id]),
    )

    loc_pt_id = writer.point3d(origin[0], origin[1], origin[2] - storey_elev)
    axis_dir_id = writer.direction3d(n_hat[0], n_hat[1], n_hat[2])
    ref_dir_id = writer.direction3d(u_axis[0], u_axis[1], u_axis[2])
    ax2p_id = writer.axis2placement3d(loc_pt_id, axis_dir_id, ref_dir_id)
    lp_id = writer.local_placement(storey_lp_id, ax2p_id)
    return lp_id, prod_shape_id


__all__ = [
    "build_area_geometry",
    "build_member_geometry",
    "cardinal_point_factors",
    "get_or_create_member_profile",
    "newell_normal",
    "resolve_member_axes",
    "vec_cross",
    "vec_dot",
    "vec_norm",
    "vec_sub",
    "vec_unit",
]
