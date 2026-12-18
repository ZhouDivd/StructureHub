"""Story management, multi-story copy/assembly, and standard-floor linkage operations."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Literal, Sequence

from structai.usm import (
    Area,
    AreaLoad,
    LineLoad,
    Member,
    Node,
    PointLoad,
    SlabLineLoad,
    StoryDef,
    TemperatureLoad,
    UsmModel,
    compute_csi_axes,
)
from structai.viewer.editor import Dof6, ModelEditSession
from structai.viewer.editor.edits import _copy_model_for_undo
from structai.viewer.layout2d.ops_common import (
    DEFAULT_NODE_TOL_M,
    _find_node_near,
    _unique_id,
)
from structai.viewer.state import extract_story_elevations

DEFAULT_STORY_TOL_M = 0.15
_FREE_DOF6: Dof6 = (False, False, False, False, False, False)
_NAME_NUM_RE = re.compile(r"^(?P<prefix>[A-Za-z]*)(?P<num>\d+)(?P<suffix>[A-Za-z]*)$")


@dataclass
class StoryAssemblyRow:
    """One declarative row in a building story-assembly schedule."""

    name: str
    std_floor_no: int
    height: float
    repeat_count: int = 1
    is_basement: bool = False
    source_story_no: int | None = None


@dataclass
class _StoryBlueprint:
    """Self-contained geometric and load snapshot of a single story."""

    src_bot: float
    src_top: float
    nodes: dict[str, Node] = field(default_factory=dict)
    members: list[Member] = field(default_factory=list)
    areas: list[Area] = field(default_factory=list)
    point_loads: list[PointLoad] = field(default_factory=list)
    line_loads: list[LineLoad] = field(default_factory=list)
    area_loads: list[AreaLoad] = field(default_factory=list)
    temp_loads: list[TemperatureLoad] = field(default_factory=list)
    slab_line_loads: list[SlabLineLoad] = field(default_factory=list)
    extra_support_xy: list[tuple[float, float]] = field(default_factory=list)


def _sorted_stories(stories: Sequence[StoryDef]) -> list[StoryDef]:
    return sorted(stories, key=lambda s: (float(s.bottom_z), int(s.no)))


def _renumber_stories(stories: Sequence[StoryDef]) -> list[StoryDef]:
    ordered = _sorted_stories(stories)
    return [s.model_copy(update={"no": idx}) for idx, s in enumerate(ordered, start=1)]


def _cluster_z(values: Sequence[float], tol: float = 0.05) -> list[float]:
    clusters: list[float] = []
    for v in sorted(float(x) for x in values):
        if not clusters or abs(v - clusters[-1]) > tol:
            clusters.append(round(v, 6))
        else:
            clusters[-1] = round(0.5 * (clusters[-1] + v), 6)
    return clusters


def ensure_stories(model: UsmModel, default_height: float = 3.6) -> list[StoryDef]:
    """Return sorted ``model.stories`` or infer discrete stories from model Z-levels."""
    if model.stories:
        return _sorted_stories(model.stories)

    h_def = max(0.5, float(default_height))
    if not model.nodes and not model.members and not model.areas:
        return [
            StoryDef(
                no=1,
                name="1F",
                std_floor_no=1,
                bottom_z=0.0,
                height=h_def,
                is_basement=False,
            )
        ]

    elevs = extract_story_elevations(model)
    z_min = min((float(n.xyz[2]) for n in model.nodes), default=0.0)
    inferred: list[StoryDef] = []

    if elevs:
        if len(elevs) >= 2 and abs(elevs[0][1] - z_min) < 0.1:
            prev_z = float(elevs[0][1])
            pairs = elevs[1:]
        else:
            prev_z = z_min
            pairs = elevs

        for nm, z_top_raw in pairs:
            z_top = float(z_top_raw)
            if abs(z_top - prev_z) < 0.05 and len(pairs) == 1:
                prev_z = z_top - h_def
            h = round(z_top - prev_z, 6)
            if h <= 1e-3:
                continue
            no = len(inferred) + 1
            inferred.append(
                StoryDef(
                    no=no,
                    name=nm or f"{no}F",
                    std_floor_no=no,
                    bottom_z=round(prev_z, 6),
                    height=h,
                    is_basement=(round(z_top, 6) <= 1e-6),
                )
            )
            prev_z = z_top

    if inferred:
        return inferred

    zs = _cluster_z([float(n.xyz[2]) for n in model.nodes], tol=0.05)
    if len(zs) >= 2:
        for idx in range(len(zs) - 1):
            bot = zs[idx]
            top = zs[idx + 1]
            h = round(top - bot, 6)
            if h <= 1e-3:
                continue
            no = len(inferred) + 1
            inferred.append(
                StoryDef(
                    no=no,
                    name=f"{no}F",
                    std_floor_no=no,
                    bottom_z=bot,
                    height=h,
                    is_basement=(round(top, 6) <= 1e-6),
                )
            )
        if inferred:
            return inferred

    if len(zs) == 1:
        z0 = zs[0]
        bot = 0.0 if abs(z0) < 0.05 else round(z0 - h_def, 6)
        return [
            StoryDef(
                no=1,
                name="1F",
                std_floor_no=1,
                bottom_z=bot,
                height=h_def,
                is_basement=False,
            )
        ]

    return [
        StoryDef(
            no=1,
            name="1F",
            std_floor_no=1,
            bottom_z=0.0,
            height=h_def,
            is_basement=False,
        )
    ]


def list_standard_floor_groups(stories: Sequence[StoryDef]) -> dict[int, list[StoryDef]]:
    """Group ``stories`` by ``std_floor_no`` in bottom-to-top order."""
    groups: dict[int, list[StoryDef]] = {}
    for story in _sorted_stories(stories):
        groups.setdefault(int(story.std_floor_no), []).append(story)
    return groups


def get_story_by_plane_z(
    stories: Sequence[StoryDef],
    z_top: float,
    tol: float = DEFAULT_STORY_TOL_M,
) -> StoryDef | None:
    """Return the story whose ``top_z`` matches ``z_top`` within ``tol``."""
    best: StoryDef | None = None
    best_diff = float(tol)
    for story in _sorted_stories(stories):
        diff = abs(float(story.top_z) - float(z_top))
        if diff <= best_diff:
            best_diff = diff
            best = story
    return best


def _member_belongs_to_story(
    member: Member,
    node_map: dict[str, Node],
    story: StoryDef,
    tol: float = DEFAULT_STORY_TOL_M,
) -> bool:
    ni = node_map.get(member.i_node)
    nj = node_map.get(member.j_node)
    if ni is None or nj is None:
        return False
    zi = float(ni.xyz[2])
    zj = float(nj.xyz[2])
    bot = float(story.bottom_z)
    top = float(story.top_z)
    if abs(zi - zj) > 0.25:
        lo, hi = min(zi, zj), max(zi, zj)
        z_mid = 0.5 * (zi + zj)
        return (
            lo >= bot - tol
            and hi <= top + tol
            and (bot - 1e-4) < z_mid < (top + 1e-4)
        )
    z_avg = 0.5 * (zi + zj)
    return abs(z_avg - top) <= tol


def _area_belongs_to_story(
    area: Area,
    node_map: dict[str, Node],
    story: StoryDef,
    tol: float = DEFAULT_STORY_TOL_M,
) -> bool:
    pts = [node_map[nid].xyz for nid in area.node_ids if nid in node_map]
    if len(pts) < 3:
        return False
    zs = [float(p[2]) for p in pts]
    bot = float(story.bottom_z)
    top = float(story.top_z)
    if (area.type or "").strip().lower() == "wall":
        lo, hi = min(zs), max(zs)
        z_mid = 0.5 * (lo + hi)
        return (
            hi > lo + 0.25
            and lo >= bot - tol
            and hi <= top + tol
            and (bot - 1e-4) < z_mid < (top + 1e-4)
        )
    z_avg = sum(zs) / len(zs)
    return abs(z_avg - top) <= tol


def _point_belongs_to_story(
    node: Node,
    story: StoryDef,
    tol: float = DEFAULT_STORY_TOL_M,
) -> bool:
    nz = float(node.xyz[2])
    bot = float(story.bottom_z)
    top = float(story.top_z)
    return abs(nz - top) <= tol or (bot + tol < nz < top - tol)


def _extract_story_blueprint(
    model: UsmModel,
    story: StoryDef,
    *,
    tol: float = DEFAULT_STORY_TOL_M,
) -> _StoryBlueprint:
    node_map = {n.id: n for n in model.nodes}
    members = [
        m.model_copy(deep=True)
        for m in model.members
        if _member_belongs_to_story(m, node_map, story, tol=tol)
    ]
    areas = [
        a.model_copy(deep=True)
        for a in model.areas
        if _area_belongs_to_story(a, node_map, story, tol=tol)
    ]
    member_ids = {m.id for m in members}
    area_ids = {a.id for a in areas}

    point_loads = [
        pl.model_copy(deep=True)
        for pl in model.loads.point
        if pl.node_id in node_map and _point_belongs_to_story(node_map[pl.node_id], story, tol=tol)
    ]
    line_loads = [
        ll.model_copy(deep=True)
        for ll in model.loads.line
        if ll.member_id in member_ids
    ]
    area_loads = [
        al.model_copy(deep=True)
        for al in model.loads.area
        if al.area_id in area_ids
    ]
    slab_line_loads = [
        sl.model_copy(deep=True)
        for sl in model.loads.slab_line
        if sl.area_id in area_ids
    ]
    temp_loads = [
        tl.model_copy(deep=True)
        for tl in model.loads.temperature
        if (tl.target_type == "member" and tl.target_id in member_ids)
        or (tl.target_type == "area" and tl.target_id in area_ids)
    ]

    ref_nids: set[str] = set()
    for m in members:
        ref_nids.add(m.i_node)
        ref_nids.add(m.j_node)
    for a in areas:
        ref_nids.update(a.node_ids)
    for pl in point_loads:
        ref_nids.add(pl.node_id)

    story_support_xy: list[tuple[float, float]] = []
    for m in model.members:
        if (m.role or "").strip().lower() == "column":
            ni = node_map.get(m.i_node)
            nj = node_map.get(m.j_node)
            for nd in (ni, nj):
                if nd is not None and abs(float(nd.xyz[2]) - float(story.top_z)) <= tol:
                    story_support_xy.append((float(nd.xyz[0]), float(nd.xyz[1])))
    for a in model.areas:
        if (a.type or "").strip().lower() == "wall":
            for nid in a.node_ids:
                nd = node_map.get(nid)
                if nd is not None and abs(float(nd.xyz[2]) - float(story.top_z)) <= tol:
                    story_support_xy.append((float(nd.xyz[0]), float(nd.xyz[1])))

    bp_nodes = {
        nid: node_map[nid].model_copy(deep=True)
        for nid in ref_nids
        if nid in node_map
    }
    return _StoryBlueprint(
        src_bot=float(story.bottom_z),
        src_top=float(story.top_z),
        nodes=bp_nodes,
        members=members,
        areas=areas,
        point_loads=point_loads,
        line_loads=line_loads,
        area_loads=area_loads,
        temp_loads=temp_loads,
        slab_line_loads=slab_line_loads,
        extra_support_xy=story_support_xy,
    )


def _collect_bottom_restraints(
    model: UsmModel,
    bottom_z: float,
    tol: float = DEFAULT_STORY_TOL_M,
) -> list[tuple[float, float, Dof6]]:
    out: list[tuple[float, float, Dof6]] = []
    for n in model.nodes:
        if abs(float(n.xyz[2]) - bottom_z) <= tol and any(n.restraint):
            out.append((float(n.xyz[0]), float(n.xyz[1]), n.restraint))
    return out


def _match_xy_restraint(
    x: float,
    y: float,
    restraints: Sequence[tuple[float, float, Dof6]],
    tol_m: float = 0.02,
) -> Dof6 | None:
    best: Dof6 | None = None
    best_d = float(tol_m)
    for rx, ry, dof in restraints:
        d = math.hypot(x - rx, y - ry)
        if d <= best_d:
            best_d = d
            best = dof
    return best


def _clear_stories_geometry(
    work: UsmModel,
    targets: Sequence[StoryDef],
    *,
    lowest_story_no: int | None,
    tol: float = DEFAULT_STORY_TOL_M,
) -> dict[int, list[tuple[float, float, Dof6]]]:
    """Remove members, areas, and loads belonging to ``targets`` without deleting shared nodes."""
    node_map = {n.id: n for n in work.nodes}
    preserved_restraints: dict[int, list[tuple[float, float, Dof6]]] = {}
    drop_mids: set[str] = set()
    drop_aids: set[str] = set()
    drop_pl_objs: set[int] = set()

    for dst in targets:
        if lowest_story_no is not None and dst.no == lowest_story_no:
            preserved_restraints[dst.no] = _collect_bottom_restraints(
                work, float(dst.bottom_z), tol=tol
            )
        for m in work.members:
            if _member_belongs_to_story(m, node_map, dst, tol=tol):
                drop_mids.add(m.id)
        for a in work.areas:
            if _area_belongs_to_story(a, node_map, dst, tol=tol):
                drop_aids.add(a.id)
        for pl in work.loads.point:
            node = node_map.get(pl.node_id)
            if node is not None and _point_belongs_to_story(node, dst, tol=tol):
                drop_pl_objs.add(id(pl))

    work.members = [m for m in work.members if m.id not in drop_mids]
    work.areas = [a for a in work.areas if a.id not in drop_aids]
    work.loads.point = [pl for pl in work.loads.point if id(pl) not in drop_pl_objs]
    work.loads.line = [ll for ll in work.loads.line if ll.member_id not in drop_mids]
    work.loads.area = [al for al in work.loads.area if al.area_id not in drop_aids]
    work.loads.slab_line = [
        sl for sl in work.loads.slab_line if sl.area_id not in drop_aids
    ]
    work.loads.temperature = [
        tl
        for tl in work.loads.temperature
        if not (
            (tl.target_type == "member" and tl.target_id in drop_mids)
            or (tl.target_type == "area" and tl.target_id in drop_aids)
        )
    ]
    return preserved_restraints


def _prune_orphans(work: UsmModel) -> None:
    """Drop unreferenced nodes and loads pointing at non-existent targets."""
    used_nids: set[str] = set()
    for m in work.members:
        used_nids.add(m.i_node)
        used_nids.add(m.j_node)
    for a in work.areas:
        used_nids.update(a.node_ids)

    work.nodes = [n for n in work.nodes if n.id in used_nids]
    valid_nids = {n.id for n in work.nodes}
    valid_mids = {m.id for m in work.members}
    valid_aids = {a.id for a in work.areas}

    work.loads.point = [pl for pl in work.loads.point if pl.node_id in valid_nids]
    work.loads.line = [ll for ll in work.loads.line if ll.member_id in valid_mids]
    work.loads.area = [al for al in work.loads.area if al.area_id in valid_aids]
    work.loads.slab_line = [
        sl for sl in work.loads.slab_line if sl.area_id in valid_aids
    ]
    work.loads.temperature = [
        tl
        for tl in work.loads.temperature
        if (tl.target_type == "member" and tl.target_id in valid_mids)
        or (tl.target_type == "area" and tl.target_id in valid_aids)
    ]


def _member_id_prefix(role: str) -> str:
    r = (role or "").strip().lower()
    if r == "column":
        return "C"
    if r == "beam":
        return "B"
    if r == "brace":
        return "BR"
    return "M"


def _remap_z(z: float, src_bot: float, src_top: float, dst_bot: float, dst_top: float) -> float:
    src_h = src_top - src_bot
    if abs(src_h) <= 1e-6:
        t = 1.0 if abs(z - src_top) <= DEFAULT_STORY_TOL_M else 0.0
    else:
        t = (z - src_bot) / src_h
    return round(dst_bot + t * (dst_top - dst_bot), 6)


_SECONDARY_GROUP_TOKENS = ("secondary", "sec", "sub", "st-ys", "次梁")


def _beam_dir_xy(m: Member, nodes: dict[str, Node]) -> tuple[float, float] | None:
    ni = nodes.get(m.i_node)
    nj = nodes.get(m.j_node)
    if ni is None or nj is None:
        return None
    dx = float(nj.xyz[0]) - float(ni.xyz[0])
    dy = float(nj.xyz[1]) - float(ni.xyz[1])
    length = math.hypot(dx, dy)
    if length <= 1e-6:
        return None
    return (dx / length, dy / length)


def _classify_secondary_beam_ids(bp: _StoryBlueprint) -> set[str]:
    """Identify secondary beams via releases, group tags, collinear chains, and column/wall support.

    In frame/YJK models, secondary beams frequently omit end moment releases and
    ``group`` tags. When the story contains columns or shear walls, any continuous
    collinear beam line that touches zero columns/walls anywhere along its path is
    carried solely by primary girders and is therefore classified as secondary.
    """
    col_wall_xy: list[tuple[float, float]] = list(bp.extra_support_xy)
    for m in bp.members:
        if (m.role or "").strip().lower() == "column":
            for nid in (m.i_node, m.j_node):
                if nid in bp.nodes:
                    col_wall_xy.append((float(bp.nodes[nid].xyz[0]), float(bp.nodes[nid].xyz[1])))
    for a in bp.areas:
        if (a.type or "").strip().lower() == "wall":
            for nid in a.node_ids:
                if nid in bp.nodes:
                    col_wall_xy.append((float(bp.nodes[nid].xyz[0]), float(bp.nodes[nid].xyz[1])))

    def _on_col_or_wall(nid: str) -> bool:
        node = bp.nodes.get(nid)
        if node is None:
            return False
        nx, ny = float(node.xyz[0]), float(node.xyz[1])
        return any(math.hypot(nx - cx, ny - cy) <= 0.025 for cx, cy in col_wall_xy)

    sec_ids: set[str] = set()
    beam_members: dict[str, Member] = {}
    node_to_beams: dict[str, list[Member]] = {}
    for m in bp.members:
        role = (m.role or "").strip().lower()
        if role != "beam":
            continue
        beam_members[m.id] = m
        node_to_beams.setdefault(m.i_node, []).append(m)
        node_to_beams.setdefault(m.j_node, []).append(m)

        grp = (m.group or "").strip().lower()
        has_sec_group = any(tok in grp for tok in _SECONDARY_GROUP_TOKENS)
        has_pin_end = (
            (len(m.releases_i) >= 6 and (m.releases_i[4] or m.releases_i[5]))
            or (len(m.releases_j) >= 6 and (m.releases_j[4] or m.releases_j[5]))
        )
        if has_sec_group or has_pin_end:
            sec_ids.add(m.id)

    # 1. Propagate across interior beam crossings from explicitly tagged/pinned secondary beams
    queue = list(sec_ids)
    while queue:
        mid = queue.pop()
        cur = beam_members.get(mid)
        if cur is None:
            continue
        d_cur = _beam_dir_xy(cur, bp.nodes)
        if d_cur is None:
            continue
        for nid in (cur.i_node, cur.j_node):
            if _on_col_or_wall(nid):
                continue
            for nxt in node_to_beams.get(nid, ()):
                if nxt.id in sec_ids:
                    continue
                d_nxt = _beam_dir_xy(nxt, bp.nodes)
                if d_nxt is None:
                    continue
                dot = abs(d_cur[0] * d_nxt[0] + d_cur[1] * d_nxt[1])
                if dot >= 0.99:
                    sec_ids.add(nxt.id)
                    queue.append(nxt.id)

    # 2. Support-topology classification for un-hinged beam-to-beam secondary beams
    if col_wall_xy:
        visited: set[str] = set(sec_ids)
        for seed_id in beam_members:
            if seed_id in visited:
                continue
            chain: list[str] = [seed_id]
            visited.add(seed_id)
            chain_queue: list[str] = [seed_id]
            touches_col_wall = False
            while chain_queue:
                cur_id = chain_queue.pop()
                cur = beam_members[cur_id]
                d_cur = _beam_dir_xy(cur, bp.nodes)
                for nid in (cur.i_node, cur.j_node):
                    if _on_col_or_wall(nid):
                        touches_col_wall = True
                        continue
                    if d_cur is None:
                        continue
                    for nxt in node_to_beams.get(nid, ()):
                        if nxt.id in visited:
                            continue
                        d_nxt = _beam_dir_xy(nxt, bp.nodes)
                        if d_nxt is None:
                            continue
                        if abs(d_cur[0] * d_nxt[0] + d_cur[1] * d_nxt[1]) >= 0.99:
                            visited.add(nxt.id)
                            chain.append(nxt.id)
                            chain_queue.append(nxt.id)
            if not touches_col_wall:
                sec_ids.update(chain)

    return sec_ids


def _member_matches_role_filter(
    m: Member,
    include_roles: set[str] | None,
    secondary_beam_ids: set[str],
) -> bool:
    if include_roles is None:
        return True
    role = (m.role or "").strip().lower()
    if role in include_roles:
        return True
    if role == "beam":
        is_sec = m.id in secondary_beam_ids
        if "primary_beam" in include_roles and not is_sec:
            return True
        if "secondary_beam" in include_roles and is_sec:
            return True
    return False


def _replicate_blueprint_to_story(
    work: UsmModel,
    bp: _StoryBlueprint,
    dst: StoryDef,
    *,
    is_lowest: bool,
    include_roles: set[str] | None = None,
    include_slabs: bool = True,
    include_walls: bool = True,
    include_loads: bool = True,
    preserved_bottom_restraints: Sequence[tuple[float, float, Dof6]] = (),
    copy_donor_bottom_restraints: bool = False,
) -> dict[str, Node]:
    """Instantiate ``bp`` onto ``dst`` with linear Z-mapping and 5 mm node merging."""
    need_sec_split = include_roles is not None and (
        "primary_beam" in include_roles or "secondary_beam" in include_roles
    )
    secondary_beam_ids = _classify_secondary_beam_ids(bp) if need_sec_split else set()
    filtered_members = [
        m
        for m in bp.members
        if _member_matches_role_filter(m, include_roles, secondary_beam_ids)
    ]
    filtered_areas = [
        a
        for a in bp.areas
        if (
            ((a.type or "").strip().lower() == "wall" and include_walls)
            or ((a.type or "").strip().lower() != "wall" and include_slabs)
        )
    ]

    existing_nids = {n.id for n in work.nodes}
    existing_mids = {m.id for m in work.members}
    existing_aids = {a.id for a in work.areas}
    node_idx_by_id = {n.id: i for i, n in enumerate(work.nodes)}
    nid_map: dict[str, Node] = {}

    def map_node(src_nid: str) -> Node:
        if src_nid in nid_map:
            return nid_map[src_nid]
        src_n = bp.nodes[src_nid]
        sx, sy, sz = float(src_n.xyz[0]), float(src_n.xyz[1]), float(src_n.xyz[2])
        dz = _remap_z(sz, bp.src_bot, bp.src_top, float(dst.bottom_z), float(dst.top_z))
        target_xyz = (round(sx, 6), round(sy, 6), dz)

        desired_restraint: Dof6 = _FREE_DOF6
        if is_lowest and abs(dz - float(dst.bottom_z)) <= DEFAULT_STORY_TOL_M:
            matched = _match_xy_restraint(sx, sy, preserved_bottom_restraints)
            if matched is not None:
                desired_restraint = matched
            elif copy_donor_bottom_restraints and any(src_n.restraint):
                desired_restraint = src_n.restraint

        found = _find_node_near(work.nodes, target_xyz, tol_m=DEFAULT_NODE_TOL_M)
        if found is not None:
            if any(desired_restraint) and not any(found.restraint):
                updated = found.model_copy(update={"restraint": desired_restraint})
                idx = node_idx_by_id[found.id]
                work.nodes[idx] = updated
                found = updated
            nid_map[src_nid] = found
            return found

        new_node = Node(
            id=_unique_id("N", existing_nids),
            xyz=target_xyz,
            restraint=desired_restraint,
            tags=list(src_n.tags),
        )
        node_idx_by_id[new_node.id] = len(work.nodes)
        work.nodes.append(new_node)
        nid_map[src_nid] = new_node
        return new_node

    member_id_map: dict[str, str] = {}
    for m in filtered_members:
        if m.i_node not in bp.nodes or m.j_node not in bp.nodes:
            continue
        ni = map_node(m.i_node)
        nj = map_node(m.j_node)
        if math.dist(ni.xyz, nj.xyz) < 1e-6:
            continue
        axes = compute_csi_axes(ni.xyz, nj.xyz, beta_deg=m.beta)
        new_mid = _unique_id(_member_id_prefix(m.role), existing_mids)
        work.members.append(
            m.model_copy(
                update={
                    "id": new_mid,
                    "i_node": ni.id,
                    "j_node": nj.id,
                    "local_axes": axes,
                }
            )
        )
        member_id_map[m.id] = new_mid

    area_id_map: dict[str, str] = {}
    for a in filtered_areas:
        if any(nid not in bp.nodes for nid in a.node_ids):
            continue
        mapped_nids = [map_node(nid).id for nid in a.node_ids]
        prefix = "W" if (a.type or "").strip().lower() == "wall" else "S"
        new_aid = _unique_id(prefix, existing_aids)
        work.areas.append(a.model_copy(update={"id": new_aid, "node_ids": mapped_nids}))
        area_id_map[a.id] = new_aid

    if include_loads:
        for ll in bp.line_loads:
            new_mid = member_id_map.get(ll.member_id)
            if new_mid is not None:
                work.loads.line.append(ll.model_copy(update={"member_id": new_mid}))
        for al in bp.area_loads:
            new_aid = area_id_map.get(al.area_id)
            if new_aid is not None:
                work.loads.area.append(al.model_copy(update={"area_id": new_aid}))
        for sl in bp.slab_line_loads:
            new_aid = area_id_map.get(sl.area_id)
            if new_aid is not None:
                work.loads.slab_line.append(sl.model_copy(update={"area_id": new_aid}))
        for tl in bp.temp_loads:
            if tl.target_type == "member":
                new_mid = member_id_map.get(tl.target_id)
                if new_mid is not None:
                    work.loads.temperature.append(tl.model_copy(update={"target_id": new_mid}))
            elif tl.target_type == "area":
                new_aid = area_id_map.get(tl.target_id)
                if new_aid is not None:
                    work.loads.temperature.append(tl.model_copy(update={"target_id": new_aid}))
        for pl in bp.point_loads:
            target_node = nid_map.get(pl.node_id)
            if target_node is None and pl.node_id in bp.nodes:
                src_n = bp.nodes[pl.node_id]
                dz = _remap_z(
                    float(src_n.xyz[2]),
                    bp.src_bot,
                    bp.src_top,
                    float(dst.bottom_z),
                    float(dst.top_z),
                )
                target_node = _find_node_near(
                    work.nodes,
                    (round(float(src_n.xyz[0]), 6), round(float(src_n.xyz[1]), 6), dz),
                    tol_m=DEFAULT_NODE_TOL_M,
                )
            if target_node is not None:
                work.loads.point.append(pl.model_copy(update={"node_id": target_node.id}))

    return nid_map


def _transfer_restraints_to_new_lowest(
    work: UsmModel,
    old_bottom_z: float,
    old_restraints: Sequence[tuple[float, float, Dof6]],
    copied_nodes: dict[str, Node],
    new_bottom_z: float,
) -> None:
    """Move supports from ``old_bottom_z`` to ``new_bottom_z`` when downward verticals exist."""
    if not old_restraints or not copied_nodes:
        return
    moved_xy: list[tuple[float, float]] = []
    for node in copied_nodes.values():
        if abs(float(node.xyz[2]) - new_bottom_z) <= DEFAULT_STORY_TOL_M and any(node.restraint):
            moved_xy.append((float(node.xyz[0]), float(node.xyz[1])))
    if not moved_xy:
        return
    for idx, node in enumerate(work.nodes):
        if abs(float(node.xyz[2]) - old_bottom_z) <= DEFAULT_STORY_TOL_M and any(node.restraint):
            nx, ny = float(node.xyz[0]), float(node.xyz[1])
            if any(math.hypot(nx - mx, ny - my) <= 0.02 for mx, my in moved_xy):
                work.nodes[idx] = node.model_copy(update={"restraint": _FREE_DOF6})


def _shift_upper_geometry(
    work: UsmModel,
    upper_stories: Sequence[StoryDef],
    lower_stories: Sequence[StoryDef],
    z_insert: float,
    delta_z: float,
) -> None:
    """Shift stories at/above ``z_insert`` upward by ``delta_z``, splitting seam nodes cleanly."""
    node_map = {n.id: n for n in work.nodes}
    upper_mids: set[str] = set()
    upper_aids: set[str] = set()
    lower_nids: set[str] = set()

    for s in upper_stories:
        for m in work.members:
            if _member_belongs_to_story(m, node_map, s):
                upper_mids.add(m.id)
        for a in work.areas:
            if _area_belongs_to_story(a, node_map, s):
                upper_aids.add(a.id)

    for s in lower_stories:
        for m in work.members:
            if _member_belongs_to_story(m, node_map, s):
                lower_nids.add(m.i_node)
                lower_nids.add(m.j_node)
        for a in work.areas:
            if _area_belongs_to_story(a, node_map, s):
                lower_nids.update(a.node_ids)

    upper_nids: set[str] = set()
    for m in work.members:
        if m.id in upper_mids:
            upper_nids.add(m.i_node)
            upper_nids.add(m.j_node)
    for a in work.areas:
        if a.id in upper_aids:
            upper_nids.update(a.node_ids)
    for n in work.nodes:
        if float(n.xyz[2]) > z_insert + DEFAULT_STORY_TOL_M:
            upper_nids.add(n.id)

    existing_nids = {n.id for n in work.nodes}
    seam_remap: dict[str, str] = {}

    for idx, node in enumerate(list(work.nodes)):
        if node.id not in upper_nids:
            continue
        nx, ny, nz = float(node.xyz[0]), float(node.xyz[1]), float(node.xyz[2])
        shifted_xyz = (nx, ny, round(nz + delta_z, 6))
        if node.id in lower_nids:
            cloned = Node(
                id=_unique_id("N", existing_nids),
                xyz=shifted_xyz,
                restraint=_FREE_DOF6,
                tags=list(node.tags),
            )
            work.nodes.append(cloned)
            seam_remap[node.id] = cloned.id
        else:
            work.nodes[idx] = node.model_copy(update={"xyz": shifted_xyz})

    new_node_map = {n.id: n for n in work.nodes}
    for idx, m in enumerate(work.members):
        if m.id in upper_mids or m.i_node in seam_remap or m.j_node in seam_remap:
            new_i = seam_remap.get(m.i_node, m.i_node) if m.id in upper_mids else m.i_node
            new_j = seam_remap.get(m.j_node, m.j_node) if m.id in upper_mids else m.j_node
            axes = compute_csi_axes(
                new_node_map[new_i].xyz,
                new_node_map[new_j].xyz,
                beta_deg=m.beta,
            )
            work.members[idx] = m.model_copy(
                update={"i_node": new_i, "j_node": new_j, "local_axes": axes}
            )

    for idx, a in enumerate(work.areas):
        if a.id in upper_aids:
            new_nids = [seam_remap.get(nid, nid) for nid in a.node_ids]
            work.areas[idx] = a.model_copy(update={"node_ids": new_nids})


def create_story(
    session: ModelEditSession,
    *,
    name: str,
    height: float,
    position: Literal["top", "above", "below", "basement"] = "top",
    reference_story_no: int | None = None,
    copy_verticals: bool = False,
    std_floor_no: int | None = None,
) -> StoryDef:
    """Insert a new story at ``top``, ``basement``, or ``above``/``below`` a reference story."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Story name must not be empty")
    h = float(height)
    if h <= 0.0:
        raise ValueError(f"Story height must be > 0, got {height}")

    work = _copy_model_for_undo(session.model)
    has_existing = bool(work.stories or work.nodes or work.members or work.areas)

    if not has_existing:
        is_b = position == "basement"
        new_story = StoryDef(
            no=1,
            name=clean_name,
            std_floor_no=std_floor_no if std_floor_no is not None else 1,
            bottom_z=round(-h, 6) if is_b else 0.0,
            height=h,
            is_basement=is_b,
        )
        work.stories = [new_story]
        session.apply_model_snapshot(work, f"新增楼层 {clean_name}")
        return new_story

    stories = ensure_stories(work)
    new_std = (
        int(std_floor_no)
        if std_floor_no is not None
        else (max((s.std_floor_no for s in stories), default=0) + 1)
    )

    donor: StoryDef
    if position == "top":
        donor = stories[-1]
        inserted = StoryDef(
            no=len(stories) + 1,
            name=clean_name,
            std_floor_no=new_std,
            bottom_z=float(donor.top_z),
            height=h,
            is_basement=False,
        )
        updated_stories = _renumber_stories([*stories, inserted])
        final_story = next(
            s
            for s in updated_stories
            if s.bottom_z == inserted.bottom_z and s.name == clean_name
        )
        if copy_verticals:
            bp = _extract_story_blueprint(work, donor)
            _replicate_blueprint_to_story(
                work,
                bp,
                final_story,
                is_lowest=False,
                include_roles={"column", "brace"},
                include_slabs=False,
                include_walls=True,
                include_loads=False,
            )

    elif position == "basement":
        donor = stories[0]
        old_restraints = _collect_bottom_restraints(work, float(donor.bottom_z))
        new_bot = round(float(donor.bottom_z) - h, 6)
        inserted = StoryDef(
            no=1,
            name=clean_name,
            std_floor_no=new_std,
            bottom_z=new_bot,
            height=h,
            is_basement=True,
        )
        updated_stories = _renumber_stories([inserted, *stories])
        final_story = updated_stories[0]
        if copy_verticals:
            bp = _extract_story_blueprint(work, donor)
            copied_nodes = _replicate_blueprint_to_story(
                work,
                bp,
                final_story,
                is_lowest=True,
                include_roles={"column", "brace"},
                include_slabs=False,
                include_walls=True,
                include_loads=False,
                preserved_bottom_restraints=old_restraints,
                copy_donor_bottom_restraints=True,
            )
            _transfer_restraints_to_new_lowest(
                work,
                float(donor.bottom_z),
                old_restraints,
                copied_nodes,
                float(final_story.bottom_z),
            )

    elif position in ("above", "below"):
        if reference_story_no is None:
            ref = stories[-1] if position == "above" else stories[0]
        else:
            ref_match = [s for s in stories if s.no == reference_story_no]
            if not ref_match:
                raise ValueError(f"Reference story no={reference_story_no} not found")
            ref = ref_match[0]

        donor = ref
        z_insert = float(ref.top_z) if position == "above" else float(ref.bottom_z)
        lower_stories = [s for s in stories if float(s.bottom_z) < z_insert - 1e-4]
        upper_stories = [s for s in stories if float(s.bottom_z) >= z_insert - 1e-4]

        old_lowest_restraints: list[tuple[float, float, Dof6]] = []
        if not lower_stories:
            old_lowest_restraints = _collect_bottom_restraints(work, z_insert)

        _shift_upper_geometry(work, upper_stories, lower_stories, z_insert, h)
        shifted_upper = [
            s.model_copy(update={"bottom_z": round(float(s.bottom_z) + h, 6)})
            for s in upper_stories
        ]
        if donor in upper_stories:
            donor_for_copy = next(s for s in shifted_upper if s.no == donor.no)
        else:
            donor_for_copy = donor

        new_top = round(z_insert + h, 6)
        is_b = bool(ref.is_basement and new_top <= 1e-6)
        inserted = StoryDef(
            no=len(stories) + 1,
            name=clean_name,
            std_floor_no=new_std,
            bottom_z=round(z_insert, 6),
            height=h,
            is_basement=is_b,
        )
        updated_stories = _renumber_stories([*lower_stories, inserted, *shifted_upper])
        final_story = next(
            s
            for s in updated_stories
            if abs(float(s.bottom_z) - z_insert) <= 1e-4 and s.name == clean_name
        )
        if copy_verticals:
            is_new_lowest = final_story.no == 1
            bp = _extract_story_blueprint(work, donor_for_copy)
            copied_nodes = _replicate_blueprint_to_story(
                work,
                bp,
                final_story,
                is_lowest=is_new_lowest,
                include_roles={"column", "brace"},
                include_slabs=False,
                include_walls=True,
                include_loads=False,
                preserved_bottom_restraints=old_lowest_restraints if is_new_lowest else (),
                copy_donor_bottom_restraints=is_new_lowest,
            )
            if is_new_lowest and old_lowest_restraints:
                _transfer_restraints_to_new_lowest(
                    work,
                    round(z_insert + h, 6),
                    old_lowest_restraints,
                    copied_nodes,
                    float(final_story.bottom_z),
                )
    else:
        raise ValueError(f"Unsupported story position: {position!r}")

    work.stories = updated_stories
    session.apply_model_snapshot(work, f"新增楼层 {clean_name}")
    return final_story


