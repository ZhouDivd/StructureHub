"""VTK cell/point picking resolution and inspector formatting for StructAI viewer."""

from __future__ import annotations

import math
from typing import Any, Literal

from structai.usm import Area, Member, Node, UsmModel
from structai.viewer.state import (
    PickEvent,
    SceneBuildResult,
    extract_story_elevations,
    infer_area_story,
    infer_member_story,
    resolve_default_case,
)


def _safe_story_elevations(model: UsmModel) -> list[tuple[str, float]]:
    """Return story elevations safely even when ``model.results`` is ``None``."""
    if model.results is not None:
        return extract_story_elevations(model)
    if not model.nodes:
        return []
    zs = sorted(float(n.xyz[2]) for n in model.nodes)
    clusters: list[float] = []
    tol = 0.05
    for z in zs:
        if not clusters or abs(z - clusters[-1]) > tol:
            clusters.append(z)
        else:
            clusters[-1] = 0.5 * (clusters[-1] + z)
    if len(clusters) > 1:
        positive = [z for z in clusters if z > clusters[0] + tol]
        return [(f"Story{i}", z) for i, z in enumerate(positive, start=1)]
    return [("Level1", clusters[0])]


def _safe_active_case(model: UsmModel, scene: SceneBuildResult, case_name: str) -> str:
    """Resolve active result case name safely when ``model.results`` may be ``None``."""
    if case_name:
        return case_name
    if scene.case_used:
        return scene.case_used
    if model.results is not None:
        return resolve_default_case(model, "")
    return ""


def _resolve_index_from_datasets(
    datasets: list[tuple[Any, str, Literal["cell", "point"]]],
    cell_or_point_id: int,
) -> int | None:
    """Map a VTK cell/point ID to an element index using dataset index arrays.

    Returns ``None`` if a dataset containing the index array exists and
    ``cell_or_point_id`` is out of bounds. Falls back to ``cell_or_point_id``
    when no dataset carries the mapping array.
    """
    if cell_or_point_id < 0:
        return None

    saw_indexed_dataset = False
    for ds, array_name, attr_kind in datasets:
        if ds is None:
            continue
        data_dict = getattr(ds, "cell_data" if attr_kind == "cell" else "point_data", None)
        if data_dict is None or array_name not in data_dict:
            continue
        saw_indexed_dataset = True
        arr = data_dict[array_name]
        if 0 <= cell_or_point_id < len(arr):
            return int(arr[cell_or_point_id])

    if saw_indexed_dataset:
        return None
    return cell_or_point_id


def _member_length_m(member: Member, node_map: dict[str, Node]) -> float | None:
    ni = node_map.get(member.i_node)
    nj = node_map.get(member.j_node)
    if ni is None or nj is None:
        return None
    dx = float(nj.xyz[0]) - float(ni.xyz[0])
    dy = float(nj.xyz[1]) - float(ni.xyz[1])
    dz = float(nj.xyz[2]) - float(ni.xyz[2])
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _area_polygon_m2(area: Area, node_map: dict[str, Node]) -> float | None:
    pts = [node_map[nid].xyz for nid in area.node_ids if nid in node_map]
    if len(pts) < 3:
        return None
    p0 = pts[0]
    nx = ny = nz = 0.0
    for i in range(1, len(pts) - 1):
        ax = float(pts[i][0]) - float(p0[0])
        ay = float(pts[i][1]) - float(p0[1])
        az = float(pts[i][2]) - float(p0[2])
        bx = float(pts[i + 1][0]) - float(p0[0])
        by = float(pts[i + 1][1]) - float(p0[1])
        bz = float(pts[i + 1][2]) - float(p0[2])
        nx += ay * bz - az * by
        ny += az * bx - ax * bz
        nz += ax * by - ay * bx
    return 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz)


def _match_node_story(node: Node, elevations: list[tuple[str, float]], tol: float = 0.2) -> str:
    best_name = ""
    best_dist = tol
    z = float(node.xyz[2])
    for name, elev in elevations:
        dist = abs(z - elev)
        if dist <= best_dist:
            best_dist = dist
            best_name = name
    return best_name


