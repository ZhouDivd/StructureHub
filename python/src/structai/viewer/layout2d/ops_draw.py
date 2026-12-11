"""Semantic 2D -> 3D draw operations and custom section registration."""

from __future__ import annotations

import math
from typing import Sequence

from structai.usm import Area, Member, Node, Section
from structai.viewer.editor import RESTRAINT_PRESETS, Dof6, ModelEditSession
from structai.viewer.layout2d.grids import circumcircle_from_3_points, sample_arc_points
from structai.viewer.layout2d.ops_common import (
    _VALID_SECTION_SHAPES,
    DEFAULT_NODE_TOL_M,
    _commit_beam_segments_atomic,
    _compute_axes_safe,
    _ensure_material,
    _ensure_section,
    _find_node_near,
    _unique_id,
)
from structai.viewer.layout2d.working_plane import WorkingPlane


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

    return _commit_beam_segments_atomic(
        session,
        plane,
        [(p1_uv, p2_uv)],
        label=lambda ids: f"Draw {role} ({', '.join(ids)})",
        section_spec=section_spec,
        material_id="",
        role=role,
        pin_ends=pin_ends,
        pin_outer_chain=False,
        auto_split=auto_split,
        beta=beta,
        cardinal_point=cardinal_point,
        offset_local=offset_local,
        group=group,
        tol_m=tol_m,
    )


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
