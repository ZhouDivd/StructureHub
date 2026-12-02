"""Topology-protected 2D->3D semantic drawing & CAD modify operations over ``ModelEditSession``."""

from __future__ import annotations

import math
from typing import Sequence

from structai.usm import (
    Area,
    Material,
    Member,
    Node,
    Section,
    UsmModel,
    compute_csi_axes,
    parse_section,
)
from structai.viewer.editor import RELEASE_PRESETS, RESTRAINT_PRESETS, Dof6, ModelEditSession
from structai.viewer.layout2d.grids import circumcircle_from_3_points, sample_arc_points
from structai.viewer.layout2d.working_plane import WorkingPlane

DEFAULT_NODE_TOL_M = 0.005  # 5 mm node snap/merge tolerance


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
        spec = "COL400x400" if role == "column" else ("H350x175x7x11" if role == "brace" else "BEAM300x600")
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
    p_i: tuple[float, float, float], p_j: tuple[float, float, float], beta: float
) -> object:
    return compute_csi_axes(p_i, p_j, beta_deg=beta)


# ----------------------------------------------------------------------
# Semantic 2D -> 3D Draw Operations
# ----------------------------------------------------------------------
def draw_column(
    session: ModelEditSession,
    plane: WorkingPlane,
    uv: tuple[float, float],
    *,
    section_spec: str = "COL400x400",
    restraint: Dof6 | str | None = None,
    group: str | None = None,
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> str:
    """Draw a vertical column at planar ``uv`` spanning ``[z_bot_m, z_top_m]``."""
    if plane.kind not in ("story_plan", "z_cut", "top_all"):
        raise ValueError("Columns can only be placed on a horizontal plan working plane.")
    model = session.model
    bot_xyz = plane.unproject_point(uv[0], uv[1], at_bottom=True)
    top_xyz = plane.unproject_point(uv[0], uv[1], at_bottom=False)
    if abs(top_xyz[2] - bot_xyz[2]) < 0.1:
        bot_xyz = (bot_xyz[0], bot_xyz[1], top_xyz[2] - 3.6)

    existing_nids = {n.id for n in model.nodes}
    existing_mids = {m.id for m in model.members}
    added_nodes: list[Node] = []
    node_swaps: list[tuple[int, Node, Node]] = []

    res_tuple: Dof6 | None = (
        RESTRAINT_PRESETS[restraint.upper()]
        if isinstance(restraint, str) and restraint.upper() in RESTRAINT_PRESETS
        else (restraint if isinstance(restraint, tuple) else None)
    )

    n_bot = _find_node_near(model.nodes, bot_xyz, tol_m)
    if n_bot is None:
        nid_bot = _unique_id("N", existing_nids)
        n_bot = Node(id=nid_bot, xyz=bot_xyz, restraint=res_tuple or RESTRAINT_PRESETS["FREE"])
        added_nodes.append(n_bot)
    elif res_tuple is not None and n_bot.restraint != res_tuple:
        idx_b = next(i for i, n in enumerate(model.nodes) if n.id == n_bot.id)
        updated_bot = n_bot.model_copy(update={"restraint": res_tuple})
        node_swaps.append((idx_b, n_bot, updated_bot))
        n_bot = updated_bot

    n_top = _find_node_near(model.nodes, top_xyz, tol_m)
    if n_top is None:
        nid_top = _unique_id("N", existing_nids)
        n_top = Node(id=nid_top, xyz=top_xyz)
        added_nodes.append(n_top)

    sec_id, added_secs, added_mats = _ensure_section(model, section_spec, role="column")
    mid = _unique_id("C", existing_mids)
    member = Member(
        id=mid,
        i_node=n_bot.id,
        j_node=n_top.id,
        section_id=sec_id,
        role="column",
        local_axes=_compute_axes_safe(n_bot.xyz, n_top.xyz, 0.0),  # type: ignore[arg-type]
        group=group,
    )
    session.commit_geometry_patch(
        label=f"Draw column {mid} at ({uv[0]:.2f}, {uv[1]:.2f})",
        node_swaps=node_swaps,
        added_nodes=added_nodes,
        added_members=[member],
        added_sections=added_secs,
        added_materials=added_mats,
    )
    return mid


def draw_beam(
    session: ModelEditSession,
    plane: WorkingPlane,
    p1_uv: tuple[float, float],
    p2_uv: tuple[float, float],
    *,
    section_spec: str = "BEAM300x600",
    role: str = "beam",
    auto_split: bool = True,
    pin_ends: bool = False,
    beta: float = 0.0,
    cardinal_point: int = 8,
    offset_local: tuple[float, float, float] = (0.0, 0.0, 0.0),
    group: str | None = None,
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> list[str]:
    """Draw a beam between ``p1_uv`` and ``p2_uv`` with tolerance merge & intersection Auto-Split."""
    if math.hypot(p2_uv[0] - p1_uv[0], p2_uv[1] - p1_uv[1]) <= max(0.02, tol_m):
        raise ValueError("Beam length is too short.")

    model = session.model
    p1_xyz = plane.unproject_point(p1_uv[0], p1_uv[1], at_bottom=False)
    p2_xyz = plane.unproject_point(p2_uv[0], p2_uv[1], at_bottom=False)
    sec_id, added_secs, added_mats = _ensure_section(model, section_spec, role=role)

    existing_nids = {n.id for n in model.nodes}
    existing_mids = {m.id for m in model.members}
    all_nodes: list[Node] = list(model.nodes)
    added_nodes: list[Node] = []
    removed_members: list[tuple[int, Member]] = []
    added_members: list[Member] = []
    removed_line_loads: list[tuple[int, object]] = []

    def _get_or_add_node(xyz: tuple[float, float, float]) -> Node:
        found = _find_node_near(all_nodes, xyz, tol_m)
        if found is not None:
            return found
        nid = _unique_id("N", existing_nids)
        nd = Node(id=nid, xyz=xyz)
        all_nodes.append(nd)
        added_nodes.append(nd)
        return nd

    n_start = _get_or_add_node(p1_xyz)
    n_end = _get_or_add_node(p2_xyz)
    node_map = {n.id: n for n in all_nodes}

    # Collect interior split parameters along the new beam (0 < t < 1)
    new_beam_splits: list[tuple[float, Node]] = []

    if auto_split and plane.kind in ("story_plan", "z_cut", "top_all"):
        # 1. Snap/split if the new beam passes right through existing plane nodes (e.g. column tops)
        z_ref = plane.z_top_m
        for cand_n in list(model.nodes):
            if cand_n.id in (n_start.id, n_end.id):
                continue
            if plane.kind != "top_all" and abs(cand_n.xyz[2] - z_ref) > plane.slice_tol_m:
                continue
            t_proj, dist = _point_to_segment_param_2d(
                cand_n.xyz[0], cand_n.xyz[1], p1_xyz[0], p1_xyz[1], p2_xyz[0], p2_xyz[1]
            )
            if 0.005 < t_proj < 0.995 and dist <= max(tol_m, 0.02):
                new_beam_splits.append((t_proj, cand_n))

        # 2. Split intersecting co-planar existing beams cleanly
        for m_idx, existing_m in enumerate(model.members):
            if (existing_m.role or "").lower() not in ("beam", "truss"):
                continue
            ni = node_map.get(existing_m.i_node)
            nj = node_map.get(existing_m.j_node)
            if ni is None or nj is None:
                continue
            if plane.kind != "top_all" and (
                abs(ni.xyz[2] - z_ref) > plane.slice_tol_m or abs(nj.xyz[2] - z_ref) > plane.slice_tol_m
            ):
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
                continue
            ix, iy, t_new, t_old = hit
            if not (0.002 < t_new < 0.998 or 0.002 < t_old < 0.998):
                continue
            z_ix = 0.5 * (p1_xyz[2] + p2_xyz[2])
            ix_node = _get_or_add_node((ix, iy, z_ix))
            node_map[ix_node.id] = ix_node
            if 0.002 < t_new < 0.998:
                new_beam_splits.append((t_new, ix_node))
            if 0.002 < t_old < 0.998 and ix_node.id not in (ni.id, nj.id):
                removed_members.append((m_idx, existing_m))
                free_rel = RELEASE_PRESETS["FIXED_FIXED"][0]
                mid_a = _unique_id(f"{existing_m.id}_A", existing_mids)
                mid_b = _unique_id(f"{existing_m.id}_B", existing_mids)
                added_members.append(
                    Member(
                        id=mid_a,
                        i_node=existing_m.i_node,
                        j_node=ix_node.id,
                        section_id=existing_m.section_id,
                        role=existing_m.role,
                        local_axes=_compute_axes_safe(ni.xyz, ix_node.xyz, existing_m.beta),  # type: ignore[arg-type]
                        beta=existing_m.beta,
                        releases_i=existing_m.releases_i,
                        releases_j=free_rel,
                        cardinal_point=existing_m.cardinal_point,
                        offset_local=existing_m.offset_local,
                        group=existing_m.group,
                    )
                )
                added_members.append(
                    Member(
                        id=mid_b,
                        i_node=ix_node.id,
                        j_node=existing_m.j_node,
                        section_id=existing_m.section_id,
                        role=existing_m.role,
                        local_axes=_compute_axes_safe(ix_node.xyz, nj.xyz, existing_m.beta),  # type: ignore[arg-type]
                        beta=existing_m.beta,
                        releases_i=free_rel,
                        releases_j=existing_m.releases_j,
                        cardinal_point=existing_m.cardinal_point,
                        offset_local=existing_m.offset_local,
                        group=existing_m.group,
                    )
                )
                for l_idx, ll in enumerate(model.loads.line):
                    if ll.member_id == existing_m.id:
                        removed_line_loads.append((l_idx, ll))

    # Build deduplicated ordered node chain along new beam
    new_beam_splits.sort(key=lambda item: item[0])
    chain: list[Node] = [n_start]
    seen_ids = {n_start.id}
    for _t, nd in new_beam_splits:
        if nd.id not in seen_ids and nd.id != n_end.id:
            chain.append(nd)
            seen_ids.add(nd.id)
    if n_end.id not in seen_ids:
        chain.append(n_end)

    pin_i, pin_j = RELEASE_PRESETS["PIN_PIN"] if pin_ends else RELEASE_PRESETS["FIXED_FIXED"]
    free_rel = RELEASE_PRESETS["FIXED_FIXED"][0]
    created_beam_ids: list[str] = []
    prefix = "B" if role == "beam" else "G"
    for idx in range(len(chain) - 1):
        ni, nj = chain[idx], chain[idx + 1]
        mid = _unique_id(prefix, existing_mids)
        created_beam_ids.append(mid)
        added_members.append(
            Member(
                id=mid,
                i_node=ni.id,
                j_node=nj.id,
                section_id=sec_id,
                role=role,  # type: ignore[arg-type]
                local_axes=_compute_axes_safe(ni.xyz, nj.xyz, beta),  # type: ignore[arg-type]
                beta=float(beta),
                releases_i=pin_i if idx == 0 else free_rel,
                releases_j=pin_j if idx == len(chain) - 2 else free_rel,
                cardinal_point=int(cardinal_point),
                offset_local=offset_local,
                group=group,
            )
        )

    session.commit_geometry_patch(
        label=f"Draw {role} ({', '.join(created_beam_ids)})",
        added_nodes=added_nodes,
        removed_members=removed_members,
        added_members=added_members,
        removed_line_loads=removed_line_loads,
        added_sections=added_secs,
        added_materials=added_mats,
    )
    return created_beam_ids


def draw_shear_wall(
    session: ModelEditSession,
    plane: WorkingPlane,
    p1_uv: tuple[float, float],
    p2_uv: tuple[float, float],
    *,
    thickness_m: float = 0.25,
    material_id: str = "C30",
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> str:
    """Create a vertical shear wall ``Area(type='wall')`` along ``p1_uv -> p2_uv``."""
    if plane.kind not in ("story_plan", "z_cut", "top_all"):
        raise ValueError("Shear walls can only be drawn on a horizontal plan working plane.")
    if math.hypot(p2_uv[0] - p1_uv[0], p2_uv[1] - p1_uv[1]) <= 0.05:
        raise ValueError("Wall length must be > 0.05 m.")
    model = session.model
    bot1 = plane.unproject_point(p1_uv[0], p1_uv[1], at_bottom=True)
    bot2 = plane.unproject_point(p2_uv[0], p2_uv[1], at_bottom=True)
    top2 = plane.unproject_point(p2_uv[0], p2_uv[1], at_bottom=False)
    top1 = plane.unproject_point(p1_uv[0], p1_uv[1], at_bottom=False)

    existing_nids = {n.id for n in model.nodes}
    existing_aids = {a.id for a in model.areas}
    all_nodes = list(model.nodes)
    added_nodes: list[Node] = []
    corner_ids: list[str] = []
    for pt in (bot1, bot2, top2, top1):
        found = _find_node_near(all_nodes, pt, tol_m)
        if found is None:
            nid = _unique_id("N", existing_nids)
            found = Node(id=nid, xyz=pt)
            all_nodes.append(found)
            added_nodes.append(found)
        corner_ids.append(found.id)

    mat_id, new_mat = _ensure_material(model, material_id, is_steel=False)
    sec_spec = f"WALL{int(round(thickness_m * 1000))}"
    sec_id, added_secs, _ = _ensure_section(model, sec_spec, role="other")
    aid = _unique_id("W", existing_aids)
    wall = Area(
        id=aid,
        node_ids=corner_ids,
        type="wall",
        thickness=float(thickness_m),
        material_id=mat_id,
        section_id=sec_id,
    )
    session.commit_geometry_patch(
        label=f"Draw shear wall {aid}",
        added_nodes=added_nodes,
        added_areas=[wall],
        added_sections=added_secs,
        added_materials=[new_mat] if new_mat is not None else [],
    )
    return aid


def draw_slab(
    session: ModelEditSession,
    plane: WorkingPlane,
    polygon_uv: Sequence[tuple[float, float]],
    *,
    thickness_m: float = 0.12,
    material_id: str = "C30",
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> str:
    """Create a horizontal slab ``Area(type='slab')`` from a closed polygon on ``plane``."""
    if len(polygon_uv) < 3:
        raise ValueError("Slab polygon requires at least 3 vertices.")
    model = session.model
    existing_nids = {n.id for n in model.nodes}
    existing_aids = {a.id for a in model.areas}
    all_nodes = list(model.nodes)
    added_nodes: list[Node] = []
    node_ids: list[str] = []

    for u, v in polygon_uv:
        xyz = plane.unproject_point(u, v, at_bottom=False)
        found = _find_node_near(all_nodes, xyz, tol_m)
        if found is None:
            nid = _unique_id("N", existing_nids)
            found = Node(id=nid, xyz=xyz)
            all_nodes.append(found)
            added_nodes.append(found)
        if not node_ids or node_ids[-1] != found.id:
            node_ids.append(found.id)

    if len(node_ids) < 3:
        raise ValueError("Slab polygon collapsed below 3 distinct corners.")

    mat_id, new_mat = _ensure_material(model, material_id, is_steel=False)
    sec_spec = f"SLAB{int(round(thickness_m * 1000))}"
    sec_id, added_secs, _ = _ensure_section(model, sec_spec, role="other")
    aid = _unique_id("S", existing_aids)
    slab = Area(
        id=aid,
        node_ids=node_ids,
        type="slab",
        thickness=float(thickness_m),
        material_id=mat_id,
        section_id=sec_id,
    )
    session.commit_geometry_patch(
        label=f"Draw slab {aid}",
        added_nodes=added_nodes,
        added_areas=[slab],
        added_sections=added_secs,
        added_materials=[new_mat] if new_mat is not None else [],
    )
    return aid


def cut_rectangular_slab_opening(
    session: ModelEditSession,
    plane: WorkingPlane,
    p1_uv: tuple[float, float],
    p2_uv: tuple[float, float],
    *,
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> list[str]:
    """Punch a rectangular opening ``[p1, p2]`` into enclosing rectangular slab(s) cleanly."""
    hx0, hx1 = min(p1_uv[0], p2_uv[0]), max(p1_uv[0], p2_uv[0])
    hy0, hy1 = min(p1_uv[1], p2_uv[1]), max(p1_uv[1], p2_uv[1])
    if (hx1 - hx0) <= 0.05 or (hy1 - hy0) <= 0.05:
        raise ValueError("Opening width and height must both be > 0.05 m.")

    model = session.model
    node_map = {n.id: n for n in model.nodes}
    removed_areas: list[tuple[int, Area]] = []
    added_areas: list[Area] = []
    added_nodes: list[Node] = []
    all_nodes = list(model.nodes)
    existing_nids = {n.id for n in model.nodes}
    existing_aids = {a.id for a in model.areas}

    def _node_at(u: float, v: float) -> str:
        xyz = plane.unproject_point(u, v, at_bottom=False)
        found = _find_node_near(all_nodes, xyz, tol_m)
        if found is None:
            nid = _unique_id("N", existing_nids)
            found = Node(id=nid, xyz=xyz)
            all_nodes.append(found)
            added_nodes.append(found)
        return found.id

    for idx, area in enumerate(model.areas):
        if (area.type or "").lower() != "slab":
            continue
        pts = [node_map[nid].xyz for nid in area.node_ids if nid in node_map]
        if len(pts) < 3:
            continue
        if plane.kind != "top_all" and any(abs(p[2] - plane.z_top_m) > plane.slice_tol_m for p in pts):
            continue
        uvs = [plane.project_point(p) for p in pts]
        sx0, sx1 = min(p[0] for p in uvs), max(p[0] for p in uvs)
        sy0, sy1 = min(p[1] for p in uvs), max(p[1] for p in uvs)
        if hx1 <= sx0 + 1e-4 or hx0 >= sx1 - 1e-4 or hy1 <= sy0 + 1e-4 or hy0 >= sy1 - 1e-4:
            continue

        # Clamp hole inside slab extents and decompose remaining area into <= 4 non-overlapping strips
        cx0, cx1 = max(sx0, hx0), min(sx1, hx1)
        cy0, cy1 = max(sy0, hy0), min(sy1, hy1)
        strips = [
            (sx0, sy0, cx0, sy1),  # West strip
            (cx1, sy0, sx1, sy1),  # East strip
            (cx0, sy0, cx1, cy0),  # South strip
            (cx0, cy1, cx1, sy1),  # North strip
        ]
        removed_areas.append((idx, area))
        for rx0, ry0, rx1, ry1 in strips:
            if (rx1 - rx0) > 0.02 and (ry1 - ry0) > 0.02:
                nids = [
                    _node_at(rx0, ry0),
                    _node_at(rx1, ry0),
                    _node_at(rx1, ry1),
                    _node_at(rx0, ry1),
                ]
                aid = _unique_id("S", existing_aids)
                added_areas.append(
                    Area(
                        id=aid,
                        node_ids=nids,
                        type="slab",
                        thickness=area.thickness,
                        material_id=area.material_id,
                        section_id=area.section_id,
                    )
                )

    if not removed_areas:
        raise ValueError("No slab found intersecting the opening rectangle on this plane.")

    session.commit_geometry_patch(
        label=f"Cut slab opening ({len(added_areas)} panel(s))",
        added_nodes=added_nodes,
        removed_areas=removed_areas,
        added_areas=added_areas,
    )
    return [a.id for a in added_areas]


def draw_brace(
    session: ModelEditSession,
    plane: WorkingPlane,
    p1_uv: tuple[float, float],
    p2_uv: tuple[float, float],
    *,
    section_spec: str = "H250x250x9x14",
    pin_ends: bool = True,
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> list[str]:
    """Draw a diagonal brace ``Member(role='brace')`` on an elevation or spatial plane."""
    return draw_beam(
        session,
        plane,
        p1_uv,
        p2_uv,
        section_spec=section_spec,
        role="brace",
        auto_split=False,
        pin_ends=pin_ends,
        cardinal_point=10,
        tol_m=tol_m,
    )


def generate_orthogonal_frame_grid(
    session: ModelEditSession,
    *,
    origin_xy: tuple[float, float] = (0.0, 0.0),
    x_spans: Sequence[float] = (6.0, 6.0),
    y_spans: Sequence[float] = (6.0, 6.0),
    story_heights: Sequence[float] = (3.6,),
    col_section: str = "COL500x500",
    beam_section: str = "BEAM300x600",
    base_restraint: str = "FIXED",
    beam_cardinal_point: int = 8,
) -> dict[str, int]:
    """Generate a multi-bay orthogonal column/beam grid atomically (single Undo step)."""
    if not x_spans or not y_spans or not story_heights:
        raise ValueError("x_spans, y_spans, and story_heights must all be non-empty.")

    model = session.model
    xs = [float(origin_xy[0])]
    for dx in x_spans:
        xs.append(round(xs[-1] + float(dx), 4))
    ys = [float(origin_xy[1])]
    for dy in y_spans:
        ys.append(round(ys[-1] + float(dy), 4))
    zs = [0.0]
    for dz in story_heights:
        zs.append(round(zs[-1] + float(dz), 4))

    col_sec_id, col_secs, col_mats = _ensure_section(model, col_section, role="column")
    # Re-check against model + newly created sections/materials
    all_existing_secs = list(model.sections) + col_secs
    all_existing_mats = list(model.materials) + col_mats
    temp_model = model.model_copy(update={"sections": all_existing_secs, "materials": all_existing_mats})
    beam_sec_id, beam_secs, beam_mats = _ensure_section(temp_model, beam_section, role="beam")

    all_nodes = list(model.nodes)
    existing_nids = {n.id for n in all_nodes}
    existing_mids = {m.id for m in model.members}
    added_nodes: list[Node] = []
    added_members: list[Member] = []
    node_grid: dict[tuple[int, int, int], Node] = {}
    res_dof = RESTRAINT_PRESETS.get(base_restraint.upper(), RESTRAINT_PRESETS["FIXED"])

    for iz, z in enumerate(zs):
        for iy, y in enumerate(ys):
            for ix, x in enumerate(xs):
                xyz = (x, y, z)
                found = _find_node_near(all_nodes, xyz, DEFAULT_NODE_TOL_M)
                if found is None:
                    nid = _unique_id("N", existing_nids)
                    found = Node(
                        id=nid,
                        xyz=xyz,
                        restraint=res_dof if iz == 0 else RESTRAINT_PRESETS["FREE"],
                    )
                    all_nodes.append(found)
                    added_nodes.append(found)
                node_grid[(ix, iy, iz)] = found

    for iz in range(1, len(zs)):
        grp = f"{iz}F"
        for iy in range(len(ys)):
            for ix in range(len(xs)):
                nb = node_grid[(ix, iy, iz - 1)]
                nt = node_grid[(ix, iy, iz)]
                cid = _unique_id("C", existing_mids)
                added_members.append(
                    Member(
                        id=cid,
                        i_node=nb.id,
                        j_node=nt.id,
                        section_id=col_sec_id,
                        role="column",
                        local_axes=_compute_axes_safe(nb.xyz, nt.xyz, 0.0),  # type: ignore[arg-type]
                        group=grp,
                    )
                )
        for iy in range(len(ys)):
            for ix in range(len(xs) - 1):
                ni = node_grid[(ix, iy, iz)]
                nj = node_grid[(ix + 1, iy, iz)]
                bid = _unique_id("B", existing_mids)
                added_members.append(
                    Member(
                        id=bid,
                        i_node=ni.id,
                        j_node=nj.id,
                        section_id=beam_sec_id,
                        role="beam",
                        local_axes=_compute_axes_safe(ni.xyz, nj.xyz, 0.0),  # type: ignore[arg-type]
                        cardinal_point=int(beam_cardinal_point),
                        group=grp,
                    )
                )
        for ix in range(len(xs)):
            for iy in range(len(ys) - 1):
                ni = node_grid[(ix, iy, iz)]
                nj = node_grid[(ix, iy + 1, iz)]
                bid = _unique_id("B", existing_mids)
                added_members.append(
                    Member(
                        id=bid,
                        i_node=ni.id,
                        j_node=nj.id,
                        section_id=beam_sec_id,
                        role="beam",
                        local_axes=_compute_axes_safe(ni.xyz, nj.xyz, 0.0),  # type: ignore[arg-type]
                        cardinal_point=int(beam_cardinal_point),
                        group=grp,
                    )
                )

    session.commit_geometry_patch(
        label=f"Generate {len(x_spans)}x{len(y_spans)}x{len(story_heights)} frame grid",
        added_nodes=added_nodes,
        added_members=added_members,
        added_sections=col_secs + beam_secs,
        added_materials=col_mats + beam_mats,
    )
    return {"nodes": len(added_nodes), "members": len(added_members)}


# ----------------------------------------------------------------------
# CAD High-Frequency Modify Commands
# ----------------------------------------------------------------------
def move_2d_selection(
    session: ModelEditSession,
    plane: WorkingPlane,
    node_ids: Sequence[str],
    member_ids: Sequence[str],
    du: float,
    dv: float,
    *,
    sync_vertical_columns: bool = True,
) -> int:
    """Move selected nodes/members by ``(du, dv)`` on ``plane`` with optional column vertical sync."""
    model = session.model
    node_index = {n.id: i for i, n in enumerate(model.nodes)}
    target_nids: set[str] = set(nid for nid in node_ids if nid in node_index)
    for m in model.members:
        if m.id in set(member_ids):
            if m.i_node in node_index:
                target_nids.add(m.i_node)
            if m.j_node in node_index:
                target_nids.add(m.j_node)

    if not target_nids:
        return 0

    if sync_vertical_columns and plane.kind in ("story_plan", "z_cut"):
        # Propagate horizontally-aligned vertical column chains so columns remain plumb
        col_adj: dict[str, set[str]] = {}
        node_map = {n.id: n for n in model.nodes}
        for m in model.members:
            if (m.role or "").lower() != "column":
                continue
            ni = node_map.get(m.i_node)
            nj = node_map.get(m.j_node)
            if ni is None or nj is None:
                continue
            if math.hypot(nj.xyz[0] - ni.xyz[0], nj.xyz[1] - ni.xyz[1]) <= 0.05:
                col_adj.setdefault(m.i_node, set()).add(m.j_node)
                col_adj.setdefault(m.j_node, set()).add(m.i_node)
        stack = list(target_nids)
        while stack:
            cur = stack.pop()
            for nxt in col_adj.get(cur, ()):
                if nxt not in target_nids:
                    target_nids.add(nxt)
                    stack.append(nxt)

    dx, dy, dz = (
        (0.0, du, dv)
        if plane.kind == "elevation_x"
        else ((du, 0.0, dv) if plane.kind == "elevation_y" else (du, dv, 0.0))
    )
    node_swaps: list[tuple[int, Node, Node]] = []
    updated_pos: dict[str, tuple[float, float, float]] = {n.id: n.xyz for n in model.nodes}
    for nid in sorted(target_nids):
        idx = node_index[nid]
        old = model.nodes[idx]
        new_xyz = (old.xyz[0] + dx, old.xyz[1] + dy, old.xyz[2] + dz)
        updated_pos[nid] = new_xyz
        node_swaps.append((idx, old, old.model_copy(update={"xyz": new_xyz})))

    member_swaps: list[tuple[int, Member, Member]] = []
    for idx, m in enumerate(model.members):
        if m.i_node in target_nids or m.j_node in target_nids:
            pi = updated_pos[m.i_node]
            pj = updated_pos[m.j_node]
            if math.sqrt((pj[0] - pi[0]) ** 2 + (pj[1] - pi[1]) ** 2 + (pj[2] - pi[2]) ** 2) > 1e-6:
                member_swaps.append(
                    (idx, m, m.model_copy(update={"local_axes": _compute_axes_safe(pi, pj, m.beta)}))
                )

    session.commit_geometry_patch(
        label=f"Move {len(node_swaps)} node(s) by ({du:.2f}, {dv:.2f})",
        node_swaps=node_swaps,
        member_swaps=member_swaps,
    )
    return len(node_swaps)


def copy_or_array_members(
    session: ModelEditSession,
    plane: WorkingPlane,
    member_ids: Sequence[str],
    du: float,
    dv: float,
    *,
    repeat: int = 1,
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> list[str]:
    """Copy or linearly array ``member_ids`` by ``(du, dv)`` for ``repeat`` steps."""
    count = max(1, int(repeat))
    model = session.model
    node_map = {n.id: n for n in model.nodes}
    targets = [m for m in model.members if m.id in set(member_ids)]
    if not targets:
        return []

    dx, dy, dz = (
        (0.0, du, dv)
        if plane.kind == "elevation_x"
        else ((du, 0.0, dv) if plane.kind == "elevation_y" else (du, dv, 0.0))
    )
    all_nodes = list(model.nodes)
    existing_nids = {n.id for n in all_nodes}
    existing_mids = {m.id for m in model.members}
    added_nodes: list[Node] = []
    added_members: list[Member] = []

    for step in range(1, count + 1):
        for orig in targets:
            ni = node_map.get(orig.i_node)
            nj = node_map.get(orig.j_node)
            if ni is None or nj is None:
                continue
            p_i = (ni.xyz[0] + dx * step, ni.xyz[1] + dy * step, ni.xyz[2] + dz * step)
            p_j = (nj.xyz[0] + dx * step, nj.xyz[1] + dy * step, nj.xyz[2] + dz * step)
            n_i = _find_node_near(all_nodes, p_i, tol_m)
            if n_i is None:
                n_i = Node(id=_unique_id("N", existing_nids), xyz=p_i, restraint=ni.restraint)
                all_nodes.append(n_i)
                added_nodes.append(n_i)
            n_j = _find_node_near(all_nodes, p_j, tol_m)
            if n_j is None:
                n_j = Node(id=_unique_id("N", existing_nids), xyz=p_j, restraint=nj.restraint)
                all_nodes.append(n_j)
                added_nodes.append(n_j)
            mid = _unique_id(f"{orig.id}_C", existing_mids)
            added_members.append(
                Member(
                    id=mid,
                    i_node=n_i.id,
                    j_node=n_j.id,
                    section_id=orig.section_id,
                    role=orig.role,
                    local_axes=_compute_axes_safe(n_i.xyz, n_j.xyz, orig.beta),  # type: ignore[arg-type]
                    beta=orig.beta,
                    releases_i=orig.releases_i,
                    releases_j=orig.releases_j,
                    cardinal_point=orig.cardinal_point,
                    offset_local=orig.offset_local,
                    group=orig.group,
                )
            )

    session.commit_geometry_patch(
        label=f"Copy/Array {len(added_members)} member(s)",
        added_nodes=added_nodes,
        added_members=added_members,
    )
    return [m.id for m in added_members]


def mirror_members(
    session: ModelEditSession,
    plane: WorkingPlane,
    member_ids: Sequence[str],
    axis_p1_uv: tuple[float, float],
    axis_p2_uv: tuple[float, float],
    *,
    delete_source: bool = False,
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> list[str]:
    """Mirror ``member_ids`` across the 2D line ``axis_p1_uv -> axis_p2_uv``."""
    ax, ay = float(axis_p1_uv[0]), float(axis_p1_uv[1])
    bx, by = float(axis_p2_uv[0]), float(axis_p2_uv[1])
    vx, vy = bx - ax, by - ay
    vlen_sq = vx * vx + vy * vy
    if vlen_sq <= 1e-12:
        raise ValueError("Mirror axis points must be distinct.")

    def _reflect(u: float, v: float) -> tuple[float, float]:
        t = ((u - ax) * vx + (v - ay) * vy) / vlen_sq
        px, py = ax + t * vx, ay + t * vy
        return (2.0 * px - u, 2.0 * py - v)

    model = session.model
    node_map = {n.id: n for n in model.nodes}
    all_nodes = list(model.nodes)
    existing_nids = {n.id for n in all_nodes}
    existing_mids = {m.id for m in model.members}
    added_nodes: list[Node] = []
    added_members: list[Member] = []
    removed_members: list[tuple[int, Member]] = []
    target_set = set(member_ids)

    for idx, orig in enumerate(model.members):
        if orig.id not in target_set:
            continue
        ni = node_map.get(orig.i_node)
        nj = node_map.get(orig.j_node)
        if ni is None or nj is None:
            continue
        u1, v1 = _reflect(*plane.project_point(ni.xyz))
        u2, v2 = _reflect(*plane.project_point(nj.xyz))
        p_i = (
            (ni.xyz[0], u1, v1)
            if plane.kind == "elevation_x"
            else ((u1, ni.xyz[1], v1) if plane.kind == "elevation_y" else (u1, v1, ni.xyz[2]))
        )
        p_j = (
            (nj.xyz[0], u2, v2)
            if plane.kind == "elevation_x"
            else ((u2, nj.xyz[1], v2) if plane.kind == "elevation_y" else (u2, v2, nj.xyz[2]))
        )
        n_i = _find_node_near(all_nodes, p_i, tol_m)
        if n_i is None:
            n_i = Node(id=_unique_id("N", existing_nids), xyz=p_i, restraint=ni.restraint)
            all_nodes.append(n_i)
            added_nodes.append(n_i)
        n_j = _find_node_near(all_nodes, p_j, tol_m)
        if n_j is None:
            n_j = Node(id=_unique_id("N", existing_nids), xyz=p_j, restraint=nj.restraint)
            all_nodes.append(n_j)
            added_nodes.append(n_j)
        mid = _unique_id(f"{orig.id}_M", existing_mids)
        added_members.append(
            Member(
                id=mid,
                i_node=n_i.id,
                j_node=n_j.id,
                section_id=orig.section_id,
                role=orig.role,
                local_axes=_compute_axes_safe(n_i.xyz, n_j.xyz, orig.beta),  # type: ignore[arg-type]
                beta=orig.beta,
                releases_i=orig.releases_i,
                releases_j=orig.releases_j,
                cardinal_point=orig.cardinal_point,
                offset_local=orig.offset_local,
                group=orig.group,
            )
        )
        if delete_source:
            removed_members.append((idx, orig))

    if not added_members:
        return []
    session.commit_geometry_patch(
        label=f"Mirror {len(added_members)} member(s)",
        added_nodes=added_nodes,
        added_members=added_members,
        removed_members=removed_members,
    )
    return [m.id for m in added_members]


def offset_member_2d(
    session: ModelEditSession,
    plane: WorkingPlane,
    member_id: str,
    distance_m: float,
    side_point_uv: tuple[float, float],
) -> list[str]:
    """Create a parallel copy of ``member_id`` offset toward ``side_point_uv``."""
    model = session.model
    node_map = {n.id: n for n in model.nodes}
    mem = next((m for m in model.members if m.id == member_id), None)
    if mem is None:
        raise ValueError(f"Unknown member '{member_id}'.")
    ni, nj = node_map[mem.i_node], node_map[mem.j_node]
    p1 = plane.project_point(ni.xyz)
    p2 = plane.project_point(nj.xyz)
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    length = math.hypot(dx, dy)
    if length <= 1e-6:
        raise ValueError("Cannot offset point member.")
    nx, ny = -dy / length, dx / length
    side = (side_point_uv[0] - p1[0]) * nx + (side_point_uv[1] - p1[1]) * ny
    sign = 1.0 if side >= 0.0 else -1.0
    du = sign * float(distance_m) * nx
    dv = sign * float(distance_m) * ny
    return copy_or_array_members(session, plane, [member_id], du, dv, repeat=1)


def trim_or_extend_member_2d(
    session: ModelEditSession,
    plane: WorkingPlane,
    target_member_id: str,
    boundary_member_id: str,
    click_uv: tuple[float, float],
    *,
    mode: str = "extend",
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> bool:
    """Extend or trim ``target_member_id`` end nearest ``click_uv`` to intersect ``boundary_member_id``."""
    model = session.model
    node_map = {n.id: n for n in model.nodes}
    t_idx = next((i for i, m in enumerate(model.members) if m.id == target_member_id), -1)
    b_mem = next((m for m in model.members if m.id == boundary_member_id), None)
    if t_idx < 0 or b_mem is None:
        return False
    t_mem = model.members[t_idx]
    t1 = plane.project_point(node_map[t_mem.i_node].xyz)
    t2 = plane.project_point(node_map[t_mem.j_node].xyz)
    b1 = plane.project_point(node_map[b_mem.i_node].xyz)
    b2 = plane.project_point(node_map[b_mem.j_node].xyz)

    # Line-line intersection (unbounded on target, bounded on boundary)
    adx, ady = t2[0] - t1[0], t2[1] - t1[1]
    bdx, bdy = b2[0] - b1[0], b2[1] - b1[1]
    denom = adx * bdy - ady * bdx
    if abs(denom) <= 1e-9:
        return False
    cdx, cdy = b1[0] - t1[0], b1[1] - t1[1]
    ta = (cdx * bdy - cdy * bdx) / denom
    tb = (cdx * ady - cdy * adx) / denom
    if not (-1e-5 <= tb <= 1.0 + 1e-5):
        return False

    ix = t1[0] + ta * adx
    iy = t1[1] + ta * ady
    d_i = math.hypot(click_uv[0] - t1[0], click_uv[1] - t1[1])
    d_j = math.hypot(click_uv[0] - t2[0], click_uv[1] - t2[1])
    replace_i = d_i <= d_j

    if mode == "trim" and not (0.0 < ta < 1.0):
        return False
    if mode == "extend" and ((replace_i and ta >= 0.0) or ((not replace_i) and ta <= 1.0)):
        return False

    z_val = node_map[t_mem.i_node].xyz[2] if replace_i else node_map[t_mem.j_node].xyz[2]
    ix_xyz = plane.unproject_point(ix, iy, at_bottom=False)
    ix_xyz = (ix_xyz[0], ix_xyz[1], z_val) if plane.kind in ("story_plan", "z_cut", "top_all") else ix_xyz
    existing_nids = {n.id for n in model.nodes}
    found = _find_node_near(model.nodes, ix_xyz, tol_m)
    added_nodes: list[Node] = []
    if found is None:
        found = Node(id=_unique_id("N", existing_nids), xyz=ix_xyz)
        added_nodes.append(found)

    new_i = found.id if replace_i else t_mem.i_node
    new_j = t_mem.j_node if replace_i else found.id
    if new_i == new_j:
        return False
    p_i = found.xyz if replace_i else node_map[t_mem.i_node].xyz
    p_j = node_map[t_mem.j_node].xyz if replace_i else found.xyz
    updated = t_mem.model_copy(
        update={
            "i_node": new_i,
            "j_node": new_j,
            "local_axes": _compute_axes_safe(p_i, p_j, t_mem.beta),
        }
    )
    session.commit_geometry_patch(
        label=f"{mode.title()} {t_mem.id} to {b_mem.id}",
        added_nodes=added_nodes,
        member_swaps=[(t_idx, t_mem, updated)],
    )
    return True


def match_member_properties(
    session: ModelEditSession,
    source_member_id: str,
    target_member_ids: Sequence[str],
) -> int:
    """Format-painter: copy section, role, beta, releases, cardinal point & offset from source."""
    model = session.model
    src = next((m for m in model.members if m.id == source_member_id), None)
    if src is None:
        raise ValueError(f"Source member '{source_member_id}' not found.")
    node_map = {n.id: n for n in model.nodes}
    targets = set(target_member_ids) - {source_member_id}
    swaps: list[tuple[int, Member, Member]] = []
    for idx, m in enumerate(model.members):
        if m.id in targets:
            pi, pj = node_map[m.i_node].xyz, node_map[m.j_node].xyz
            swaps.append(
                (
                    idx,
                    m,
                    m.model_copy(
                        update={
                            "section_id": src.section_id,
                            "role": src.role,
                            "beta": src.beta,
                            "releases_i": src.releases_i,
                            "releases_j": src.releases_j,
                            "cardinal_point": src.cardinal_point,
                            "offset_local": src.offset_local,
                            "local_axes": _compute_axes_safe(pi, pj, src.beta),
                        }
                    ),
                )
            )
    if not swaps:
        return 0
    session.commit_geometry_patch(
        label=f"Match properties from {src.id} to {len(swaps)} member(s)",
        member_swaps=swaps,
    )
    return len(swaps)


# ----------------------------------------------------------------------
# Custom Sections, Arc Beams/Walls, N-Division Infill & Auto Slabs
# ----------------------------------------------------------------------
_VALID_SECTION_SHAPES = frozenset({"rect", "i_section", "pipe", "box", "slab", "wall", "tapered", "user"})


def _ensure_section_with_material(
    model: UsmModel,
    section_spec: str,
    *,
    role: str = "beam",
    material_id: str = "",
) -> tuple[str, list[Section], list[Material]]:
    spec = (section_spec or "").strip()
    if not spec:
        spec = "COL400x400" if role == "column" else ("H350x175x7x11" if role == "brace" else "BEAM300x600")
    for sec in model.sections:
        if sec.id.lower() == spec.lower():
            return sec.id, [], []

    mat_req = (material_id or "").strip()
    if not mat_req:
        return _ensure_section(model, spec, role=role)

    upper = spec.upper()
    is_steel = upper.startswith(("H", "I", "PIPE", "CHS", "P", "D", "BOX", "RHS", "SHS", "TH")) or (
        mat_req.upper().startswith(("Q", "S"))
    )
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


def add_custom_section(
    session: ModelEditSession,
    *,
    section_id: str,
    shape: str,
    dims_m: dict[str, float],
    material_id: str = "C30",
) -> Section:
    """Validate and register a custom ``Section`` (dims in meters) via an undoable patch."""
    sid = (section_id or "").strip()
    if not sid:
        raise ValueError("Section ID must not be empty.")
    shape_norm = (shape or "").strip().lower()
    if shape_norm not in _VALID_SECTION_SHAPES:
        raise ValueError(
            f"Unsupported section shape '{shape}'. Expected one of: {sorted(_VALID_SECTION_SHAPES)}"
        )
    if not dims_m:
        raise ValueError("Section dimensions (dims_m) must not be empty.")

    clean_dims: dict[str, float] = {}
    for key, raw_val in dims_m.items():
        val = float(raw_val)
        if not math.isfinite(val) or val <= 0.0:
            raise ValueError(f"Section dimension '{key}' must be finite and > 0 (got {raw_val}).")
        clean_dims[str(key)] = val

    model = session.model
    if any(s.id.lower() == sid.lower() for s in model.sections):
        raise ValueError(f"Section '{sid}' already exists in model.")

    mat_req = (material_id or "C30").strip() or "C30"
    is_steel = shape_norm in ("i_section", "pipe", "box") or mat_req.upper().startswith(("Q", "S"))
    mat_id, new_mat = _ensure_material(model, mat_req, is_steel=is_steel)
    sec = Section(
        id=sid,
        shape=shape_norm,  # type: ignore[arg-type]
        dims=clean_dims,
        material_id=mat_id,
    )
    session.commit_geometry_patch(
        label=f"新建截面 {sid}",
        added_sections=[sec],
        added_materials=[new_mat] if new_mat is not None else [],
    )
    return sec


def _commit_beam_segments_atomic(
    session: ModelEditSession,
    plane: WorkingPlane,
    segments_uv: Sequence[tuple[tuple[float, float], tuple[float, float]]],
    *,
    label: str,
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
    # Active working list of co-planar beam/truss members: (orig_idx | None, Member)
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
    z_ref = plane.z_top_m

    pending_new_chains: list[list[Node]] = []

    for seg_u1, seg_u2 in segments_uv:
        if math.hypot(seg_u2[0] - seg_u1[0], seg_u2[1] - seg_u1[1]) <= max(0.02, tol_m):
            continue
        p1_xyz = plane.unproject_point(seg_u1[0], seg_u1[1], at_bottom=False)
        p2_xyz = plane.unproject_point(seg_u2[0], seg_u2[1], at_bottom=False)
        n_start = _get_or_add_node(p1_xyz)
        n_end = _get_or_add_node(p2_xyz)
        if n_start.id == n_end.id:
            continue

        new_splits: list[tuple[float, Node]] = []
        if auto_split and plane.kind in ("story_plan", "z_cut", "top_all"):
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
                    if orig_idx is not None:
                        removed_members.append((orig_idx, existing_m))
                        for l_idx, ll in enumerate(model.loads.line):
                            if ll.member_id == existing_m.id:
                                removed_line_loads.append((l_idx, ll))
                    else:
                        added_members = [am for am in added_members if am.id != existing_m.id]

                    mid_a = _unique_id(f"{existing_m.id}_A", existing_mids)
                    mid_b = _unique_id(f"{existing_m.id}_B", existing_mids)
                    ma = Member(
                        id=mid_a,
                        i_node=existing_m.i_node,
                        j_node=ix_node.id,
                        section_id=existing_m.section_id,
                        role=existing_m.role,
                        local_axes=_compute_axes_safe(ni.xyz, ix_node.xyz, existing_m.beta),  # type: ignore[arg-type]
                        beta=existing_m.beta,
                        releases_i=existing_m.releases_i,
                        releases_j=free_rel,
                        cardinal_point=existing_m.cardinal_point,
                        offset_local=existing_m.offset_local,
                        group=existing_m.group,
                    )
                    mb = Member(
                        id=mid_b,
                        i_node=ix_node.id,
                        j_node=existing_m.j_node,
                        section_id=existing_m.section_id,
                        role=existing_m.role,
                        local_axes=_compute_axes_safe(ix_node.xyz, nj.xyz, existing_m.beta),  # type: ignore[arg-type]
                        beta=existing_m.beta,
                        releases_i=free_rel,
                        releases_j=existing_m.releases_j,
                        cardinal_point=existing_m.cardinal_point,
                        offset_local=existing_m.offset_local,
                        group=existing_m.group,
                    )
                    added_members.extend((ma, mb))
                    next_working.append((None, ma))
                    next_working.append((None, mb))
                else:
                    next_working.append((orig_idx, existing_m))
            working_beams = next_working

        new_splits.sort(key=lambda item: item[0])
        chain: list[Node] = [n_start]
        seen_ids = {n_start.id}
        for _t, nd in new_splits:
            if nd.id not in seen_ids and nd.id != n_end.id:
                chain.append(nd)
                seen_ids.add(nd.id)
        if n_end.id not in seen_ids:
            chain.append(n_end)
        if len(chain) >= 2:
            pending_new_chains.append(chain)

    if not pending_new_chains and not removed_members:
        return []

    total_sub_segs = sum(len(ch) - 1 for ch in pending_new_chains)
    seg_counter = 0
    for chain in pending_new_chains:
        for idx in range(len(chain) - 1):
            ni, nj = chain[idx], chain[idx + 1]
            if pin_ends:
                if pin_outer_chain:
                    rel_i = pin_i_rel if seg_counter == 0 else free_rel
                    rel_j = pin_j_rel if seg_counter == total_sub_segs - 1 else free_rel
                else:
                    rel_i = pin_i_rel if idx == 0 else free_rel
                    rel_j = pin_j_rel if idx == len(chain) - 2 else free_rel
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

    session.commit_geometry_patch(
        label=label,
        added_nodes=added_nodes,
        removed_members=removed_members,
        added_members=added_members,
        removed_line_loads=removed_line_loads,
        added_sections=added_secs,
        added_materials=added_mats,
    )
    return created_ids


def draw_arc_beam_by_center(
    session: ModelEditSession,
    plane: WorkingPlane,
    center_uv: tuple[float, float],
    radius_m: float,
    start_deg: float,
    sweep_deg: float,
    *,
    section_spec: str = "BEAM300x600",
    material_id: str = "",
    role: str = "beam",
    segments: int | None = None,
    pin_ends: bool = False,
    auto_split: bool = True,
    beta: float = 0.0,
    cardinal_point: int = 8,
    offset_local: tuple[float, float, float] = (0.0, 0.0, 0.0),
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> list[str]:
    """Draw a circular arc beam discretized into chord segments in one atomic patch."""
    if float(radius_m) <= 0.05:
        raise ValueError("Arc beam radius_m must be > 0.05 m.")
    if abs(float(sweep_deg)) <= 1e-3:
        raise ValueError("Arc beam sweep_deg must be non-zero.")

    pts_uv = sample_arc_points(center_uv, radius_m, start_deg, sweep_deg, segments=segments)
    chord_segs = [(pts_uv[i], pts_uv[i + 1]) for i in range(len(pts_uv) - 1)]
    existing_groups = {m.group for m in session.model.members if m.group}
    arc_group = _unique_id("ARC_BEAM_", existing_groups)
    is_closed_ring = abs(float(sweep_deg)) >= 359.99

    return _commit_beam_segments_atomic(
        session,
        plane,
        chord_segs,
        label=f"Draw arc beam {arc_group} ({len(chord_segs)} segments)",
        section_spec=section_spec,
        material_id=material_id,
        role=role,
        pin_ends=(pin_ends and not is_closed_ring),
        pin_outer_chain=True,
        auto_split=auto_split,
        beta=beta,
        cardinal_point=cardinal_point,
        offset_local=offset_local,
        group=arc_group,
        tol_m=tol_m,
    )


def draw_arc_beam(
    session: ModelEditSession,
    plane: WorkingPlane,
    p1_uv: tuple[float, float],
    p2_uv: tuple[float, float],
    p3_uv: tuple[float, float],
    *,
    section_spec: str = "BEAM300x600",
    material_id: str = "",
    role: str = "beam",
    segments: int | None = None,
    pin_ends: bool = False,
    auto_split: bool = True,
    beta: float = 0.0,
    cardinal_point: int = 8,
    offset_local: tuple[float, float, float] = (0.0, 0.0, 0.0),
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> list[str]:
    """Draw a 3-point circular arc beam (start ``p1``, through ``p2``, end ``p3``)."""
    parsed = circumcircle_from_3_points(p1_uv, p2_uv, p3_uv)
    if parsed is None:
        raise ValueError("Three points are collinear or degenerate; cannot construct arc beam.")
    center_uv, radius_m, start_deg, sweep_deg = parsed
    return draw_arc_beam_by_center(
        session,
        plane,
        center_uv,
        radius_m,
        start_deg,
        sweep_deg,
        section_spec=section_spec,
        material_id=material_id,
        role=role,
        segments=segments,
        pin_ends=pin_ends,
        auto_split=auto_split,
        beta=beta,
        cardinal_point=cardinal_point,
        offset_local=offset_local,
        tol_m=tol_m,
    )


def draw_arc_shear_wall(
    session: ModelEditSession,
    plane: WorkingPlane,
    p1_uv: tuple[float, float],
    p2_uv: tuple[float, float],
    p3_uv: tuple[float, float],
    *,
    thickness_m: float = 0.25,
    material_id: str = "C30",
    segments: int | None = None,
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> list[str]:
    """Create faceted circular-arc shear wall panels ``Area(type='wall')`` in one atomic patch."""
    if plane.kind not in ("story_plan", "z_cut", "top_all"):
        raise ValueError("Shear walls can only be drawn on a horizontal plan working plane.")
    if float(thickness_m) <= 0.02:
        raise ValueError("Wall thickness_m must be > 0.02 m.")
    parsed = circumcircle_from_3_points(p1_uv, p2_uv, p3_uv)
    if parsed is None:
        raise ValueError("Three points are collinear or degenerate; cannot construct arc shear wall.")
    center_uv, radius_m, start_deg, sweep_deg = parsed
    pts_uv = sample_arc_points(center_uv, radius_m, start_deg, sweep_deg, segments=segments)

    model = session.model
    existing_nids = {n.id for n in model.nodes}
    existing_aids = {a.id for a in model.areas}
    all_nodes = list(model.nodes)
    added_nodes: list[Node] = []

    def _get_or_add(xyz: tuple[float, float, float]) -> Node:
        found = _find_node_near(all_nodes, xyz, tol_m)
        if found is not None:
            return found
        nid = _unique_id("N", existing_nids)
        nd = Node(id=nid, xyz=xyz)
        all_nodes.append(nd)
        added_nodes.append(nd)
        return nd

    bot_nodes = [_get_or_add(plane.unproject_point(u, v, at_bottom=True)) for u, v in pts_uv]
    top_nodes = [_get_or_add(plane.unproject_point(u, v, at_bottom=False)) for u, v in pts_uv]

    mat_id, new_mat = _ensure_material(model, material_id, is_steel=False)
    sec_spec = f"WALL{int(round(thickness_m * 1000))}"
    sec_id, added_secs, _ = _ensure_section(model, sec_spec, role="other")

    added_areas: list[Area] = []
    for k in range(len(pts_uv) - 1):
        b1, b2 = bot_nodes[k], bot_nodes[k + 1]
        t2, t1 = top_nodes[k + 1], top_nodes[k]
        if b1.id == b2.id or t1.id == t2.id:
            continue
        aid = _unique_id("W", existing_aids)
        added_areas.append(
            Area(
                id=aid,
                node_ids=[b1.id, b2.id, t2.id, t1.id],
                type="wall",
                thickness=float(thickness_m),
                material_id=mat_id,
                section_id=sec_id,
            )
        )

    if not added_areas:
        raise ValueError("Arc shear wall produced no valid panels.")

    session.commit_geometry_patch(
        label=f"Draw arc shear wall ({len(added_areas)} panel(s))",
        added_nodes=added_nodes,
        added_areas=added_areas,
        added_sections=added_secs,
        added_materials=[new_mat] if new_mat is not None else [],
    )
    return [a.id for a in added_areas]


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


def find_closed_bays_on_plane(
    model: UsmModel,
    plane: WorkingPlane,
    *,
    min_area_m2: float = 0.25,
    tol_m: float = DEFAULT_NODE_TOL_M,
    member_id_filter: set[str] | None = None,
) -> list[list[tuple[float, float]]]:
    """Extract minimal closed planar CCW bay polygons from active beams and walls on ``plane``."""
    if plane.kind not in ("story_plan", "z_cut", "top_all"):
        return []

    node_map = {n.id: n for n in model.nodes}
    z_ref = plane.z_top_m
    slice_tol = plane.slice_tol_m

    raw_segments: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for m in model.members:
        if member_id_filter is not None and m.id not in member_id_filter:
            continue
        if (m.role or "").lower() not in ("beam", "truss"):
            continue
        ni = node_map.get(m.i_node)
        nj = node_map.get(m.j_node)
        if ni is None or nj is None:
            continue
        if plane.kind == "top_all":
            if abs(ni.xyz[2] - nj.xyz[2]) > slice_tol:
                continue
        elif abs(ni.xyz[2] - z_ref) > slice_tol or abs(nj.xyz[2] - z_ref) > slice_tol:
            continue
        p1 = plane.project_point(ni.xyz)
        p2 = plane.project_point(nj.xyz)
        if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) > 0.02:
            raw_segments.append((p1, p2))

    if member_id_filter is None:
        for a in model.areas:
            if (a.type or "").lower() != "wall":
                continue
            pts = [node_map[nid].xyz for nid in a.node_ids if nid in node_map]
            if len(pts) < 3:
                continue
            zs = [float(p[2]) for p in pts]
            z_lo, z_hi = min(zs), max(zs)
            if plane.kind != "top_all" and not (z_lo <= z_ref + slice_tol and z_hi >= z_ref - slice_tol):
                continue
            uniq_xy: list[tuple[float, float]] = []
            for p in pts:
                xy = plane.project_point(p)
                if not any(math.hypot(xy[0] - q[0], xy[1] - q[1]) < 0.02 for q in uniq_xy):
                    uniq_xy.append(xy)
            if (
                len(uniq_xy) >= 2
                and math.hypot(uniq_xy[1][0] - uniq_xy[0][0], uniq_xy[1][1] - uniq_xy[0][1]) > 0.02
            ):
                raw_segments.append((uniq_xy[0], uniq_xy[1]))

    if len(raw_segments) < 3:
        return []

    merge_tol = max(tol_m, 0.005)
    vertices: list[tuple[float, float]] = []

    def _snap_vertex(uv: tuple[float, float]) -> int:
        ux, uy = float(uv[0]), float(uv[1])
        for vid, (vx, vy) in enumerate(vertices):
            if math.hypot(ux - vx, uy - vy) <= merge_tol:
                return vid
        vertices.append((ux, uy))
        return len(vertices) - 1

    snapped_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for p1, p2 in raw_segments:
        v1 = _snap_vertex(p1)
        v2 = _snap_vertex(p2)
        if v1 != v2:
            snapped_segs.append((vertices[v1], vertices[v2]))

    if len(snapped_segs) < 3:
        return []

    # Collect interior split parameters (t in (0, 1)) from crossings & T-junctions
    split_params: list[list[float]] = [[0.0, 1.0] for _ in range(len(snapped_segs))]
    for i in range(len(snapped_segs)):
        ax1, ay1 = snapped_segs[i][0]
        ax2, ay2 = snapped_segs[i][1]
        for j in range(i + 1, len(snapped_segs)):
            bx1, by1 = snapped_segs[j][0]
            bx2, by2 = snapped_segs[j][1]
            hit = _segment_intersect_2d(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2)
            if hit is not None:
                _ix, _iy, ta, tb = hit
                if 1e-4 < ta < 1.0 - 1e-4:
                    split_params[i].append(ta)
                if 1e-4 < tb < 1.0 - 1e-4:
                    split_params[j].append(tb)
            else:
                for px, py in ((bx1, by1), (bx2, by2)):
                    tp, dist = _point_to_segment_param_2d(px, py, ax1, ay1, ax2, ay2)
                    if 1e-4 < tp < 1.0 - 1e-4 and dist <= merge_tol:
                        split_params[i].append(tp)
                for px, py in ((ax1, ay1), (ax2, ay2)):
                    tp, dist = _point_to_segment_param_2d(px, py, bx1, by1, bx2, by2)
                    if 1e-4 < tp < 1.0 - 1e-4 and dist <= merge_tol:
                        split_params[j].append(tp)

    edges: set[tuple[int, int]] = set()
    for i, ((x1, y1), (x2, y2)) in enumerate(snapped_segs):
        ts = sorted(split_params[i])
        dedup_ts: list[float] = [ts[0]]
        for t in ts[1:]:
            if t - dedup_ts[-1] > 1e-5:
                dedup_ts.append(t)
        if 1.0 - dedup_ts[-1] <= 1e-5:
            dedup_ts[-1] = 1.0
        for k in range(len(dedup_ts) - 1):
            ta, tb = dedup_ts[k], dedup_ts[k + 1]
            va = _snap_vertex((x1 + ta * (x2 - x1), y1 + ta * (y2 - y1)))
            vb = _snap_vertex((x1 + tb * (x2 - x1), y1 + tb * (y2 - y1)))
            if va != vb:
                edges.add((min(va, vb), max(va, vb)))

    adj_set: dict[int, set[int]] = {}
    for u, v in edges:
        adj_set.setdefault(u, set()).add(v)
        adj_set.setdefault(v, set()).add(u)

    queue = [vid for vid, nbrs in adj_set.items() if len(nbrs) < 2]
    while queue:
        cur = queue.pop()
        nbrs = list(adj_set.get(cur, ()))
        if len(nbrs) >= 2:
            continue
        adj_set.pop(cur, None)
        for nb in nbrs:
            nb_set = adj_set.get(nb)
            if nb_set is not None:
                nb_set.discard(cur)
                if len(nb_set) < 2:
                    queue.append(nb)

    if len(adj_set) < 3:
        return []

    adj_sorted: dict[int, list[int]] = {}
    twin_idx: dict[tuple[int, int], int] = {}
    for vid, nbrs in adj_set.items():
        vx, vy = vertices[vid]
        ordered = sorted(nbrs, key=lambda w: math.atan2(vertices[w][1] - vy, vertices[w][0] - vx))
        adj_sorted[vid] = ordered
        for pos, w in enumerate(ordered):
            twin_idx[(vid, w)] = pos

    visited_he: set[tuple[int, int]] = set()
    candidate_polys: list[list[tuple[float, float]]] = []
    max_steps = 2 * sum(len(v) for v in adj_sorted.values()) + 4

    for u_start, nbrs in adj_sorted.items():
        for v_start in nbrs:
            if (u_start, v_start) in visited_he:
                continue
            cycle_vids: list[int] = []
            u, v = u_start, v_start
            closed = False
            for _ in range(max_steps):
                if (u, v) in visited_he:
                    break
                visited_he.add((u, v))
                cycle_vids.append(u)
                pos = twin_idx[(v, u)]
                nbr_list = adj_sorted[v]
                w = nbr_list[(pos - 1) % len(nbr_list)]
                u, v = v, w
                if (u, v) == (u_start, v_start):
                    closed = True
                    break
            if not closed or len(cycle_vids) < 3 or len(set(cycle_vids)) != len(cycle_vids):
                continue
            poly = [vertices[vid] for vid in cycle_vids]
            signed_area, _centroid = _polygon_signed_area_and_centroid(poly)
            if signed_area >= float(min_area_m2):
                candidate_polys.append(poly)

    return candidate_polys


def auto_generate_slabs_on_plane(
    session: ModelEditSession,
    plane: WorkingPlane,
    *,
    thickness_m: float = 0.12,
    material_id: str = "C30",
    min_area_m2: float = 0.25,
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> list[str]:
    """Extract all minimal closed planar bays on ``plane`` and generate slabs atomically."""
    if plane.kind not in ("story_plan", "z_cut", "top_all"):
        raise ValueError("Slabs can only be auto-generated on a horizontal plan working plane.")
    if float(thickness_m) <= 0.01:
        raise ValueError("Slab thickness_m must be > 0.01 m.")

    model = session.model
    candidate_polys = find_closed_bays_on_plane(
        model,
        plane,
        min_area_m2=min_area_m2,
        tol_m=tol_m,
    )
    if not candidate_polys:
        return []

    node_map = {n.id: n for n in model.nodes}
    z_ref = plane.z_top_m
    slice_tol = plane.slice_tol_m

    # Collect existing slabs on this plane to avoid creating duplicate slabs
    existing_slabs: list[tuple[list[tuple[float, float]], float, tuple[float, float]]] = []
    for a in model.areas:
        if (a.type or "").lower() != "slab":
            continue
        pts = [node_map[nid].xyz for nid in a.node_ids if nid in node_map]
        if len(pts) < 3:
            continue
        z_avg = sum(float(p[2]) for p in pts) / len(pts)
        if plane.kind != "top_all" and abs(z_avg - z_ref) > slice_tol:
            continue
        poly_ex = [plane.project_point(p) for p in pts]
        area_ex, cent_ex = _polygon_signed_area_and_centroid(poly_ex)
        existing_slabs.append((poly_ex, abs(area_ex), cent_ex))

    all_nodes = list(model.nodes)
    existing_nids = {n.id for n in all_nodes}
    existing_aids = {a.id for a in model.areas}
    added_nodes: list[Node] = []
    added_areas: list[Area] = []

    mat_id, new_mat = _ensure_material(model, material_id, is_steel=False)
    sec_spec = f"SLAB{int(round(thickness_m * 1000))}"
    sec_id, added_secs, _ = _ensure_section(model, sec_spec, role="other")

    for poly in candidate_polys:
        area_c, cent_c = _polygon_signed_area_and_centroid(poly)
        is_dup = False
        for poly_ex, area_ex, cent_ex in existing_slabs:
            if abs(area_c - area_ex) <= 0.08 * max(area_c, area_ex, 1.0) and (
                math.hypot(cent_c[0] - cent_ex[0], cent_c[1] - cent_ex[1]) <= 0.10
                or _point_in_polygon(cent_c, poly_ex)
                or _point_in_polygon(cent_ex, poly)
            ):
                is_dup = True
                break
        if is_dup:
            continue

        node_ids: list[str] = []
        for u, v in poly:
            xyz = plane.unproject_point(u, v, at_bottom=False)
            found = _find_node_near(all_nodes, xyz, tol_m)
            if found is None:
                nid = _unique_id("N", existing_nids)
                found = Node(id=nid, xyz=xyz)
                all_nodes.append(found)
                added_nodes.append(found)
            if not node_ids or node_ids[-1] != found.id:
                node_ids.append(found.id)
        if len(node_ids) >= 2 and node_ids[0] == node_ids[-1]:
            node_ids.pop()
        if len(node_ids) < 3:
            continue

        aid = _unique_id("S", existing_aids)
        added_areas.append(
            Area(
                id=aid,
                node_ids=node_ids,
                type="slab",
                thickness=float(thickness_m),
                material_id=mat_id,
                section_id=sec_id,
            )
        )

    if not added_areas:
        return []

    session.commit_geometry_patch(
        label=f"Auto-generate {len(added_areas)} slab(s) on {plane.name}",
        added_nodes=added_nodes,
        added_areas=added_areas,
        added_sections=added_secs,
        added_materials=[new_mat] if new_mat is not None else [],
    )
    return [a.id for a in added_areas]


def infill_secondary_beams_between_members(
    session: ModelEditSession,
    plane: WorkingPlane,
    member_a_id: str,
    member_b_id: str,
    *,
    n_divisions: int = 3,
    section_spec: str = "H350x175x7x11",
    pin_ends: bool = True,
    auto_split: bool = True,
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> list[str]:
    """Divide two opposite/parallel boundary members into ``n_divisions`` and add interior beams."""
    n_div = int(n_divisions)
    if n_div < 2:
        raise ValueError("n_divisions must be >= 2.")
    if member_a_id == member_b_id:
        raise ValueError("Select two distinct boundary members.")

    model = session.model
    node_map = {n.id: n for n in model.nodes}
    idx_a = next((i for i, m in enumerate(model.members) if m.id == member_a_id), -1)
    idx_b = next((i for i, m in enumerate(model.members) if m.id == member_b_id), -1)
    if idx_a < 0:
        raise ValueError(f"Unknown member '{member_a_id}'.")
    if idx_b < 0:
        raise ValueError(f"Unknown member '{member_b_id}'.")

    mem_a = model.members[idx_a]
    mem_b = model.members[idx_b]
    nia, nja = node_map[mem_a.i_node], node_map[mem_a.j_node]
    nib, njb = node_map[mem_b.i_node], node_map[mem_b.j_node]

    a1, a2 = plane.project_point(nia.xyz), plane.project_point(nja.xyz)
    b1, b2 = plane.project_point(nib.xyz), plane.project_point(njb.xyz)
    if math.hypot(a2[0] - a1[0], a2[1] - a1[1]) <= 0.05 or math.hypot(b2[0] - b1[0], b2[1] - b1[1]) <= 0.05:
        raise ValueError("Boundary members must be non-degenerate beams on the working plane.")

    # Align orientation of member B with member A so secondary beams never cross in an X
    va_x, va_y = a2[0] - a1[0], a2[1] - a1[1]
    vb_x, vb_y = b2[0] - b1[0], b2[1] - b1[1]
    reverse_b = (va_x * vb_x + va_y * vb_y) < 0.0
    if (
        not reverse_b
        and _segment_intersect_2d(a1[0], a1[1], b1[0], b1[1], a2[0], a2[1], b2[0], b2[1]) is not None
    ):
        reverse_b = True

    all_nodes = list(model.nodes)
    existing_nids = {n.id for n in all_nodes}
    existing_mids = {m.id for m in model.members}
    added_nodes: list[Node] = []
    added_members: list[Member] = []
    removed_members: list[tuple[int, Member]] = [(idx_a, mem_a), (idx_b, mem_b)]
    removed_line_loads: list[tuple[int, object]] = [
        (i, ll) for i, ll in enumerate(model.loads.line) if ll.member_id in (mem_a.id, mem_b.id)
    ]

    def _split_boundary(mem: Member, n_i: Node, n_j: Node) -> list[Node]:
        chain: list[Node] = [n_i]
        for k in range(1, n_div):
            t = k / n_div
            xyz = (
                n_i.xyz[0] + t * (n_j.xyz[0] - n_i.xyz[0]),
                n_i.xyz[1] + t * (n_j.xyz[1] - n_i.xyz[1]),
                n_i.xyz[2] + t * (n_j.xyz[2] - n_i.xyz[2]),
            )
            found = _find_node_near(all_nodes, xyz, tol_m)
            if found is None:
                found = Node(id=_unique_id("N", existing_nids), xyz=xyz)
                all_nodes.append(found)
                added_nodes.append(found)
            chain.append(found)
        chain.append(n_j)

        free_rel = RELEASE_PRESETS["FIXED_FIXED"][0]
        for s_idx in range(n_div):
            si, sj = chain[s_idx], chain[s_idx + 1]
            mid = _unique_id(f"{mem.id}_S", existing_mids)
            added_members.append(
                Member(
                    id=mid,
                    i_node=si.id,
                    j_node=sj.id,
                    section_id=mem.section_id,
                    role=mem.role,
                    local_axes=_compute_axes_safe(si.xyz, sj.xyz, mem.beta),  # type: ignore[arg-type]
                    beta=mem.beta,
                    releases_i=mem.releases_i if s_idx == 0 else free_rel,
                    releases_j=mem.releases_j if s_idx == n_div - 1 else free_rel,
                    cardinal_point=mem.cardinal_point,
                    offset_local=mem.offset_local,
                    group=mem.group,
                )
            )
        return chain

    chain_a = _split_boundary(mem_a, nia, nja)
    chain_b = _split_boundary(mem_b, nib, njb)
    b_interior = list(reversed(chain_b[1:-1])) if reverse_b else chain_b[1:-1]
    a_interior = chain_a[1:-1]

    infill_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for na, nb in zip(a_interior, b_interior):
        infill_segs.append((plane.project_point(na.xyz), plane.project_point(nb.xyz)))

    return _commit_beam_segments_atomic(
        session,
        plane,
        infill_segs,
        label=f"Infill {n_div - 1} secondary beam(s) ({n_div} divisions)",
        section_spec=section_spec,
        material_id="",
        role="beam",
        pin_ends=pin_ends,
        pin_outer_chain=False,
        auto_split=auto_split,
        beta=0.0,
        cardinal_point=8,
        offset_local=(0.0, 0.0, 0.0),
        group=None,
        tol_m=tol_m,
        pre_all_nodes=all_nodes,
        pre_existing_nids=existing_nids,
        pre_existing_mids=existing_mids,
        pre_added_nodes=added_nodes,
        pre_removed_members=removed_members,
        pre_added_members=added_members,
        pre_removed_line_loads=removed_line_loads,
    )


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


def batch_infill_secondary_beams(
    session: ModelEditSession,
    plane: WorkingPlane,
    *,
    bay_polygons_uv: Sequence[Sequence[tuple[float, float]]] | None = None,
    area_ids: Sequence[str] | None = None,
    member_ids: Sequence[str] | None = None,
    x_beam_count: int = 2,
    y_beam_count: int = 2,
    section_spec: str = "H350x175x7x11",
    material_id: str = "",
    pin_ends: bool = True,
    auto_split: bool = True,
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> dict[str, object]:
    """Batch-generate ``x_beam_count`` X-parallel and ``y_beam_count`` Y-parallel secondary beams.

    Applies to explicitly specified/selected bays or slabs; when nothing is selected,
    automatically targets all closed bays detected on ``plane``. Internal X-Y crossing
    nodes remain moment-continuous while boundary girder ends receive pin releases when
    ``pin_ends=True``. Committed as one atomic Undo/Redo transaction.
    """
    nx = max(0, int(x_beam_count))
    ny = max(0, int(y_beam_count))
    if nx == 0 and ny == 0:
        raise ValueError("x_beam_count and y_beam_count cannot both be 0.")

    model = session.model
    node_map = {n.id: n for n in model.nodes}
    target_polys: list[list[tuple[float, float]]] = []

    if bay_polygons_uv:
        target_polys = [[(float(u), float(v)) for u, v in poly] for poly in bay_polygons_uv if len(poly) >= 3]
    else:
        if area_ids:
            wanted_aids = {str(aid) for aid in area_ids}
            for a in model.areas:
                if a.id in wanted_aids:
                    pts = [plane.project_point(node_map[nid].xyz) for nid in a.node_ids if nid in node_map]
                    if len(pts) >= 3:
                        target_polys.append(pts)

        if not target_polys and member_ids:
            wanted_mids = {str(mid) for mid in member_ids}
            sub_bays = find_closed_bays_on_plane(
                model, plane, min_area_m2=0.25, tol_m=tol_m, member_id_filter=wanted_mids
            )
            if sub_bays:
                target_polys = sub_bays
            else:
                all_bays = find_closed_bays_on_plane(model, plane, min_area_m2=0.25, tol_m=tol_m)
                sel_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
                for m in model.members:
                    if m.id in wanted_mids and m.i_node in node_map and m.j_node in node_map:
                        sel_segs.append(
                            (
                                plane.project_point(node_map[m.i_node].xyz),
                                plane.project_point(node_map[m.j_node].xyz),
                            )
                        )
                for bay in all_bays:
                    matched_edges = 0
                    for k in range(len(bay)):
                        e1, e2 = bay[k], bay[(k + 1) % len(bay)]
                        em = (0.5 * (e1[0] + e2[0]), 0.5 * (e1[1] + e2[1]))
                        for s1, s2 in sel_segs:
                            tp, d = _point_to_segment_param_2d(em[0], em[1], s1[0], s1[1], s2[0], s2[1])
                            if -0.02 <= tp <= 1.02 and d <= 0.15:
                                matched_edges += 1
                                break
                    if matched_edges >= 1:
                        target_polys.append(bay)

        if not target_polys:
            target_polys = find_closed_bays_on_plane(model, plane, min_area_m2=0.25, tol_m=tol_m)

    if not target_polys:
        return {"bay_count": 0, "created_members": []}

    raw_x_lines: list[tuple[tuple[float, float], tuple[float, float]]] = []
    raw_y_lines: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for poly in target_polys:
        us = [p[0] for p in poly]
        vs = [p[1] for p in poly]
        u0, u1 = min(us), max(us)
        v0, v1 = min(vs), max(vs)
        if u1 - u0 <= 0.2 or v1 - v0 <= 0.2:
            continue
        for k in range(1, nx + 1):
            v_pos = v0 + (k / (nx + 1)) * (v1 - v0)
            raw_x_lines.extend(_clip_scanline_to_polygon(poly, v_pos, horizontal=True))
        for k in range(1, ny + 1):
            u_pos = u0 + (k / (ny + 1)) * (u1 - u0)
            raw_y_lines.extend(_clip_scanline_to_polygon(poly, u_pos, horizontal=False))

    # Split intersecting X and Y interior secondary beams against each other so crossing
    # joints share nodes while outer bay landings retain pin releases (if pin_ends=True).
    seg_records: list[tuple[tuple[float, float], tuple[float, float], bool, bool]] = []

    def _collect_split_subsegs(
        lines: Sequence[tuple[tuple[float, float], tuple[float, float]]],
        crossers: Sequence[tuple[tuple[float, float], tuple[float, float]]],
    ) -> None:
        for (ax1, ay1), (ax2, ay2) in lines:
            ts: list[float] = [0.0, 1.0]
            for (bx1, by1), (bx2, by2) in crossers:
                hit = _segment_intersect_2d(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2)
                if hit is not None:
                    _ix, _iy, ta, _tb = hit
                    if 1e-4 < ta < 1.0 - 1e-4:
                        ts.append(ta)
            ts.sort()
            dedup: list[float] = [ts[0]]
            for t in ts[1:]:
                if t - dedup[-1] > 1e-5:
                    dedup.append(t)
            if 1.0 - dedup[-1] <= 1e-5:
                dedup[-1] = 1.0
            for idx in range(len(dedup) - 1):
                ta, tb = dedup[idx], dedup[idx + 1]
                p_a = (ax1 + ta * (ax2 - ax1), ay1 + ta * (ay2 - ay1))
                p_b = (ax1 + tb * (ax2 - ax1), ay1 + tb * (ay2 - ay1))
                if math.hypot(p_b[0] - p_a[0], p_b[1] - p_a[1]) <= max(0.05, tol_m):
                    continue
                is_outer_start = idx == 0
                is_outer_end = idx == len(dedup) - 2
                seg_records.append((p_a, p_b, is_outer_start, is_outer_end))

    _collect_split_subsegs(raw_x_lines, raw_y_lines)
    _collect_split_subsegs(raw_y_lines, raw_x_lines)

    if not seg_records:
        return {"bay_count": len(target_polys), "created_members": []}

    # Deduplicate overlapping segments
    unique_records: list[tuple[tuple[float, float], tuple[float, float], bool, bool]] = []
    seen_keys: set[tuple[int, int, int, int]] = set()
    for pa, pb, rel_s, rel_e in seg_records:
        ka = (int(round(pa[0] / 0.01)), int(round(pa[1] / 0.01)))
        kb = (int(round(pb[0] / 0.01)), int(round(pb[1] / 0.01)))
        key = (*ka, *kb) if ka <= kb else (*kb, *ka)
        if key not in seen_keys:
            seen_keys.add(key)
            unique_records.append((pa, pb, rel_s, rel_e))

    # Build atomic geometry patch (splits existing perimeter girders and keeps internal crossings rigid)
    sec_id, added_secs, added_mats = _ensure_section(model, section_spec, role="beam")
    all_nodes = list(model.nodes)
    existing_nids = {n.id for n in all_nodes}
    existing_mids = {m.id for m in model.members}
    added_nodes: list[Node] = []
    added_members: list[Member] = []
    removed_members: list[tuple[int, Member]] = []
    removed_line_loads: list[tuple[int, object]] = []
    working_beams: list[tuple[int | None, Member]] = [
        (i, m) for i, m in enumerate(model.members) if (m.role or "").lower() in ("beam", "truss")
    ]

    def _get_node(xyz: tuple[float, float, float]) -> Node:
        found = _find_node_near(all_nodes, xyz, tol_m)
        if found is not None:
            return found
        nd = Node(id=_unique_id("N", existing_nids), xyz=xyz)
        all_nodes.append(nd)
        added_nodes.append(nd)
        node_map[nd.id] = nd
        return nd

    pin_i_rel, pin_j_rel = RELEASE_PRESETS["PIN_PIN"]
    free_rel = RELEASE_PRESETS["FIXED_FIXED"][0]
    created_ids: list[str] = []
    z_ref = plane.z_top_m

    # Pre-seed seen_keys with existing beams on the active plane so re-running never duplicates
    for _idx, em in working_beams:
        ni, nj = node_map.get(em.i_node), node_map.get(em.j_node)
        if ni is None or nj is None:
            continue
        if plane.kind != "top_all" and (
            abs(ni.xyz[2] - z_ref) > plane.slice_tol_m or abs(nj.xyz[2] - z_ref) > plane.slice_tol_m
        ):
            continue
        ea = plane.project_point(ni.xyz)
        eb = plane.project_point(nj.xyz)
        ka = (int(round(ea[0] / 0.01)), int(round(ea[1] / 0.01)))
        kb = (int(round(eb[0] / 0.01)), int(round(eb[1] / 0.01)))
        seen_keys.add((*ka, *kb) if ka <= kb else (*kb, *ka))

    for pa, pb, outer_i, outer_j in unique_records:
        p1_xyz = plane.unproject_point(pa[0], pa[1], at_bottom=False)
        p2_xyz = plane.unproject_point(pb[0], pb[1], at_bottom=False)
        n_start = _get_node(p1_xyz)
        n_end = _get_node(p2_xyz)
        if n_start.id == n_end.id:
            continue
        if any(
            (em.i_node == n_start.id and em.j_node == n_end.id)
            or (em.i_node == n_end.id and em.j_node == n_start.id)
            for _idx, em in working_beams
        ):
            continue

        chain: list[Node] = [n_start, n_end]
        if auto_split:
            mid_splits: list[tuple[float, Node]] = []
            next_working: list[tuple[int | None, Member]] = []
            for orig_idx, existing_m in working_beams:
                ni = node_map.get(existing_m.i_node)
                nj = node_map.get(existing_m.j_node)
                if (
                    ni is None
                    or nj is None
                    or (
                        plane.kind != "top_all"
                        and (
                            abs(ni.xyz[2] - z_ref) > plane.slice_tol_m
                            or abs(nj.xyz[2] - z_ref) > plane.slice_tol_m
                        )
                    )
                ):
                    next_working.append((orig_idx, existing_m))
                    continue
                # Check if start or end node lands on existing boundary girder (T-junction split!)
                for pt_xyz, nd_ref, is_start_end in ((p1_xyz, n_start, 0.0), (p2_xyz, n_end, 1.0)):
                    t_old, dist = _point_to_segment_param_2d(
                        pt_xyz[0], pt_xyz[1], ni.xyz[0], ni.xyz[1], nj.xyz[0], nj.xyz[1]
                    )
                    if 0.002 < t_old < 0.998 and dist <= max(tol_m, 0.02) and nd_ref.id not in (ni.id, nj.id):
                        if orig_idx is not None:
                            removed_members.append((orig_idx, existing_m))
                            for l_idx, ll in enumerate(model.loads.line):
                                if ll.member_id == existing_m.id:
                                    removed_line_loads.append((l_idx, ll))
                        else:
                            added_members = [am for am in added_members if am.id != existing_m.id]
                        ma = Member(
                            id=_unique_id(f"{existing_m.id}_A", existing_mids),
                            i_node=existing_m.i_node,
                            j_node=nd_ref.id,
                            section_id=existing_m.section_id,
                            role=existing_m.role,
                            local_axes=_compute_axes_safe(ni.xyz, nd_ref.xyz, existing_m.beta),  # type: ignore[arg-type]
                            beta=existing_m.beta,
                            releases_i=existing_m.releases_i,
                            releases_j=free_rel,
                            cardinal_point=existing_m.cardinal_point,
                            offset_local=existing_m.offset_local,
                            group=existing_m.group,
                        )
                        mb = Member(
                            id=_unique_id(f"{existing_m.id}_B", existing_mids),
                            i_node=nd_ref.id,
                            j_node=existing_m.j_node,
                            section_id=existing_m.section_id,
                            role=existing_m.role,
                            local_axes=_compute_axes_safe(nd_ref.xyz, nj.xyz, existing_m.beta),  # type: ignore[arg-type]
                            beta=existing_m.beta,
                            releases_i=free_rel,
                            releases_j=existing_m.releases_j,
                            cardinal_point=existing_m.cardinal_point,
                            offset_local=existing_m.offset_local,
                            group=existing_m.group,
                        )
                        added_members.extend((ma, mb))
                        next_working.extend(((None, ma), (None, mb)))
                        break
                else:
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
                    if hit is not None and 0.002 < hit[2] < 0.998:
                        ix_node = _get_node((hit[0], hit[1], 0.5 * (p1_xyz[2] + p2_xyz[2])))
                        mid_splits.append((hit[2], ix_node))
                    next_working.append((orig_idx, existing_m))
            working_beams = next_working
            if mid_splits:
                mid_splits.sort(key=lambda it: it[0])
                chain = [n_start, *[nd for _t, nd in mid_splits], n_end]

        for idx in range(len(chain) - 1):
            ni, nj = chain[idx], chain[idx + 1]
            if ni.id == nj.id:
                continue
            mid = _unique_id("B", existing_mids)
            created_ids.append(mid)
            rel_i = pin_i_rel if (pin_ends and outer_i and idx == 0) else free_rel
            rel_j = pin_j_rel if (pin_ends and outer_j and idx == len(chain) - 2) else free_rel
            added_members.append(
                Member(
                    id=mid,
                    i_node=ni.id,
                    j_node=nj.id,
                    section_id=sec_id,
                    role="beam",
                    local_axes=_compute_axes_safe(ni.xyz, nj.xyz, 0.0),  # type: ignore[arg-type]
                    releases_i=rel_i,
                    releases_j=rel_j,
                    cardinal_point=8,
                )
            )

    if not created_ids:
        return {"bay_count": len(target_polys), "created_members": []}

    session.commit_geometry_patch(
        label=(
            f"Batch infill {len(created_ids)} secondary beam(s) (X={nx}, Y={ny}) "
            f"in {len(target_polys)} bay(s)"
        ),
        added_nodes=added_nodes,
        removed_members=removed_members,
        added_members=added_members,
        removed_line_loads=removed_line_loads,
        added_sections=added_secs,
        added_materials=added_mats,
    )
    return {"bay_count": len(target_polys), "created_members": created_ids}


def align_beams_cardinal_point(
    session: ModelEditSession,
    target_member_ids: Sequence[str] | None = None,
    *,
    cardinal_point: int = 8,
) -> int:
    """Align selected beams (or all beams when empty/None) to ``cardinal_point`` (8 = top center)."""
    cp = max(1, min(11, int(cardinal_point)))
    model = session.model
    explicit = set(target_member_ids or ())
    swaps: list[tuple[int, Member, Member]] = []
    for idx, mem in enumerate(model.members):
        if explicit:
            if mem.id not in explicit:
                continue
        elif (mem.role or "").lower() != "beam":
            continue
        if int(getattr(mem, "cardinal_point", 10)) == cp:
            continue
        swaps.append((idx, mem, mem.model_copy(update={"cardinal_point": cp})))

    if not swaps:
        return 0
    session.commit_geometry_patch(
        label=f"Align {len(swaps)} beam(s) to cardinal point {cp}",
        member_swaps=swaps,
    )
    return len(swaps)


__all__ = [
    "DEFAULT_NODE_TOL_M",
    "add_custom_section",
    "align_beams_cardinal_point",
    "auto_generate_slabs_on_plane",
    "batch_infill_secondary_beams",
    "copy_or_array_members",
    "cut_rectangular_slab_opening",
    "draw_arc_beam",
    "draw_arc_beam_by_center",
    "draw_arc_shear_wall",
    "draw_beam",
    "draw_brace",
    "draw_column",
    "draw_shear_wall",
    "draw_slab",
    "find_closed_bays_on_plane",
    "generate_orthogonal_frame_grid",
    "infill_secondary_beams_between_members",
    "match_member_properties",
    "mirror_members",
    "move_2d_selection",
    "offset_member_2d",
    "trim_or_extend_member_2d",
]
