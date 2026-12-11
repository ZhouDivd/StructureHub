"""Shared constants, ID/section/material helpers, 2D math, and atomic beam splitting engine."""

from __future__ import annotations

import math
from typing import Callable, Sequence

from structai.usm import (
    Material,
    Member,
    Node,
    Section,
    UsmModel,
    compute_csi_axes,
    parse_section,
)
from structai.viewer.editor import RELEASE_PRESETS, Dof6, ModelEditSession
from structai.viewer.layout2d.working_plane import WorkingPlane

DEFAULT_NODE_TOL_M = 0.005  # 5 mm node snap/merge tolerance

_VALID_SECTION_SHAPES = frozenset(
    {"rect", "i_section", "pipe", "box", "slab", "wall", "tapered", "user"}
)


def _unique_id(prefix: str, existing: set[str]) -> str:
    idx = 1
    while True:
        cand = f"{prefix}{idx}"
        if cand not in existing:
            existing.add(cand)
            return cand
        idx += 1


def _find_node_near(
    nodes: Sequence[Node],
    xyz: tuple[float, float, float],
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> Node | None:
    best: Node | None = None
    best_d = tol_m
    tx, ty, tz = float(xyz[0]), float(xyz[1]), float(xyz[2])
    for n in nodes:
        d = math.sqrt((n.xyz[0] - tx) ** 2 + (n.xyz[1] - ty) ** 2 + (n.xyz[2] - tz) ** 2)
        if d <= best_d:
            best_d = d
            best = n
    return best


def _ensure_material(
    model: UsmModel,
    material_id: str,
    *,
    is_steel: bool,
) -> tuple[str, Material | None]:
    want = (material_id or ("Q355" if is_steel else "C30")).strip() or ("Q355" if is_steel else "C30")
    for mat in model.materials:
        if mat.id.lower() == want.lower():
            return mat.id, None
    if not is_steel and want.upper().startswith("C"):
        fc_map = {"C25": 11900.0, "C30": 14300.0, "C35": 16700.0, "C40": 19100.0}
        e_map = {"C25": 2.80e7, "C30": 3.00e7, "C35": 3.15e7, "C40": 3.25e7}
        key = want.upper()
        mat = Material(
            id=key,
            type="concrete",
            grade=key,
            e=e_map.get(key, 3.00e7),
            nu=0.20,
            density=25.0,
            fc=fc_map.get(key, 14300.0),
        )
        return key, mat
    fy_map = {"Q235": 215000.0, "Q345": 305000.0, "Q355": 305000.0, "Q390": 345000.0}
    key = want.upper()
    mat = Material(
        id=key,
        type="steel",
        grade=key,
        e=2.06e8,
        nu=0.30,
        density=78.5,
        fy=fy_map.get(key, 305000.0),
    )
    return key, mat


def _ensure_section(
    model: UsmModel,
    section_spec: str,
    *,
    role: str = "beam",
) -> tuple[str, list[Section], list[Material]]:
    spec = (section_spec or "").strip()
    if not spec:
        spec = (
            "COL400x400"
            if role == "column"
            else ("H350x175x7x11" if role == "brace" else "BEAM300x600")
        )
    for sec in model.sections:
        if sec.id.lower() == spec.lower():
            return sec.id, [], []
    upper = spec.upper()
    is_steel = upper.startswith(("H", "I", "PIPE", "CHS", "P", "D", "BOX", "RHS", "SHS", "TH"))
    default_mat_id = (
        next((m.id for m in model.materials if m.type == "steel"), "Q355")
        if is_steel
        else next((m.id for m in model.materials if m.type == "concrete"), "C30")
    )
    mat_id, new_mat = _ensure_material(model, default_mat_id, is_steel=is_steel)
    # Normalize prefixes like C400x400 -> 400x400 if needed for parse_section
    parse_spec = (
        spec[1:]
        if (upper.startswith("C") and "X" in upper and not upper.startswith(("COL", "CHS")))
        else spec
    )
    sec = parse_section(parse_spec, mat_id)
    if sec.id != spec:
        sec = sec.model_copy(update={"id": spec})
    return sec.id, [sec], ([new_mat] if new_mat is not None else [])


def _ensure_section_with_material(
    model: UsmModel,
    section_spec: str,
    *,
    role: str = "beam",
    material_id: str = "",
) -> tuple[str, list[Section], list[Material]]:
    spec = (section_spec or "").strip()
    if not spec:
        spec = (
            "COL400x400"
            if role == "column"
            else ("H350x175x7x11" if role == "brace" else "BEAM300x600")
        )
    for sec in model.sections:
        if sec.id.lower() == spec.lower():
            return sec.id, [], []

    mat_req = (material_id or "").strip()
    if not mat_req:
        return _ensure_section(model, spec, role=role)

    upper = spec.upper()
    is_steel = upper.startswith(
        ("H", "I", "PIPE", "CHS", "P", "D", "BOX", "RHS", "SHS", "TH")
    ) or mat_req.upper().startswith(("Q", "S"))
    mat_id, new_mat = _ensure_material(model, mat_req, is_steel=is_steel)
    parse_spec = (
        spec[1:]
        if (upper.startswith("C") and "X" in upper and not upper.startswith(("COL", "CHS")))
        else spec
    )
    sec = parse_section(parse_spec, mat_id)
    if sec.id != spec:
        sec = sec.model_copy(update={"id": spec})
    return sec.id, [sec], ([new_mat] if new_mat is not None else [])


def _point_to_segment_param_2d(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> tuple[float, float]:
    dx = bx - ax
    dy = by - ay
    len_sq = dx * dx + dy * dy
    if len_sq <= 1e-18:
        return (0.0, math.hypot(px - ax, py - ay))
    t = ((px - ax) * dx + (py - ay) * dy) / len_sq
    t_clamped = max(0.0, min(1.0, t))
    dist = math.hypot(px - (ax + t_clamped * dx), py - (ay + t_clamped * dy))
    return (t, dist)


def _segment_intersect_2d(
    ax1: float,
    ay1: float,
    ax2: float,
    ay2: float,
    bx1: float,
    by1: float,
    bx2: float,
    by2: float,
    *,
    tol: float = 1e-7,
) -> tuple[float, float, float, float] | None:
    """Return ``(ix, iy, t_a, t_b)`` when segments intersect, else ``None``."""
    adx = ax2 - ax1
    ady = ay2 - ay1
    bdx = bx2 - bx1
    bdy = by2 - by1
    denom = adx * bdy - ady * bdx
    if abs(denom) <= tol:
        return None
    cdx = bx1 - ax1
    cdy = by1 - ay1
    ta = (cdx * bdy - cdy * bdx) / denom
    tb = (cdx * ady - cdy * adx) / denom
    if -1e-5 <= ta <= 1.0 + 1e-5 and -1e-5 <= tb <= 1.0 + 1e-5:
        ta_c = max(0.0, min(1.0, ta))
        tb_c = max(0.0, min(1.0, tb))
        return (ax1 + ta_c * adx, ay1 + ta_c * ady, ta_c, tb_c)
    return None


def _compute_axes_safe(
    p_i: tuple[float, float, float],
    p_j: tuple[float, float, float],
    beta: float,
) -> object:
    return compute_csi_axes(p_i, p_j, beta_deg=beta)


def _polygon_signed_area_and_centroid(
    poly: Sequence[tuple[float, float]],
) -> tuple[float, tuple[float, float]]:
    n = len(poly)
    if n < 3:
        return (0.0, (0.0, 0.0))
    twice_a = 0.0
    cx_sum = 0.0
    cy_sum = 0.0
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        twice_a += cross
        cx_sum += (x0 + x1) * cross
        cy_sum += (y0 + y1) * cross
    area = 0.5 * twice_a
    if abs(area) <= 1e-12:
        xs = [p[0] for p in poly]
        ys = [p[1] for p in poly]
        return (0.0, (sum(xs) / n, sum(ys) / n))
    return (area, (cx_sum / (3.0 * twice_a), cy_sum / (3.0 * twice_a)))


def _point_in_polygon(pt: tuple[float, float], poly: Sequence[tuple[float, float]]) -> bool:
    px, py = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if ((y1 > py) != (y2 > py)) and (px < (x2 - x1) * (py - y1) / (y2 - y1 + 1e-18) + x1):
            inside = not inside
    return inside


def _clip_scanline_to_polygon(
    poly_uv: Sequence[tuple[float, float]],
    fixed_coord: float,
    *,
    horizontal: bool,
    min_len_m: float = 0.20,
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Intersect an axis-aligned line ``v=fixed`` (or ``u=fixed``) with a polygon."""
    hits: list[float] = []
    n = len(poly_uv)
    for i in range(n):
        u1, v1 = poly_uv[i]
        u2, v2 = poly_uv[(i + 1) % n]
        a1, b1 = (v1, u1) if horizontal else (u1, v1)
        a2, b2 = (v2, u2) if horizontal else (u2, v2)
        if (a1 <= fixed_coord < a2) or (a2 <= fixed_coord < a1):
            t = (fixed_coord - a1) / (a2 - a1)
            hits.append(b1 + t * (b2 - b1))
    hits.sort()
    spans: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for k in range(0, len(hits) - 1, 2):
        c0, c1 = hits[k], hits[k + 1]
        if c1 - c0 >= min_len_m:
            if horizontal:
                spans.append(((c0, fixed_coord), (c1, fixed_coord)))
            else:
                spans.append(((fixed_coord, c0), (fixed_coord, c1)))
    return spans


def _split_member_pair(
    existing_m: Member,
    ni: Node,
    nj: Node,
    split_node: Node,
    *,
    existing_mids: set[str],
    free_rel: Dof6,
) -> tuple[Member, Member]:
    """Split ``existing_m`` at ``split_node`` into ``(ma, mb)`` preserving properties & releases."""
    mid_a = _unique_id(f"{existing_m.id}_A", existing_mids)
    mid_b = _unique_id(f"{existing_m.id}_B", existing_mids)
    ma = Member(
        id=mid_a,
        i_node=existing_m.i_node,
        j_node=split_node.id,
        section_id=existing_m.section_id,
        role=existing_m.role,
        local_axes=_compute_axes_safe(ni.xyz, split_node.xyz, existing_m.beta),  # type: ignore[arg-type]
        beta=existing_m.beta,
        releases_i=existing_m.releases_i,
        releases_j=free_rel,
        cardinal_point=existing_m.cardinal_point,
        offset_local=existing_m.offset_local,
        group=existing_m.group,
    )
    mb = Member(
        id=mid_b,
        i_node=split_node.id,
        j_node=existing_m.j_node,
        section_id=existing_m.section_id,
        role=existing_m.role,
        local_axes=_compute_axes_safe(split_node.xyz, nj.xyz, existing_m.beta),  # type: ignore[arg-type]
        beta=existing_m.beta,
        releases_i=free_rel,
        releases_j=existing_m.releases_j,
        cardinal_point=existing_m.cardinal_point,
        offset_local=existing_m.offset_local,
        group=existing_m.group,
    )
    return ma, mb


def _split_existing_beams_at_segment(
    *,
    model: UsmModel,
    plane: WorkingPlane,
    p1_xyz: tuple[float, float, float],
    p2_xyz: tuple[float, float, float],
    n_start: Node,
    n_end: Node,
    all_nodes: list[Node],
    node_map: dict[str, Node],
    working_beams: list[tuple[int | None, Member]],
    existing_nids: set[str],
    existing_mids: set[str],
    added_nodes: list[Node],
    added_members: list[Member],
    removed_members: list[tuple[int, Member]],
    removed_line_loads: list[tuple[int, object]],
    tol_m: float,
    free_rel: Dof6,
) -> tuple[list[Node], list[tuple[int | None, Member]]]:
    """Split co-planar existing beams & collect interior nodes along ``p1_xyz -> p2_xyz``."""
    if plane.kind not in ("story_plan", "z_cut", "top_all"):
        return ([n_start, n_end], working_beams)

    def _get_or_add_node(xyz: tuple[float, float, float]) -> Node:
        found = _find_node_near(all_nodes, xyz, tol_m)
        if found is not None:
            return found
        nid = _unique_id("N", existing_nids)
        nd = Node(id=nid, xyz=xyz)
        all_nodes.append(nd)
        added_nodes.append(nd)
        node_map[nd.id] = nd
        return nd

    def _retire_member(orig_idx: int | None, existing_m: Member) -> None:
        if orig_idx is not None:
            removed_members.append((orig_idx, existing_m))
            for l_idx, ll in enumerate(model.loads.line):
                if ll.member_id == existing_m.id:
                    removed_line_loads.append((l_idx, ll))
        else:
            added_members[:] = [am for am in added_members if am.id != existing_m.id]

    z_ref = plane.z_top_m
    new_splits: list[tuple[float, Node]] = []

    # 1. Snap/split if the new beam passes through existing co-planar nodes (e.g. column tops)
    for cand_n in list(all_nodes):
        if cand_n.id in (n_start.id, n_end.id):
            continue
        if plane.kind != "top_all" and abs(cand_n.xyz[2] - z_ref) > plane.slice_tol_m:
            continue
        t_proj, dist = _point_to_segment_param_2d(
            cand_n.xyz[0], cand_n.xyz[1], p1_xyz[0], p1_xyz[1], p2_xyz[0], p2_xyz[1]
        )
        if 0.005 < t_proj < 0.995 and dist <= max(tol_m, 0.02):
            new_splits.append((t_proj, cand_n))

    # 2. Split intersecting co-planar existing beams (endpoint T-junctions & crossings)
    next_working: list[tuple[int | None, Member]] = []
    for orig_idx, existing_m in working_beams:
        ni = node_map.get(existing_m.i_node)
        nj = node_map.get(existing_m.j_node)
        if ni is None or nj is None:
            next_working.append((orig_idx, existing_m))
            continue
        if plane.kind != "top_all" and (
            abs(ni.xyz[2] - z_ref) > plane.slice_tol_m or abs(nj.xyz[2] - z_ref) > plane.slice_tol_m
        ):
            next_working.append((orig_idx, existing_m))
            continue

        # Check if start or end node lands on an existing co-planar beam (T-junction split)
        split_at_endpoint = False
        for pt_xyz, nd_ref in ((p1_xyz, n_start), (p2_xyz, n_end)):
            t_old, dist = _point_to_segment_param_2d(
                pt_xyz[0], pt_xyz[1], ni.xyz[0], ni.xyz[1], nj.xyz[0], nj.xyz[1]
            )
            if 0.002 < t_old < 0.998 and dist <= max(tol_m, 0.02) and nd_ref.id not in (ni.id, nj.id):
                _retire_member(orig_idx, existing_m)
                ma, mb = _split_member_pair(
                    existing_m, ni, nj, nd_ref, existing_mids=existing_mids, free_rel=free_rel
                )
                added_members.extend((ma, mb))
                next_working.extend(((None, ma), (None, mb)))
                split_at_endpoint = True
                break
        if split_at_endpoint:
            continue

        hit = _segment_intersect_2d(
            p1_xyz[0],
            p1_xyz[1],
            p2_xyz[0],
            p2_xyz[1],
            ni.xyz[0],
            ni.xyz[1],
            nj.xyz[0],
            nj.xyz[1],
        )
        if hit is None:
            next_working.append((orig_idx, existing_m))
            continue
        ix, iy, t_new, t_old = hit
        if not (0.002 < t_new < 0.998 or 0.002 < t_old < 0.998):
            next_working.append((orig_idx, existing_m))
            continue
        z_ix = 0.5 * (p1_xyz[2] + p2_xyz[2])
        ix_node = _get_or_add_node((ix, iy, z_ix))
        if 0.002 < t_new < 0.998:
            new_splits.append((t_new, ix_node))
        if 0.002 < t_old < 0.998 and ix_node.id not in (ni.id, nj.id):
            _retire_member(orig_idx, existing_m)
            ma, mb = _split_member_pair(
                existing_m, ni, nj, ix_node, existing_mids=existing_mids, free_rel=free_rel
            )
            added_members.extend((ma, mb))
            next_working.extend(((None, ma), (None, mb)))
        else:
            next_working.append((orig_idx, existing_m))

    new_splits.sort(key=lambda item: item[0])
    chain: list[Node] = [n_start]
    seen_ids = {n_start.id}
    for _t, nd in new_splits:
        if nd.id not in seen_ids and nd.id != n_end.id:
            chain.append(nd)
            seen_ids.add(nd.id)
    if n_end.id not in seen_ids:
        chain.append(n_end)
    return (chain, next_working)


def _commit_beam_segments_atomic(
    session: ModelEditSession,
    plane: WorkingPlane,
    segments_uv: Sequence[tuple[tuple[float, float], tuple[float, float]]],
    *,
    label: str | Callable[[list[str]], str],
    section_spec: str,
    material_id: str,
    role: str,
    pin_ends: bool,
    pin_outer_chain: bool,
    auto_split: bool,
    beta: float,
    cardinal_point: int,
    offset_local: tuple[float, float, float],
    group: str | None,
    tol_m: float,
    segment_outer_flags: Sequence[tuple[bool, bool]] | None = None,
    skip_existing_duplicates: bool = False,
    pre_all_nodes: list[Node] | None = None,
    pre_existing_nids: set[str] | None = None,
    pre_existing_mids: set[str] | None = None,
    pre_added_nodes: list[Node] | None = None,
    pre_removed_members: list[tuple[int, Member]] | None = None,
    pre_added_members: list[Member] | None = None,
    pre_removed_line_loads: list[tuple[int, object]] | None = None,
) -> list[str]:
    model = session.model
    sec_id, added_secs, added_mats = _ensure_section_with_material(
        model, section_spec, role=role, material_id=material_id
    )

    all_nodes: list[Node] = list(pre_all_nodes) if pre_all_nodes is not None else list(model.nodes)
    existing_nids = pre_existing_nids if pre_existing_nids is not None else {n.id for n in all_nodes}
    existing_mids = pre_existing_mids if pre_existing_mids is not None else {m.id for m in model.members}
    added_nodes: list[Node] = list(pre_added_nodes or [])
    removed_members: list[tuple[int, Member]] = list(pre_removed_members or [])
    added_members: list[Member] = list(pre_added_members or [])
    removed_line_loads: list[tuple[int, object]] = list(pre_removed_line_loads or [])

    removed_orig_indices = {idx for idx, _m in removed_members}
    working_beams: list[tuple[int | None, Member]] = []
    for idx, m in enumerate(model.members):
        if idx in removed_orig_indices:
            continue
        if (m.role or "").lower() in ("beam", "truss"):
            working_beams.append((idx, m))
    for m in added_members:
        if (m.role or "").lower() in ("beam", "truss"):
            working_beams.append((None, m))

    node_map: dict[str, Node] = {n.id: n for n in all_nodes}

    def _get_or_add_node(xyz: tuple[float, float, float]) -> Node:
        found = _find_node_near(all_nodes, xyz, tol_m)
        if found is not None:
            return found
        nid = _unique_id("N", existing_nids)
        nd = Node(id=nid, xyz=xyz)
        all_nodes.append(nd)
        added_nodes.append(nd)
        node_map[nd.id] = nd
        return nd

    created_ids: list[str] = []
    pin_i_rel, pin_j_rel = RELEASE_PRESETS["PIN_PIN"]
    free_rel = RELEASE_PRESETS["FIXED_FIXED"][0]
    prefix = "B" if role == "beam" else "G"

    pending_chains: list[tuple[list[Node], bool, bool]] = []
    for seg_idx, (seg_u1, seg_u2) in enumerate(segments_uv):
        if math.hypot(seg_u2[0] - seg_u1[0], seg_u2[1] - seg_u1[1]) <= max(0.02, tol_m):
            continue
        p1_xyz = plane.unproject_point(seg_u1[0], seg_u1[1], at_bottom=False)
        p2_xyz = plane.unproject_point(seg_u2[0], seg_u2[1], at_bottom=False)
        n_start = _get_or_add_node(p1_xyz)
        n_end = _get_or_add_node(p2_xyz)
        if n_start.id == n_end.id:
            continue
        if skip_existing_duplicates and any(
            (em.i_node == n_start.id and em.j_node == n_end.id)
            or (em.i_node == n_end.id and em.j_node == n_start.id)
            for _idx, em in working_beams
        ):
            continue

        if auto_split:
            chain, working_beams = _split_existing_beams_at_segment(
                model=model,
                plane=plane,
                p1_xyz=p1_xyz,
                p2_xyz=p2_xyz,
                n_start=n_start,
                n_end=n_end,
                all_nodes=all_nodes,
                node_map=node_map,
                working_beams=working_beams,
                existing_nids=existing_nids,
                existing_mids=existing_mids,
                added_nodes=added_nodes,
                added_members=added_members,
                removed_members=removed_members,
                removed_line_loads=removed_line_loads,
                tol_m=tol_m,
                free_rel=free_rel,
            )
        else:
            chain = [n_start, n_end]

        if len(chain) >= 2:
            outer_i, outer_j = (
                segment_outer_flags[seg_idx] if segment_outer_flags is not None else (True, True)
            )
            pending_chains.append((chain, outer_i, outer_j))

    if not pending_chains and not removed_members:
        return []

    total_sub_segs = sum(len(ch) - 1 for ch, _oi, _oj in pending_chains)
    seg_counter = 0
    for chain, outer_i, outer_j in pending_chains:
        for idx in range(len(chain) - 1):
            ni, nj = chain[idx], chain[idx + 1]
            if ni.id == nj.id:
                seg_counter += 1
                continue
            if pin_ends:
                if pin_outer_chain:
                    rel_i = pin_i_rel if seg_counter == 0 else free_rel
                    rel_j = pin_j_rel if seg_counter == total_sub_segs - 1 else free_rel
                else:
                    rel_i = pin_i_rel if (outer_i and idx == 0) else free_rel
                    rel_j = pin_j_rel if (outer_j and idx == len(chain) - 2) else free_rel
            else:
                rel_i = free_rel
                rel_j = free_rel

            mid = _unique_id(prefix, existing_mids)
            created_ids.append(mid)
            added_members.append(
                Member(
                    id=mid,
                    i_node=ni.id,
                    j_node=nj.id,
                    section_id=sec_id,
                    role=role,  # type: ignore[arg-type]
                    local_axes=_compute_axes_safe(ni.xyz, nj.xyz, beta),  # type: ignore[arg-type]
                    beta=float(beta),
                    releases_i=rel_i,
                    releases_j=rel_j,
                    cardinal_point=int(cardinal_point),
                    offset_local=offset_local,
                    group=group,
                )
            )
            seg_counter += 1

    patch_label = label(created_ids) if callable(label) else label
    session.commit_geometry_patch(
        label=patch_label,
        added_nodes=added_nodes,
        removed_members=removed_members,
        added_members=added_members,
        removed_line_loads=removed_line_loads,
        added_sections=added_secs,
        added_materials=added_mats,
    )
    return created_ids
