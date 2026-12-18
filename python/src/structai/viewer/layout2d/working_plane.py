"""2D working-plane projection & coordinate mapping onto 3D USM coordinates."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal

from structai.usm import Node, Section, StoryDef, UsmModel
from structai.viewer.state import extract_story_elevations, has_story_concept


@dataclass(frozen=True)
class WorkingPlane:
    """Orthogonal 2D working plane mapped into 3D USM coordinates."""

    kind: Literal["story_plan", "elevation_x", "elevation_y", "z_cut", "top_all"]
    name: str
    origin_m: tuple[float, float, float]
    z_bot_m: float
    z_top_m: float
    slice_tol_m: float = 0.25
    story_no: int | None = None
    std_floor_no: int | None = None
    linked_story_names: tuple[str, ...] = ()

    def project_point(self, xyz: tuple[float, float, float]) -> tuple[float, float]:
        if self.kind == "elevation_x":
            return (float(xyz[1]), float(xyz[2]))
        if self.kind == "elevation_y":
            return (float(xyz[0]), float(xyz[2]))
        return (float(xyz[0]), float(xyz[1]))

    def unproject_point(
        self,
        u: float,
        v: float,
        *,
        at_bottom: bool = False,
    ) -> tuple[float, float, float]:
        if self.kind == "elevation_x":
            return (float(self.origin_m[0]), float(u), float(v))
        if self.kind == "elevation_y":
            return (float(u), float(self.origin_m[1]), float(v))
        z_val = float(self.z_bot_m if at_bottom else self.z_top_m)
        return (float(u), float(v), z_val)


@dataclass(frozen=True)
class ProjectedNode:
    """2D projection of a USM node on the active working plane."""

    id: str
    uv: tuple[float, float]
    xyz: tuple[float, float, float]
    is_restrained: bool
    restraint: tuple[bool, bool, bool, bool, bool, bool]
    ghost: bool = False


@dataclass(frozen=True)
class ProjectedMember:
    """2D projection of a USM frame member on the active working plane."""

    id: str
    role: str
    i_node: str
    j_node: str
    p1_uv: tuple[float, float]
    p2_uv: tuple[float, float]
    section_id: str
    width_m: float
    depth_m: float
    ghost: bool = False
    is_point_column: bool = False


@dataclass(frozen=True)
class ProjectedArea:
    """2D projection of a USM slab or shear wall on the active working plane."""

    id: str
    area_type: str
    polygon_uv: list[tuple[float, float]]
    thickness: float
    ghost: bool = False


@dataclass(frozen=True)
class ProjectedSlabLineLoad:
    """2D projection of a USM slab-interior line load on the active working plane."""

    area_id: str
    pattern: str
    p1_uv: tuple[float, float]
    p2_uv: tuple[float, float]
    val_kn_m: float
    width_m: float = 0.2
    source_tag: str = ""


@dataclass
class WorkingPlaneProjection:
    """Read-only snapshot of active + ghost structural entities on a ``WorkingPlane``."""

    plane: WorkingPlane
    nodes: list[ProjectedNode] = field(default_factory=list)
    members: list[ProjectedMember] = field(default_factory=list)
    areas: list[ProjectedArea] = field(default_factory=list)
    slab_line_loads: list[ProjectedSlabLineLoad] = field(default_factory=list)
    grid_xs: list[float] = field(default_factory=list)
    grid_ys: list[float] = field(default_factory=list)
    custom_line_grids: list[Any] = field(default_factory=list)
    custom_arc_grids: list[Any] = field(default_factory=list)


def _cluster_coords(vals: list[float], tol: float = 0.05) -> list[float]:
    if not vals:
        return []
    clusters: list[float] = []
    for v in sorted(vals):
        if not clusters or abs(v - clusters[-1]) > tol:
            clusters.append(round(v, 4))
        else:
            clusters[-1] = round(0.5 * (clusters[-1] + v), 4)
    return clusters


def extract_grid_lines(model: UsmModel) -> tuple[list[float], list[float]]:
    """Infer clean orthogonal X and Y axis coordinates from nodes/columns."""
    xs: list[float] = []
    ys: list[float] = []
    node_map = {n.id: n for n in model.nodes}
    col_nodes: set[str] = set()
    for m in model.members:
        if (m.role or "").lower() == "column":
            col_nodes.add(m.i_node)
            col_nodes.add(m.j_node)
    target_nodes = [node_map[nid] for nid in col_nodes if nid in node_map] or model.nodes
    for n in target_nodes:
        xs.append(float(n.xyz[0]))
        ys.append(float(n.xyz[1]))
    return (_cluster_coords(xs, tol=0.05), _cluster_coords(ys, tol=0.05))


def build_working_planes(model: UsmModel | None) -> list[WorkingPlane]:
    """Build story plans, X/Y elevation planes, or spatial Z-cut planes for ``model``."""
    if model is None or (not model.nodes and not model.members and not model.areas and not model.stories):
        return [
            WorkingPlane(
                kind="story_plan",
                name="1F 平面 (Z=3.60m)",
                origin_m=(0.0, 0.0, 3.60),
                z_bot_m=0.0,
                z_top_m=3.60,
            ),
            WorkingPlane(
                kind="elevation_y",
                name="立面 Y = 0.00m",
                origin_m=(0.0, 0.0, 0.0),
                z_bot_m=0.0,
                z_top_m=3.60,
            ),
            WorkingPlane(
                kind="elevation_x",
                name="立面 X = 0.00m",
                origin_m=(0.0, 0.0, 0.0),
                z_bot_m=0.0,
                z_top_m=3.60,
            ),
        ]

    planes: list[WorkingPlane] = []
    grid_xs, grid_ys = extract_grid_lines(model)
    is_story = has_story_concept(model)

    if model.stories:
        sorted_stories = sorted(model.stories, key=lambda x: (float(x.bottom_z), int(x.no)))
        groups: dict[int, list[StoryDef]] = {}
        for st in sorted_stories:
            groups.setdefault(int(st.std_floor_no), []).append(st)
        for std_no, grp in sorted(
            groups.items(),
            key=lambda kv: (float(kv[1][0].bottom_z), int(kv[1][0].no)),
        ):
            first = min(grp, key=lambda x: (int(x.no), float(x.bottom_z)))
            last = grp[-1]
            if len(grp) == 1:
                label = f"{first.name} (标准层 {std_no}, Z={first.top_z:.2f}m)"
            else:
                label = (
                    f"[标准层 {std_no}] {first.name}~{last.name} "
                    f"(共{len(grp)}层, Z={first.top_z:.2f}m)"
                )
            planes.append(
                WorkingPlane(
                    kind="story_plan",
                    name=label,
                    origin_m=(0.0, 0.0, float(first.top_z)),
                    z_bot_m=float(first.bottom_z),
                    z_top_m=float(first.top_z),
                    story_no=int(first.no),
                    std_floor_no=std_no,
                    linked_story_names=tuple(x.name for x in grp),
                )
            )
    elif is_story:
        stories = extract_story_elevations(model)
        zs_raw = [z for _nm, z in stories]
        z_min = min((float(n.xyz[2]) for n in model.nodes), default=0.0)
        # Filter out base ground elevation if higher story levels exist
        if len(zs_raw) >= 2 and abs(zs_raw[0] - z_min) < 0.1:
            levels = list(stories)
            prev_z = levels[0][1]
            for name, z_top in levels[1:]:
                planes.append(
                    WorkingPlane(
                        kind="story_plan",
                        name=f"{name} (Z={z_top:.2f}m)",
                        origin_m=(0.0, 0.0, z_top),
                        z_bot_m=prev_z,
                        z_top_m=z_top,
                    )
                )
                prev_z = z_top
        elif stories:
            prev_z = z_min
            for name, z_top in stories:
                if abs(z_top - prev_z) < 0.05 and len(stories) == 1:
                    prev_z = z_top - 3.6
                planes.append(
                    WorkingPlane(
                        kind="story_plan",
                        name=f"{name} (Z={z_top:.2f}m)",
                        origin_m=(0.0, 0.0, z_top),
                        z_bot_m=prev_z,
                        z_top_m=z_top,
                    )
                )
                prev_z = z_top
    else:
        zs = _cluster_coords([float(n.xyz[2]) for n in model.nodes], tol=0.20)
        z_lo = zs[0] if zs else 0.0
        z_hi = zs[-1] if zs else 0.0
        planes.append(
            WorkingPlane(
                kind="top_all",
                name=f"俯视全投影 (Z={z_lo:.2f}~{z_hi:.2f}m)",
                origin_m=(0.0, 0.0, z_hi),
                z_bot_m=z_lo,
                z_top_m=z_hi,
                slice_tol_m=max(0.5, z_hi - z_lo + 1.0),
            )
        )
        for zv in zs[:12]:
            planes.append(
                WorkingPlane(
                    kind="z_cut",
                    name=f"Z 切片 (Z={zv:.2f}m)",
                    origin_m=(0.0, 0.0, zv),
                    z_bot_m=zv - 3.0,
                    z_top_m=zv,
                    slice_tol_m=0.25,
                )
            )

    if not planes:
        planes.append(
            WorkingPlane(
                kind="story_plan",
                name="1F 平面 (Z=3.60m)",
                origin_m=(0.0, 0.0, 3.60),
                z_bot_m=0.0,
                z_top_m=3.60,
            )
        )

    z_all = (
        [float(n.xyz[2]) for n in model.nodes]
        + [float(s.bottom_z) for s in model.stories]
        + [float(s.top_z) for s in model.stories]
    ) or [0.0, 3.6]
    for y0 in grid_ys[:12]:
        planes.append(
            WorkingPlane(
                kind="elevation_y",
                name=f"立面 Y={y0:.2f}m",
                origin_m=(0.0, y0, 0.0),
                z_bot_m=min(z_all),
                z_top_m=max(z_all),
                slice_tol_m=0.25,
            )
        )
    for x0 in grid_xs[:12]:
        planes.append(
            WorkingPlane(
                kind="elevation_x",
                name=f"立面 X={x0:.2f}m",
                origin_m=(x0, 0.0, 0.0),
                z_bot_m=min(z_all),
                z_top_m=max(z_all),
                slice_tol_m=0.25,
            )
        )
    return planes


def _section_footprint_dims(sec: Section | None) -> tuple[float, float]:
    if sec is None:
        return (0.30, 0.50)
    dims = sec.dims
    w = float(dims.get("b") or dims.get("bf") or dims.get("d") or dims.get("thickness") or 0.35)
    h = float(dims.get("h") or dims.get("d") or dims.get("h_i") or dims.get("thickness") or 0.50)
    return (max(0.08, w), max(0.08, h))


def _spans_story(z1: float, z2: float, z_bot: float, z_top: float, tol: float) -> bool:
    lo, hi = min(z1, z2), max(z1, z2)
    return (
        hi > lo + 0.25
        and lo <= z_top + tol
        and hi >= z_bot - tol
        and (abs(lo - z_bot) <= tol or abs(hi - z_top) <= tol or (lo < z_top - tol and hi > z_bot + tol))
    )


def extract_plane_projection(
    model: UsmModel | None,
    plane: WorkingPlane,
    *,
    show_below_ghost: bool = True,
    custom_grids: Any | None = None,
) -> WorkingPlaneProjection:
    """Project visible active & ghost USM objects onto ``plane`` without modifying ``model``."""
    proj = WorkingPlaneProjection(plane=plane)
    if custom_grids is not None:
        proj.custom_line_grids = list(getattr(custom_grids, "lines", []) or [])
        proj.custom_arc_grids = list(getattr(custom_grids, "arcs", []) or [])
    if model is None:
        return proj

    proj.grid_xs, proj.grid_ys = extract_grid_lines(model)
    node_map: dict[str, Node] = {n.id: n for n in model.nodes}
    sec_map: dict[str, Section] = {s.id: s for s in model.sections}
    tol = plane.slice_tol_m

    if plane.kind in ("story_plan", "z_cut", "top_all"):
        is_top_all = plane.kind == "top_all"
        for n in model.nodes:
            z = float(n.xyz[2])
            if is_top_all or abs(z - plane.z_top_m) <= tol:
                proj.nodes.append(
                    ProjectedNode(
                        id=n.id,
                        uv=plane.project_point(n.xyz),
                        xyz=n.xyz,
                        is_restrained=any(n.restraint),
                        restraint=n.restraint,
                        ghost=False,
                    )
                )
            elif show_below_ghost and abs(z - plane.z_bot_m) <= tol and any(n.restraint):
                proj.nodes.append(
                    ProjectedNode(
                        id=n.id,
                        uv=plane.project_point(n.xyz),
                        xyz=n.xyz,
                        is_restrained=True,
                        restraint=n.restraint,
                        ghost=True,
                    )
                )

        for m in model.members:
            ni = node_map.get(m.i_node)
            nj = node_map.get(m.j_node)
            if ni is None or nj is None:
                continue
            zi, zj = float(ni.xyz[2]), float(nj.xyz[2])
            sec = sec_map.get(m.section_id)
            w_m, d_m = _section_footprint_dims(sec)
            role = (m.role or "").lower()
            p1 = plane.project_point(ni.xyz)
            p2 = plane.project_point(nj.xyz)

            if is_top_all:
                is_col = role == "column" or (
                    math.hypot(p2[0] - p1[0], p2[1] - p1[1]) < 0.05 and abs(zj - zi) > 0.25
                )
                proj.members.append(
                    ProjectedMember(
                        id=m.id,
                        role=role,
                        i_node=m.i_node,
                        j_node=m.j_node,
                        p1_uv=p1,
                        p2_uv=p2,
                        section_id=m.section_id,
                        width_m=w_m,
                        depth_m=d_m,
                        ghost=False,
                        is_point_column=is_col,
                    )
                )
                continue

            if abs(zi - plane.z_top_m) <= tol and abs(zj - plane.z_top_m) <= tol:
                proj.members.append(
                    ProjectedMember(
                        id=m.id,
                        role=role,
                        i_node=m.i_node,
                        j_node=m.j_node,
                        p1_uv=p1,
                        p2_uv=p2,
                        section_id=m.section_id,
                        width_m=w_m,
                        depth_m=d_m,
                        ghost=False,
                        is_point_column=False,
                    )
                )
            elif (role == "column" or abs(zj - zi) > 0.25) and _spans_story(
                zi, zj, plane.z_bot_m, plane.z_top_m, tol
            ):
                proj.members.append(
                    ProjectedMember(
                        id=m.id,
                        role=role,
                        i_node=m.i_node,
                        j_node=m.j_node,
                        p1_uv=p1,
                        p2_uv=p2,
                        section_id=m.section_id,
                        width_m=w_m,
                        depth_m=d_m,
                        ghost=False,
                        is_point_column=math.hypot(p2[0] - p1[0], p2[1] - p1[1]) < 0.25,
                    )
                )
            elif show_below_ghost and (role == "column" or abs(zj - zi) > 0.25):
                if abs(max(zi, zj) - plane.z_bot_m) <= tol and min(zi, zj) < plane.z_bot_m - 0.25:
                    proj.members.append(
                        ProjectedMember(
                            id=m.id,
                            role=role,
                            i_node=m.i_node,
                            j_node=m.j_node,
                            p1_uv=p1,
                            p2_uv=p2,
                            section_id=m.section_id,
                            width_m=w_m,
                            depth_m=d_m,
                            ghost=True,
                            is_point_column=True,
                        )
                    )

        for a in model.areas:
            pts = [node_map[nid].xyz for nid in a.node_ids if nid in node_map]
            if len(pts) < 3:
                continue
            zs = [float(p[2]) for p in pts]
            atype = (a.type or "").lower()
            if atype == "wall":
                z_lo, z_hi = min(zs), max(zs)
                if is_top_all or _spans_story(z_lo, z_hi, plane.z_bot_m, plane.z_top_m, tol):
                    # Extract unique XY footprint endpoints for the wall line
                    uniq_xy: list[tuple[float, float]] = []
                    for p in pts:
                        xy = (float(p[0]), float(p[1]))
                        if not any(math.hypot(xy[0] - q[0], xy[1] - q[1]) < 0.02 for q in uniq_xy):
                            uniq_xy.append(xy)
                    if len(uniq_xy) >= 2:
                        proj.areas.append(
                            ProjectedArea(
                                id=a.id,
                                area_type="wall",
                                polygon_uv=uniq_xy,
                                thickness=float(a.thickness),
                                ghost=False,
                            )
                        )
                elif show_below_ghost and abs(z_hi - plane.z_bot_m) <= tol and z_lo < plane.z_bot_m - 0.25:
                    uniq_xy = []
                    for p in pts:
                        xy = (float(p[0]), float(p[1]))
                        if not any(math.hypot(xy[0] - q[0], xy[1] - q[1]) < 0.02 for q in uniq_xy):
                            uniq_xy.append(xy)
                    if len(uniq_xy) >= 2:
                        proj.areas.append(
                            ProjectedArea(
                                id=a.id,
                                area_type="wall",
                                polygon_uv=uniq_xy,
                                thickness=float(a.thickness),
                                ghost=True,
                            )
                        )
            else:
                z_avg = sum(zs) / len(zs)
                if is_top_all or abs(z_avg - plane.z_top_m) <= tol:
                    proj.areas.append(
                        ProjectedArea(
                            id=a.id,
                            area_type=atype,
                            polygon_uv=[plane.project_point(p) for p in pts],
                            thickness=float(a.thickness),
                            ghost=False,
                        )
                    )
        active_slab_ids = {
            pa.id for pa in proj.areas if not pa.ghost and pa.area_type != "wall"
        }
        for sl in model.loads.slab_line:
            if sl.area_id in active_slab_ids:
                proj.slab_line_loads.append(
                    ProjectedSlabLineLoad(
                        area_id=sl.area_id,
                        pattern=sl.pattern,
                        p1_uv=(float(sl.p1[0]), float(sl.p1[1])),
                        p2_uv=(float(sl.p2[0]), float(sl.p2[1])),
                        val_kn_m=0.5 * (float(sl.val_i) + float(sl.val_j)),
                        width_m=float(sl.width),
                        source_tag=str(getattr(sl, "source_tag", "") or ""),
                    )
                )
        return proj

    # Elevation planes (X = const or Y = const)
    coord_idx = 0 if plane.kind == "elevation_x" else 1
    target_val = plane.origin_m[coord_idx]
    for n in model.nodes:
        if abs(float(n.xyz[coord_idx]) - target_val) <= tol:
            proj.nodes.append(
                ProjectedNode(
                    id=n.id,
                    uv=plane.project_point(n.xyz),
                    xyz=n.xyz,
                    is_restrained=any(n.restraint),
                    restraint=n.restraint,
                    ghost=False,
                )
            )
    for m in model.members:
        ni = node_map.get(m.i_node)
        nj = node_map.get(m.j_node)
        if ni is None or nj is None:
            continue
        if (
            abs(float(ni.xyz[coord_idx]) - target_val) <= tol
            and abs(float(nj.xyz[coord_idx]) - target_val) <= tol
        ):
            sec = sec_map.get(m.section_id)
            w_m, d_m = _section_footprint_dims(sec)
            proj.members.append(
                ProjectedMember(
                    id=m.id,
                    role=(m.role or "").lower(),
                    i_node=m.i_node,
                    j_node=m.j_node,
                    p1_uv=plane.project_point(ni.xyz),
                    p2_uv=plane.project_point(nj.xyz),
                    section_id=m.section_id,
                    width_m=w_m,
                    depth_m=d_m,
                    ghost=False,
                    is_point_column=False,
                )
            )
    for a in model.areas:
        pts = [node_map[nid].xyz for nid in a.node_ids if nid in node_map]
        if len(pts) >= 3 and all(abs(float(p[coord_idx]) - target_val) <= tol for p in pts):
            proj.areas.append(
                ProjectedArea(
                    id=a.id,
                    area_type=(a.type or "").lower(),
                    polygon_uv=[plane.project_point(p) for p in pts],
                    thickness=float(a.thickness),
                    ghost=False,
                )
            )
    return proj


__all__ = [
    "ProjectedArea",
    "ProjectedMember",
    "ProjectedNode",
    "ProjectedSlabLineLoad",
    "WorkingPlane",
    "WorkingPlaneProjection",
    "build_working_planes",
    "extract_grid_lines",
    "extract_plane_projection",
]