def _next_story_name(stories: Sequence[StoryDef], is_basement: bool = False) -> str:
    used = {s.name for s in stories}
    idx = sum(1 for s in stories if s.is_basement == is_basement) + 1
    while True:
        cand = f"B{idx}" if is_basement else f"{idx}F"
        if cand not in used:
            return cand
        idx += 1


def copy_story(
    session: ModelEditSession,
    *,
    source_story_no: int,
    target_story_nos: list[int] | None = None,
    create_new_count: int = 0,
    new_height: float | None = None,
    include_roles: set[str] | None = None,
    include_slabs: bool = True,
    include_walls: bool = True,
    include_loads: bool = True,
    clear_target: bool = True,
    link_standard_floor: bool = False,
) -> list[StoryDef]:
    """Copy a story's geometry and loads to existing and/or newly appended stories."""
    work = _copy_model_for_undo(session.model)
    stories = ensure_stories(work)
    src_matches = [s for s in stories if s.no == source_story_no]
    if not src_matches:
        raise ValueError(f"Source story no={source_story_no} not found")
    src = src_matches[0]

    role_filter = (
        {r.strip().lower() for r in include_roles}
        if include_roles is not None
        else None
    )

    story_by_no = {s.no: s for s in stories}
    targets: list[StoryDef] = []
    seen_nos: set[int] = set()
    if target_story_nos:
        for tno in target_story_nos:
            if tno not in story_by_no:
                raise ValueError(f"Target story no={tno} not found")
            if tno == src.no or tno in seen_nos:
                continue
            seen_nos.add(tno)
            targets.append(story_by_no[tno])

    created_stories: list[StoryDef] = []
    if create_new_count > 0:
        h_new = float(new_height) if new_height is not None else float(src.height)
        if h_new <= 0.0:
            raise ValueError(f"new_height must be > 0, got {h_new}")
        cur_top = float(stories[-1].top_z)
        cur_no = max((s.no for s in stories), default=0) + 1
        for _ in range(int(create_new_count)):
            new_name = _next_story_name([*stories, *created_stories], is_basement=False)
            st = StoryDef(
                no=cur_no,
                name=new_name,
                std_floor_no=src.std_floor_no,
                bottom_z=round(cur_top, 6),
                height=h_new,
                is_basement=False,
            )
            created_stories.append(st)
            targets.append(st)
            cur_top = float(st.top_z)
            cur_no += 1

    if not targets:
        return []

    all_stories = _renumber_stories([*stories, *created_stories])
    next_std_no = max((s.std_floor_no for s in all_stories), default=0) + 1
    updated_map: dict[int, StoryDef] = {s.no: s for s in all_stories}
    target_nos = [t.no for t in targets]
    for idx, tno in enumerate(target_nos):
        orig = updated_map[tno]
        if link_standard_floor:
            updated_map[tno] = orig.model_copy(update={"std_floor_no": src.std_floor_no})
        else:
            updated_map[tno] = orig.model_copy(update={"std_floor_no": next_std_no + idx})

    final_stories = _renumber_stories(list(updated_map.values()))
    final_by_no = {s.no: s for s in final_stories}
    final_src = final_by_no[src.no]
    final_targets = [final_by_no[tno] for tno in target_nos]
    lowest_no = final_stories[0].no if final_stories else None

    bp = _extract_story_blueprint(work, final_src)
    preserved: dict[int, list[tuple[float, float, Dof6]]] = {}
    if clear_target:
        existing_targets = [t for t in final_targets if t.no in story_by_no]
        if existing_targets:
            preserved = _clear_stories_geometry(
                work,
                existing_targets,
                lowest_story_no=lowest_no,
            )
            _prune_orphans(work)

    for dst in _sorted_stories(final_targets):
        _replicate_blueprint_to_story(
            work,
            bp,
            dst,
            is_lowest=(lowest_no is not None and dst.no == lowest_no),
            include_roles=role_filter,
            include_slabs=include_slabs,
            include_walls=include_walls,
            include_loads=include_loads,
            preserved_bottom_restraints=preserved.get(dst.no, ()),
        )

    _prune_orphans(work)
    work.stories = final_stories
    session.apply_model_snapshot(work, f"复制楼层 {src.name}")
    return final_targets


