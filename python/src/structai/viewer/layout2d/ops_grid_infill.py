"""Orthogonal grid generation, closed-bay slab extraction, and secondary beam infill."""

from __future__ import annotations

import math
from typing import Sequence

from structai.usm import Area, Member, Node, UsmModel
from structai.viewer.editor import RELEASE_PRESETS, RESTRAINT_PRESETS, ModelEditSession
from structai.viewer.layout2d.ops_common import (
    DEFAULT_NODE_TOL_M,
    _clip_scanline_to_polygon,
    _commit_beam_segments_atomic,
    _compute_axes_safe,
    _ensure_material,
    _ensure_section,
    _find_node_near,
    _point_in_polygon,
    _point_to_segment_param_2d,
    _polygon_signed_area_and_centroid,
    _segment_intersect_2d,
    _unique_id,
)
from structai.viewer.layout2d.working_plane import WorkingPlane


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
    all_existing_secs = list(model.sections) + col_secs
    all_existing_mats = list(model.materials) + col_mats
    temp_model = model.model_copy(
        update={"sections": all_existing_secs, "materials": all_existing_mats}
    )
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


def _resolve_target_bay_polygons(
    model: UsmModel,
    plane: WorkingPlane,
    *,
    bay_polygons_uv: Sequence[Sequence[tuple[float, float]]] | None,
    area_ids: Sequence[str] | None,
    member_ids: Sequence[str] | None,
    tol_m: float,
) -> list[list[tuple[float, float]]]:
    """Resolve explicit/selected bay polygons or detect all closed bays on ``plane``."""
    if bay_polygons_uv:
        return [
            [(float(u), float(v)) for u, v in poly] for poly in bay_polygons_uv if len(poly) >= 3
        ]

    node_map = {n.id: n for n in model.nodes}
    target_polys: list[list[tuple[float, float]]] = []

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
    return target_polys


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

    target_polys = _resolve_target_bay_polygons(
        session.model,
        plane,
        bay_polygons_uv=bay_polygons_uv,
        area_ids=area_ids,
        member_ids=member_ids,
        tol_m=tol_m,
    )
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
                seg_records.append((p_a, p_b, idx == 0, idx == len(dedup) - 2))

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

    segments_uv = [(pa, pb) for pa, pb, _oi, _oj in unique_records]
    outer_flags = [(oi, oj) for _pa, _pb, oi, oj in unique_records]
    created_ids = _commit_beam_segments_atomic(
        session,
        plane,
        segments_uv,
        label=lambda ids: (
            f"Batch infill {len(ids)} secondary beam(s) (X={nx}, Y={ny}) "
            f"in {len(target_polys)} bay(s)"
        ),
        section_spec=section_spec,
        material_id=material_id,
        role="beam",
        pin_ends=pin_ends,
        pin_outer_chain=False,
        auto_split=auto_split,
        beta=0.0,
        cardinal_point=8,
        offset_local=(0.0, 0.0, 0.0),
        group=None,
        tol_m=tol_m,
        segment_outer_flags=outer_flags,
        skip_existing_duplicates=True,
    )
    return {"bay_count": len(target_polys), "created_members": created_ids}
