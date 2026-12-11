"""High-frequency 2D CAD modify commands over ``ModelEditSession``."""

from __future__ import annotations

import math
from typing import Sequence

from structai.usm import Area, Member, Node
from structai.viewer.editor import ModelEditSession
from structai.viewer.layout2d.ops_common import (
    DEFAULT_NODE_TOL_M,
    _compute_axes_safe,
    _find_node_near,
    _unique_id,
)
from structai.viewer.layout2d.working_plane import WorkingPlane


def move_2d_selection(
    session: ModelEditSession,
    plane: WorkingPlane,
    node_ids: Sequence[str],
    member_ids: Sequence[str],
    du: float,
    dv: float,
    *,
    area_ids: Sequence[str] = (),
    sync_vertical_columns: bool = True,
) -> int:
    """Move selected nodes/members/areas by ``(du, dv)`` on ``plane`` with optional column sync."""
    model = session.model
    node_index = {n.id: i for i, n in enumerate(model.nodes)}
    target_nids: set[str] = set(nid for nid in node_ids if nid in node_index)
    target_mids = set(member_ids)
    for m in model.members:
        if m.id in target_mids:
            if m.i_node in node_index:
                target_nids.add(m.i_node)
            if m.j_node in node_index:
                target_nids.add(m.j_node)
    target_aids = set(area_ids)
    if target_aids:
        for area in model.areas:
            if area.id in target_aids:
                for nid in area.node_ids:
                    if nid in node_index:
                        target_nids.add(nid)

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
    area_ids: Sequence[str] = (),
    repeat: int = 1,
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> list[str]:
    """Copy or linearly array ``member_ids`` / ``area_ids`` by ``(du, dv)`` for ``repeat`` steps."""
    count = max(1, int(repeat))
    model = session.model
    node_map = {n.id: n for n in model.nodes}
    targets = [m for m in model.members if m.id in set(member_ids)]
    target_areas = [a for a in model.areas if a.id in set(area_ids)]
    if not targets and not target_areas:
        return []

    dx, dy, dz = (
        (0.0, du, dv)
        if plane.kind == "elevation_x"
        else ((du, 0.0, dv) if plane.kind == "elevation_y" else (du, dv, 0.0))
    )
    all_nodes = list(model.nodes)
    existing_nids = {n.id for n in all_nodes}
    existing_mids = {m.id for m in model.members}
    existing_aids = {a.id for a in model.areas}
    added_nodes: list[Node] = []
    added_members: list[Member] = []
    added_areas: list[Area] = []

    def _copy_node(orig_n: Node, step_i: int) -> Node:
        pt = (orig_n.xyz[0] + dx * step_i, orig_n.xyz[1] + dy * step_i, orig_n.xyz[2] + dz * step_i)
        found = _find_node_near(all_nodes, pt, tol_m)
        if found is None:
            found = Node(id=_unique_id("N", existing_nids), xyz=pt, restraint=orig_n.restraint)
            all_nodes.append(found)
            added_nodes.append(found)
        return found

    for step in range(1, count + 1):
        for orig in targets:
            ni = node_map.get(orig.i_node)
            nj = node_map.get(orig.j_node)
            if ni is None or nj is None:
                continue
            n_i = _copy_node(ni, step)
            n_j = _copy_node(nj, step)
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
        for orig_a in target_areas:
            corner_nodes = [node_map.get(nid) for nid in orig_a.node_ids]
            if any(c is None for c in corner_nodes) or len(corner_nodes) < 3:
                continue
            new_nids = [_copy_node(c, step).id for c in corner_nodes if c is not None]
            prefix = "W" if (orig_a.type or "").lower() == "wall" else "S"
            aid = _unique_id(prefix, existing_aids)
            added_areas.append(
                orig_a.model_copy(update={"id": aid, "node_ids": new_nids})
            )

    session.commit_geometry_patch(
        label=f"Copy/Array {len(added_members) + len(added_areas)} object(s)",
        added_nodes=added_nodes,
        added_members=added_members,
        added_areas=added_areas,
    )
    return [m.id for m in added_members] + [a.id for a in added_areas]