def _expand_row_names(
    row: StoryAssemblyRow,
    used_names: set[str],
    start_no: int,
) -> list[str]:
    base = row.name.strip()
    if not base:
        raise ValueError("StoryAssemblyRow.name must not be empty")
    count = int(row.repeat_count)
    if count < 1:
        raise ValueError(f"repeat_count must be >= 1, got {row.repeat_count}")

    names: list[str] = []
    match = _NAME_NUM_RE.match(base) if count > 1 else None
    for idx in range(count):
        if count == 1:
            cand = base
        elif match is not None:
            prefix = match.group("prefix")
            num = int(match.group("num"))
            suffix = match.group("suffix")
            if row.is_basement and prefix.upper() == "B" and num - idx >= 1:
                cand = f"{prefix}{num - idx}{suffix}"
            else:
                cand = f"{prefix}{num + idx}{suffix}"
        else:
            cand = f"{base}-{idx + 1}"

        if cand in used_names:
            cand = f"{cand}_{start_no + idx}"
        used_names.add(cand)
        names.append(cand)
    return names


def assemble_stories(
    session: ModelEditSession,
    *,
    base_elevation_m: float,
    rows: list[StoryAssemblyRow],
    include_loads: bool = True,
) -> list[StoryDef]:
    """Rebuild the building's story stack and geometry from a declarative assembly table."""
    if not rows:
        raise ValueError("rows must not be empty")

    work = _copy_model_for_undo(session.model)
    has_old = bool(work.stories or work.nodes or work.members or work.areas)
    old_stories = ensure_stories(work) if has_old else []

    bp_by_story_no: dict[int, _StoryBlueprint] = {}
    bp_by_std_no: dict[int, _StoryBlueprint] = {}
    for st in old_stories:
        bp = _extract_story_blueprint(work, st)
        bp_by_story_no[st.no] = bp
        bp_by_std_no.setdefault(int(st.std_floor_no), bp)

    old_bottom_restraints: list[tuple[float, float, Dof6]] = []
    if old_stories:
        old_bottom_restraints = _collect_bottom_restraints(
            work, float(old_stories[0].bottom_z)
        )

    cur_z = round(float(base_elevation_m), 6)
    used_names: set[str] = set()
    assembled: list[tuple[StoryDef, StoryAssemblyRow]] = []
    cur_no = 1

    for row in rows:
        h = float(row.height)
        if h <= 0.0:
            raise ValueError(f"Story height must be > 0, got {row.height}")
        if int(row.std_floor_no) < 1:
            raise ValueError(f"std_floor_no must be >= 1, got {row.std_floor_no}")
        expanded_names = _expand_row_names(row, used_names, cur_no)
        for nm in expanded_names:
            st = StoryDef(
                no=cur_no,
                name=nm,
                std_floor_no=int(row.std_floor_no),
                bottom_z=cur_z,
                height=h,
                is_basement=bool(row.is_basement),
            )
            assembled.append((st, row))
            cur_z = round(cur_z + h, 6)
            cur_no += 1

    work.nodes = []
    work.members = []
    work.areas = []
    work.loads.point = []
    work.loads.line = []
    work.loads.area = []
    work.loads.temperature = []

    for st, row in assembled:
        bp: _StoryBlueprint | None = None
        if row.source_story_no is not None:
            bp = bp_by_story_no.get(int(row.source_story_no))
        if bp is None:
            bp = bp_by_std_no.get(int(row.std_floor_no))
        if bp is None:
            continue
        is_lowest = st.no == 1
        _replicate_blueprint_to_story(
            work,
            bp,
            st,
            is_lowest=is_lowest,
            include_loads=include_loads,
            preserved_bottom_restraints=old_bottom_restraints if is_lowest else (),
            copy_donor_bottom_restraints=is_lowest,
        )

    work.stories = [st for st, _row in assembled]
    session.apply_model_snapshot(work, "楼层组装")
    return list(work.stories)