def _resolve_member_pick(
    model: UsmModel,
    scene: SceneBuildResult,
    cell_id: int,
    world_point: tuple[float, float, float] | None,
    active_case: str,
) -> PickEvent:
    idx = _resolve_index_from_datasets(
        [
            (scene.member_solids, "member_index", "cell"),
            (scene.member_lines, "member_index", "cell"),
            (scene.diagram_mesh, "member_index", "cell"),
        ],
        cell_id,
    )
    if idx is None or not (0 <= idx < len(scene.member_ids_rendered)):
        return PickEvent(object_type="none")

    member_id = scene.member_ids_rendered[idx]
    member = next((m for m in model.members if m.id == member_id), None)
    if member is None:
        return PickEvent(object_type="none")

    node_map = {n.id: n for n in model.nodes}
    section_map = {s.id: s for s in model.sections}
    elevations = _safe_story_elevations(model)

    section = section_map.get(member.section_id)
    material_id = section.material_id if section is not None else ""
    story = infer_member_story(member, node_map, elevations)

    metrics: dict[str, float | str] = {}
    length_m = _member_length_m(member, node_map)
    if length_m is not None:
        metrics["length_m"] = round(length_m, 4)

    if active_case and model.results is not None:
        metrics["case"] = active_case
        mforce = model.results.member_forces.get(active_case, {}).get(member.id)
        if mforce is not None:
            metrics["P_kN"] = round(max((abs(float(v)) for v in mforce.p), default=0.0), 3)
            metrics["V2_kN"] = round(max((abs(float(v)) for v in mforce.v2), default=0.0), 3)
            metrics["M3_kNm"] = round(max((abs(float(v)) for v in mforce.m3), default=0.0), 3)

    return PickEvent(
        object_type="member",
        object_id=member.id,
        source_guid=getattr(member, "source_guid", None),
        label=f"{member.role.capitalize()} {member.id}",
        role=member.role,
        section_id=member.section_id,
        material_id=material_id,
        story=story,
        world_point=world_point,
        metrics=metrics,
    )


def _resolve_area_pick(
    model: UsmModel,
    scene: SceneBuildResult,
    cell_id: int,
    world_point: tuple[float, float, float] | None,
    active_case: str,
) -> PickEvent:
    idx = _resolve_index_from_datasets(
        [(scene.area_surface, "area_index", "cell")],
        cell_id,
    )
    if idx is None or not (0 <= idx < len(scene.area_ids_rendered)):
        return PickEvent(object_type="none")

    area_id = scene.area_ids_rendered[idx]
    area = next((a for a in model.areas if a.id == area_id), None)
    if area is None:
        return PickEvent(object_type="none")

    node_map = {n.id: n for n in model.nodes}
    elevations = _safe_story_elevations(model)
    story = infer_area_story(area, node_map, elevations)

    metrics: dict[str, float | str] = {"thickness_m": round(float(area.thickness), 4)}
    area_m2 = _area_polygon_m2(area, node_map)
    if area_m2 is not None:
        metrics["area_m2"] = round(area_m2, 3)

    if active_case and model.results is not None:
        metrics["case"] = active_case
        case_disp = model.results.node_displacements.get(active_case, {})
        disp_vals = []
        for nid in area.node_ids:
            d = case_disp.get(nid)
            if d is not None:
                disp_vals.append(math.sqrt(d.u1 * d.u1 + d.u2 * d.u2 + d.u3 * d.u3) * 1000.0)
        if disp_vals:
            metrics["max_disp_mm"] = round(max(disp_vals), 3)

    return PickEvent(
        object_type="area",
        object_id=area.id,
        source_guid=getattr(area, "source_guid", None),
        label=f"{area.type.capitalize()} {area.id}",
        role=area.type,
        section_id=area.section_id or "",
        material_id=area.material_id,
        story=story,
        world_point=world_point,
        metrics=metrics,
    )