def mirror_members(
    session: ModelEditSession,
    plane: WorkingPlane,
    member_ids: Sequence[str],
    axis_p1_uv: tuple[float, float],
    axis_p2_uv: tuple[float, float],
    *,
    area_ids: Sequence[str] = (),
    delete_source: bool = False,
    tol_m: float = DEFAULT_NODE_TOL_M,
) -> list[str]:
    """Mirror ``member_ids`` / ``area_ids`` across the 2D line ``axis_p1_uv -> axis_p2_uv``."""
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
    existing_aids = {a.id for a in model.areas}
    added_nodes: list[Node] = []
    added_members: list[Member] = []
    added_areas: list[Area] = []
    removed_members: list[tuple[int, Member]] = []
    removed_areas: list[tuple[int, Area]] = []
    target_set = set(member_ids)
    target_area_set = set(area_ids)

    def _mirror_node(orig_n: Node) -> Node:
        u_r, v_r = _reflect(*plane.project_point(orig_n.xyz))
        p_new = (
            (orig_n.xyz[0], u_r, v_r)
            if plane.kind == "elevation_x"
            else ((u_r, orig_n.xyz[1], v_r) if plane.kind == "elevation_y" else (u_r, v_r, orig_n.xyz[2]))
        )
        found = _find_node_near(all_nodes, p_new, tol_m)
        if found is None:
            found = Node(id=_unique_id("N", existing_nids), xyz=p_new, restraint=orig_n.restraint)
            all_nodes.append(found)
            added_nodes.append(found)
        return found

    for idx, orig in enumerate(model.members):
        if orig.id not in target_set:
            continue
        ni = node_map.get(orig.i_node)
        nj = node_map.get(orig.j_node)
        if ni is None or nj is None:
            continue
        n_i = _mirror_node(ni)
        n_j = _mirror_node(nj)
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

    for idx, orig_a in enumerate(model.areas):
        if orig_a.id not in target_area_set:
            continue
        corner_nodes = [node_map.get(nid) for nid in orig_a.node_ids]
        if any(c is None for c in corner_nodes) or len(corner_nodes) < 3:
            continue
        new_nids = [_mirror_node(c).id for c in corner_nodes if c is not None]
        prefix = "W" if (orig_a.type or "").lower() == "wall" else "S"
        aid = _unique_id(prefix, existing_aids)
        added_areas.append(orig_a.model_copy(update={"id": aid, "node_ids": new_nids}))
        if delete_source:
            removed_areas.append((idx, orig_a))

    if not added_members and not added_areas:
        return []
    session.commit_geometry_patch(
        label=f"Mirror {len(added_members) + len(added_areas)} object(s)",
        added_nodes=added_nodes,
        added_members=added_members,
        added_areas=added_areas,
        removed_members=removed_members,
        removed_areas=removed_areas,
    )
    return [m.id for m in added_members] + [a.id for a in added_areas]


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


def offset_area_2d(
    session: ModelEditSession,
    plane: WorkingPlane,
    area_id: str,
    distance_m: float,
    side_point_uv: tuple[float, float],
) -> list[str]:
    """Create a parallel copy of a straight shear wall ``area_id`` offset toward ``side_point_uv``."""
    model = session.model
    node_map = {n.id: n for n in model.nodes}
    area = next((a for a in model.areas if a.id == area_id), None)
    if area is None:
        raise ValueError(f"Unknown area '{area_id}'.")
    uniq_uv: list[tuple[float, float]] = []
    for nid in area.node_ids:
        nd = node_map.get(nid)
        if nd is None:
            continue
        pt = plane.project_point(nd.xyz)
        if not any(math.hypot(pt[0] - q[0], pt[1] - q[1]) < 1e-4 for q in uniq_uv):
            uniq_uv.append(pt)
    if len(uniq_uv) < 2:
        raise ValueError(f"Area '{area_id}' has insufficient footprint span to offset.")
    p1, p2 = uniq_uv[0], uniq_uv[1]
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    length = math.hypot(dx, dy)
    if length <= 1e-6:
        raise ValueError(f"Area '{area_id}' footprint edge is too short to offset.")
    nx, ny = -dy / length, dx / length
    side = (side_point_uv[0] - p1[0]) * nx + (side_point_uv[1] - p1[1]) * ny
    sign = 1.0 if side >= 0.0 else -1.0
    du = sign * float(distance_m) * nx
    dv = sign * float(distance_m) * ny
    return copy_or_array_members(session, plane, (), du, dv, area_ids=[area_id], repeat=1)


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