def sync_standard_floor(
    session: ModelEditSession,
    source_story_no: int,
    *,
    coalesce_with_last_edit: bool = True,
) -> int:
    """Propagate ``source_story_no``'s full layout & loads to all sibling stories in its group."""
    if not session.model.stories:
        return 0
    stories = ensure_stories(session.model)
    src_matches = [s for s in stories if s.no == source_story_no]
    if not src_matches:
        raise ValueError(f"Story no={source_story_no} not found")
    src = src_matches[0]
    siblings = [
        s
        for s in stories
        if s.std_floor_no == src.std_floor_no and s.no != src.no
    ]
    if not siblings:
        return 0

    work = _copy_model_for_undo(session.model)
    bp = _extract_story_blueprint(work, src)
    lowest_no = stories[0].no if stories else None

    preserved = _clear_stories_geometry(
        work,
        siblings,
        lowest_story_no=lowest_no,
    )
    _prune_orphans(work)

    for sib in _sorted_stories(siblings):
        _replicate_blueprint_to_story(
            work,
            bp,
            sib,
            is_lowest=(lowest_no is not None and sib.no == lowest_no),
            include_loads=True,
            preserved_bottom_restraints=preserved.get(sib.no, ()),
        )

    _prune_orphans(work)
    work.stories = stories

    if coalesce_with_last_edit and session.undo_stack:
        session.coalesce_last_edit_with_snapshot(
            work,
            suffix=f" (同步标准层 {src.std_floor_no})",
        )
    else:
        session.apply_model_snapshot(work, f"同步标准层 {src.std_floor_no}")
    return len(siblings)


__all__ = [
    "DEFAULT_STORY_TOL_M",
    "StoryAssemblyRow",
    "assemble_stories",
    "copy_story",
    "create_story",
    "ensure_stories",
    "get_story_by_plane_z",
    "list_standard_floor_groups",
    "sync_standard_floor",
]