def _resolve_node_pick(
    model: UsmModel,
    scene: SceneBuildResult,
    point_id: int,
    world_point: tuple[float, float, float] | None,
    active_case: str,
) -> PickEvent:
    idx = _resolve_index_from_datasets(
        [(scene.nodes_cloud, "node_index", "point")],
        point_id,
    )
    if idx is None and scene.nodes_cloud is None and 0 <= int(point_id) < len(scene.node_ids_rendered):
        idx = int(point_id)
    if idx is None or not (0 <= idx < len(scene.node_ids_rendered)):
        return PickEvent(object_type="none")

    node_id = scene.node_ids_rendered[idx]
    node = next((n for n in model.nodes if n.id == node_id), None)
    if node is None:
        return PickEvent(object_type="none")

    elevations = _safe_story_elevations(model)
    story = _match_node_story(node, elevations)
    resolved_point = world_point if world_point is not None else (
        float(node.xyz[0]),
        float(node.xyz[1]),
        float(node.xyz[2]),
    )

    metrics: dict[str, float | str] = {
        "x_m": round(float(node.xyz[0]), 3),
        "y_m": round(float(node.xyz[1]), 3),
        "z_m": round(float(node.xyz[2]), 3),
    }
    if active_case and model.results is not None:
        metrics["case"] = active_case
        disp = model.results.node_displacements.get(active_case, {}).get(node.id)
        if disp is not None:
            u1_mm = float(disp.u1) * 1000.0
            u2_mm = float(disp.u2) * 1000.0
            u3_mm = float(disp.u3) * 1000.0
            disp_mm = math.sqrt(u1_mm * u1_mm + u2_mm * u2_mm + u3_mm * u3_mm)
            metrics["u1_mm"] = round(u1_mm, 3)
            metrics["u2_mm"] = round(u2_mm, 3)
            metrics["u3_mm"] = round(u3_mm, 3)
            metrics["disp_mm"] = round(disp_mm, 3)

    return PickEvent(
        object_type="node",
        object_id=node.id,
        source_guid=getattr(node, "source_guid", None),
        label=f"Node {node.id}",
        role="support" if any(node.restraint) else "joint",
        section_id="",
        material_id="",
        story=story,
        world_point=resolved_point,
        metrics=metrics,
    )


def resolve_pick_from_cell(
    model: UsmModel,
    scene: SceneBuildResult,
    actor_kind: Literal["member", "area", "node"],
    cell_or_point_id: int,
    world_point: tuple[float, float, float] | None = None,
    case_name: str = "",
) -> PickEvent:
    """Resolve a VTK cell/point pick into a structured ``PickEvent``."""
    if cell_or_point_id < 0:
        return PickEvent(object_type="none")

    active_case = _safe_active_case(model, scene, case_name)
    kind = str(actor_kind).lower()
    if kind in ("member", "member_primary", "member_solids", "member_lines", "diagram_mesh"):
        return _resolve_member_pick(model, scene, cell_or_point_id, world_point, active_case)
    if kind in ("area", "area_surface"):
        return _resolve_area_pick(model, scene, cell_or_point_id, world_point, active_case)
    if kind in ("node", "nodes_cloud"):
        return _resolve_node_pick(model, scene, cell_or_point_id, world_point, active_case)
    return PickEvent(object_type="none")


def format_pick_summary(event: PickEvent) -> str:
    """Format a ``PickEvent`` into a concise single-line HUD/inspector summary."""
    if event.object_type == "none" or not event.object_id:
        return "No object selected"

    header_parts = [event.label or f"{event.object_type.capitalize()} {event.object_id}"]
    if event.story:
        header_parts.append(f"@{event.story}")
    if event.section_id:
        header_parts.append(f"[{event.section_id}]")

    metric_parts: list[str] = []
    m = event.metrics
    if "length_m" in m:
        metric_parts.append(f"L={float(m['length_m']):.2f}m")
    if "thickness_m" in m:
        metric_parts.append(f"t={float(m['thickness_m']):.2f}m")
    if "area_m2" in m:
        metric_parts.append(f"A={float(m['area_m2']):.2f}m2")
    if "P_kN" in m:
        metric_parts.append(f"P={float(m['P_kN']):.1f}kN")
    if "V2_kN" in m:
        metric_parts.append(f"V2={float(m['V2_kN']):.1f}kN")
    if "M3_kNm" in m:
        metric_parts.append(f"M3={float(m['M3_kNm']):.1f}kN*m")
    if "disp_mm" in m:
        metric_parts.append(f"disp={float(m['disp_mm']):.2f}mm")
    elif "max_disp_mm" in m:
        metric_parts.append(f"max_disp={float(m['max_disp_mm']):.2f}mm")
    elif event.object_type == "node" and "z_m" in m:
        metric_parts.append(f"xyz=({float(m['x_m']):.2f},{float(m['y_m']):.2f},{float(m['z_m']):.2f})m")

    summary = " ".join(header_parts)
    if metric_parts:
        summary = f"{summary} | {', '.join(metric_parts)}"
    return summary


__all__ = ["format_pick_summary", "resolve_pick_from_cell"]
