"""Walkthrough physics, open-bay spawn selection, minimap, and metadata builder."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from structai.export.glb_io import usm_point_to_yup, usm_to_yup_points
from structai.usm import Area, Material, Member, Node, Section, UsmModel, compute_csi_axes, parse_section
from structai.viewer.diagrams import compute_rc_member_rebar_cm2
from structai.viewer.state import (
    GOVERNING_CASE_KEY,
    compute_model_bounds,
    extract_grid_axes,
    extract_story_elevations,
    infer_area_story,
    infer_member_story,
)

_EYE_HEIGHT_M = 1.65


def _member_section_dims(
    member: Member,
    section_map: dict[str, Section],
) -> tuple[float, float, float, float]:
    """Return ``(h_i, b_i, h_j, b_j)`` in meters for ``member``."""
    sec = section_map.get(member.section_id)
    if sec is None:
        try:
            sec = parse_section(member.section_id, "DEFAULT")
        except ValueError:
            return (0.35, 0.35, 0.35, 0.35)

    dims = sec.dims
    shape = (sec.shape or "").strip().lower()
    if shape == "tapered":
        h_i = max(float(dims.get("h_i", dims.get("h", 0.35))), 0.02)
        h_j = max(float(dims.get("h_j", h_i)), 0.02)
        b_i = max(float(dims.get("bf_i", dims.get("b_i", dims.get("bf", dims.get("b", 0.25))))), 0.02)
        b_j = max(float(dims.get("bf_j", dims.get("b_j", b_i))), 0.02)
        return (h_i, b_i, h_j, b_j)
    if shape in ("pipe", "circle", "chs", "round", "rod", "tube"):
        od = max(float(dims.get("od", dims.get("d", 0.35))), 0.02)
        return (od, od, od, od)
    if shape == "i_section":
        h = max(float(dims.get("h", 0.35)), 0.02)
        b = max(float(dims.get("bf", dims.get("b", 0.25))), 0.02)
        return (h, b, h, b)
    h = max(float(dims.get("h", dims.get("t3", 0.35))), 0.02)
    b = max(float(dims.get("b", dims.get("t2", 0.35))), 0.02)
    return (h, b, h, b)


def _column_aabb_yup(
    member: Member,
    node_map: dict[str, Node],
    section_map: dict[str, Section],
) -> list[float] | None:
    ni = node_map.get(member.i_node)
    nj = node_map.get(member.j_node)
    if ni is None or nj is None:
        return None

    p_i = np.asarray(ni.xyz, dtype=np.float64)
    p_j = np.asarray(nj.xyz, dtype=np.float64)
    axes = member.local_axes
    if axes is None:
        axes = compute_csi_axes(p_i, p_j, member.beta)
    e1 = np.asarray(axes.e1, dtype=np.float64)
    e2 = np.asarray(axes.e2, dtype=np.float64)
    e3 = np.asarray(axes.e3, dtype=np.float64)

    h_i, b_i, h_j, b_j = _member_section_dims(member, section_map)
    cp = int(getattr(member, "cardinal_point", 10))
    off = getattr(member, "offset_local", (0.0, 0.0, 0.0))
    cp_e2 = 0.5 if cp in (1, 2, 3) else (-0.5 if cp in (7, 8, 9) else 0.0)
    cp_e3 = 0.5 if cp in (1, 4, 7) else (-0.5 if cp in (3, 6, 9) else 0.0)

    p_i = p_i + off[0] * e1 + (off[1] + cp_e2 * h_i) * e2 + (off[2] + cp_e3 * b_i) * e3
    p_j = p_j + off[0] * e1 + (off[1] + cp_e2 * h_j) * e2 + (off[2] + cp_e3 * b_j) * e3

    hhi, hbi = 0.5 * h_i * e2, 0.5 * b_i * e3
    hhj, hbj = 0.5 * h_j * e2, 0.5 * b_j * e3
    corners_usm = np.array(
        [
            p_i - hhi - hbi,
            p_i + hhi - hbi,
            p_i + hhi + hbi,
            p_i - hhi + hbi,
            p_j - hhj - hbj,
            p_j + hhj - hbj,
            p_j + hhj + hbj,
            p_j - hhj + hbj,
        ],
        dtype=np.float64,
    )
    corners_yup = usm_to_yup_points(corners_usm, dtype=np.float64)
    mn = np.min(corners_yup, axis=0)
    mx = np.max(corners_yup, axis=0)
    return [
        round(float(mn[0]), 4),
        round(float(mx[0]), 4),
        round(float(mn[1]), 4),
        round(float(mx[1]), 4),
        round(float(mn[2]), 4),
        round(float(mx[2]), 4),
    ]


def _wall_aabb_yup(
    area: Area,
    node_map: dict[str, Node],
) -> list[float] | None:
    if len(area.node_ids) < 3 or any(nid not in node_map for nid in area.node_ids):
        return None
    pts = np.asarray([node_map[nid].xyz for nid in area.node_ids], dtype=np.float64)
    thickness = max(float(getattr(area, "thickness", 0.0) or 0.0), 0.02)

    rel = pts - pts[0]
    nxt = np.roll(rel, -1, axis=0)
    normal = np.sum(np.cross(rel, nxt), axis=0)
    norm_len = float(np.linalg.norm(normal))
    if norm_len > 1e-9:
        n_hat = normal / norm_len
        all_pts = np.vstack((pts + 0.5 * thickness * n_hat, pts - 0.5 * thickness * n_hat))
    else:
        all_pts = pts

    yup = usm_to_yup_points(all_pts, dtype=np.float64)
    mn = np.min(yup, axis=0)
    mx = np.max(yup, axis=0)
    return [
        round(float(mn[0]), 4),
        round(float(mx[0]), 4),
        round(float(mn[1]), 4),
        round(float(mx[1]), 4),
        round(float(mn[2]), 4),
        round(float(mx[2]), 4),
    ]


def _dist_point_to_aabb_2d(px: float, py: float, x0: float, x1: float, y0: float, y1: float) -> float:
    dx = max(x0 - px, 0.0, px - x1)
    dy = max(y0 - py, 0.0, py - y1)
    return math.hypot(dx, dy)


def _choose_open_bay_spawn(
    z_m: float,
    xs: list[float],
    ys: list[float],
    model_bounds: tuple[float, float, float, float, float, float],
    colliders_yup: list[list[float]],
    slab_boxes_usm: list[tuple[float, float, float, float, float]],
) -> list[float]:
    """Select a spawn point ``[x, z_m + 1.65, -y]`` inside an open bay clear of columns/walls."""
    xmin, xmax, ymin, ymax, _, _ = model_bounds
    cx_mid = 0.5 * (xmin + xmax)
    cy_mid = 0.5 * (ymin + ymax)
    span_xy = max(math.hypot(xmax - xmin, ymax - ymin), 1.0)

    # Convert active Y-up colliders overlapping [z_m + 0.05, z_m + 2.1] back to USM XY boxes.
    active_obs_usm: list[tuple[float, float, float, float]] = []
    for c_x0, c_x1, c_y0, c_y1, c_z0, c_z1 in colliders_yup:
        if c_y1 >= z_m + 0.05 and c_y0 <= z_m + 2.1:
            active_obs_usm.append((c_x0, c_x1, -c_z1, -c_z0))

    level_slabs = [
        (sx0, sx1, sy0, sy1)
        for sx0, sx1, sy0, sy1, sz in slab_boxes_usm
        if abs(sz - z_m) <= 0.25
    ]

    candidates: list[tuple[float, float]] = []
    # Bay centers from grid axes
    for i in range(len(xs) - 1):
        if xs[i + 1] - xs[i] > 0.5:
            mx = 0.5 * (xs[i] + xs[i + 1])
            for j in range(len(ys) - 1):
                if ys[j + 1] - ys[j] > 0.5:
                    candidates.append((mx, 0.5 * (ys[j] + ys[j + 1])))

    # Slab centroids at this level
    for sx0, sx1, sy0, sy1 in level_slabs:
        candidates.append((0.5 * (sx0 + sx1), 0.5 * (sy0 + sy1)))

    # Fallbacks around plan center
    candidates.append((cx_mid, cy_mid))
    for ox, oy in ((1.5, 1.5), (-1.5, 1.5), (1.5, -1.5), (-1.5, -1.5), (0.0, 2.0), (2.0, 0.0)):
        candidates.append((cx_mid + ox, cy_mid + oy))

    best_xy = (cx_mid, cy_mid)
    best_score = -math.inf
    for px, py in candidates:
        if active_obs_usm:
            clearance = min(
                _dist_point_to_aabb_2d(px, py, ox0, ox1, oy0, oy1)
                for ox0, ox1, oy0, oy1 in active_obs_usm
            )
        else:
            clearance = 3.0
        on_slab = any(sx0 <= px <= sx1 and sy0 <= py <= sy1 for sx0, sx1, sy0, sy1 in level_slabs)
        dist_center = math.hypot(px - cx_mid, py - cy_mid) / span_xy
        in_plan = (xmin - 0.1) <= px <= (xmax + 0.1) and (ymin - 0.1) <= py <= (ymax + 0.1)

        score = (
            min(clearance, 3.0) * 2.0
            + (1.2 if on_slab else 0.0)
            + (0.5 if in_plan else -2.0)
            - 0.35 * dist_center
        )
        if score > best_score:
            best_score = score
            best_xy = (px, py)

    return [
        round(float(best_xy[0]), 4),
        round(float(z_m + _EYE_HEIGHT_M), 4),
        round(float(-best_xy[1]), 4),
    ]


def _wall_plan_segment_usm(area: Area, node_map: dict[str, Node]) -> list[float] | None:
    pts = [node_map[nid].xyz for nid in area.node_ids if nid in node_map]
    if len(pts) < 2:
        return None
    best_pair = (pts[0], pts[1])
    best_d2 = -1.0
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            dx = float(pts[j][0]) - float(pts[i][0])
            dy = float(pts[j][1]) - float(pts[i][1])
            d2 = dx * dx + dy * dy
            if d2 > best_d2:
                best_d2 = d2
                best_pair = (pts[i], pts[j])
    if best_d2 < 1e-6:
        return None
    p0, p1 = best_pair
    return [
        round(float(p0[0]), 4),
        round(float(p0[1]), 4),
        round(float(p1[0]), 4),
        round(float(p1[1]), 4),
    ]


def build_walkthrough_payload(
    model: UsmModel,
    *,
    case_name: str = GOVERNING_CASE_KEY,
    detail_level: str = "auto",
) -> tuple[bytes, dict[str, Any]]:
    """Build in-memory GLB bytes and JSON-serializable walkthrough metadata for ``model``."""
    from structai.export.export_glb import _build_glb_data

    glb_bytes, stats, ctx = _build_glb_data(
        model,
        include_slabs=True,
        include_walls=True,
        include_dc_colors=True,
        case_name=case_name,
        detail_level=detail_level,
    )

    node_map: dict[str, Node] = ctx["node_map"]
    section_map: dict[str, Section] = ctx["section_map"]
    material_map: dict[str, Material] = ctx["material_map"]
    dc_arr: np.ndarray = ctx["dc_arr"]
    steel_arr: np.ndarray = ctx["steel_arr"]
    bounds_yup: dict[str, list[float]] = ctx["bounds_yup"]
    has_results = model.results is not None

    model_bounds = compute_model_bounds(model)
    xmin, xmax, ymin, ymax, zmin, _ = model_bounds

    # Slab floors in glTF Y-up: [x0, x1, z0, z1, y_top]
    slab_floors: list[list[float]] = []
    slab_boxes_usm: list[tuple[float, float, float, float, float]] = []
    colliders: list[list[float]] = []

    for area in model.areas:
        if len(area.node_ids) < 3 or any(nid not in node_map for nid in area.node_ids):
            continue
        atype = (area.type or "").strip().lower()
        if atype == "wall":
            aabb = _wall_aabb_yup(area, node_map)
            if aabb is not None:
                colliders.append(aabb)
        else:
            pts = np.asarray([node_map[nid].xyz for nid in area.node_ids], dtype=np.float64)
            sx0, sx1 = float(np.min(pts[:, 0])), float(np.max(pts[:, 0]))
            sy0, sy1 = float(np.min(pts[:, 1])), float(np.max(pts[:, 1]))
            sz_top = float(np.max(pts[:, 2]))
            slab_boxes_usm.append((sx0, sx1, sy0, sy1, sz_top))
            slab_floors.append(
                [
                    round(sx0, 4),
                    round(sx1, 4),
                    round(-sy1, 4),
                    round(-sy0, 4),
                    round(sz_top, 4),
                ]
            )

    for mem in model.members:
        if (mem.role or "").strip().lower() == "column":
            aabb = _column_aabb_yup(mem, node_map, section_map)
            if aabb is not None:
                colliders.append(aabb)

    # Stories & open-bay spawn points
    raw_stories = extract_story_elevations(model)
    story_elevations: list[tuple[str, float]] = list(raw_stories)
    if not story_elevations:
        story_elevations = [("Ground", float(zmin))]
    elif story_elevations[0][1] - float(zmin) > 0.5:
        story_elevations = [("Ground", float(zmin)), *story_elevations]

    xs, ys = extract_grid_axes(model)
    stories_payload: list[dict[str, Any]] = []
    for st_name, st_z in story_elevations:
        spawn_yup = _choose_open_bay_spawn(
            st_z, xs, ys, model_bounds, colliders, slab_boxes_usm
        )
        stories_payload.append(
            {
                "name": st_name,
                "z_m": round(float(st_z), 4),
                "spawn_yup": spawn_yup,
            }
        )

    # Entities metadata + inspection target candidates
    entities: dict[str, dict[str, Any]] = {}
    target_candidates: list[tuple[tuple[int, float], str, dict[str, Any]]] = []
    member_story_by_id: dict[str, str] = {}

    for idx, mem in enumerate(model.members):
        sec = section_map.get(mem.section_id)
        mat_id = sec.material_id if sec is not None else ""
        story = infer_member_story(mem, node_map, raw_stories)
        if not story and story_elevations:
            story = infer_member_story(mem, node_map, story_elevations)
        member_story_by_id[mem.id] = story

        is_st = bool(steel_arr[idx])
        dc_val: float | None = round(float(dc_arr[idx]), 4) if (is_st and has_results) else None

        rebar_label: str | None = None
        rc_info: dict[str, float | str] | None = None
        if not is_st and has_results:
            rc_info = compute_rc_member_rebar_cm2(
                model,
                mem,
                case_name,
                section_map=section_map,
                material_map=material_map,
            )
            if rc_info is not None and rc_info.get("label"):
                rebar_label = str(rc_info["label"])

        entity_key = f"member:{mem.id}"
        entities[entity_key] = {
            "id": mem.id,
            "role": mem.role,
            "section": mem.section_id,
            "material": mat_id,
            "story": story,
            "dc": dc_val,
            "rebar_label": rebar_label,
        }

        ni = node_map.get(mem.i_node)
        nj = node_map.get(mem.j_node)
        if ni is not None and nj is not None:
            p_i = np.asarray(ni.xyz, dtype=np.float64)
            p_j = np.asarray(nj.xyz, dtype=np.float64)
            mid_usm = 0.5 * (p_i + p_j)
            pos_yup = [round(v, 4) for v in usm_point_to_yup(mid_usm)]
            length = float(np.linalg.norm(p_j - p_i))
            h_i, b_i, h_j, b_j = _member_section_dims(mem, section_map)
            heaviness = 0.25 * (h_i + h_j) * (b_i + b_j) * max(length, 0.1)
            role_w = {"column": 1.35, "beam": 1.15, "brace": 1.0}.get(mem.role.lower(), 0.85)
            weighted_heaviness = heaviness * role_w

            label = f"{mem.id} ({mem.section_id})"
            if dc_val is not None and dc_val > 0.85:
                sort_key = (3, dc_val)
                score = dc_val
                reason = f"Steel D/C = {dc_val:.2f} (> 0.85)"
            elif dc_val is not None and dc_val > 0.0:
                sort_key = (2, dc_val)
                score = dc_val
                reason = f"Steel D/C = {dc_val:.2f}"
            elif rc_info is not None and has_results:
                if rc_info.get("kind") == "column":
                    metric = max(float(rc_info.get("uc", 0.0)), float(rc_info.get("pmm_ratio", 0.0)))
                else:
                    metric = (
                        max(float(rc_info.get("as_top_cm2", 0.0)), float(rc_info.get("as_bot_cm2", 0.0)))
                        / 50.0
                    )
                sort_key = (1, metric)
                score = round(metric, 4)
                reason = f"RC {mem.role} ({rc_info['label']})"
            else:
                sort_key = (0, weighted_heaviness)
                score = round(weighted_heaviness, 4)
                reason = f"Key {mem.role} ({mem.section_id})"

            target_candidates.append(
                (
                    sort_key,
                    entity_key,
                    {
                        "entity_key": entity_key,
                        "label": label,
                        "pos_yup": pos_yup,
                        "reason": reason,
                        "score": score,
                    },
                )
            )

    for area in model.areas:
        story = infer_area_story(area, node_map, raw_stories)
        if not story and story_elevations:
            story = infer_area_story(area, node_map, story_elevations)
        thick_mm = round(float(area.thickness) * 1000.0, 1)
        sec_label = area.section_id or f"{area.type.upper()}_{int(round(thick_mm))}"
        entity_key = f"area:{area.id}"
        entities[entity_key] = {
            "id": area.id,
            "role": area.type,
            "section": sec_label,
            "thickness_mm": thick_mm,
            "story": story,
        }

    # If model has no members, fall back to areas for inspection targets.
    if not target_candidates and model.areas:
        for area in model.areas:
            pts = [node_map[nid].xyz for nid in area.node_ids if nid in node_map]
            if len(pts) < 3:
                continue
            arr = np.asarray(pts, dtype=np.float64)
            centroid = np.mean(arr, axis=0)
            span = float(np.linalg.norm(np.max(arr, axis=0) - np.min(arr, axis=0)))
            entity_key = f"area:{area.id}"
            target_candidates.append(
                (
                    (0, span),
                    entity_key,
                    {
                        "entity_key": entity_key,
                        "label": f"{area.id} ({area.type})",
                        "pos_yup": [round(v, 4) for v in usm_point_to_yup(centroid)],
                        "reason": f"{area.type.title()} t={round(area.thickness * 1000.0, 0):.0f}mm",
                        "score": round(span, 4),
                    },
                )
            )

    target_candidates.sort(key=lambda item: (-item[0][0], -item[0][1], item[1]))
    inspection_targets = [entry for _, _, entry in target_candidates[:12]]

    # Minimap per story in USM plan XY
    plan_bounds = [
        round(float(xmin), 4),
        round(float(xmax), 4),
        round(float(ymin), 4),
        round(float(ymax), 4),
    ]
    minimap_stories: dict[str, dict[str, Any]] = {}
    for st_name, st_z in story_elevations:
        lines: list[list[float]] = []
        cols: list[list[float]] = []
        seen_cols: set[tuple[float, float]] = set()

        for mem in model.members:
            ni = node_map.get(mem.i_node)
            nj = node_map.get(mem.j_node)
            if ni is None or nj is None:
                continue
            zi, zj = float(ni.xyz[2]), float(nj.xyz[2])
            z_lo, z_hi = (zi, zj) if zi <= zj else (zj, zi)

            if (mem.role or "").strip().lower() == "column":
                if (z_lo - 0.25) <= st_z <= (z_hi + 0.25):
                    cx = round(0.5 * (float(ni.xyz[0]) + float(nj.xyz[0])), 3)
                    cy = round(0.5 * (float(ni.xyz[1]) + float(nj.xyz[1])), 3)
                    key = (cx, cy)
                    if key not in seen_cols:
                        seen_cols.add(key)
                        cols.append([cx, cy])
            else:
                mem_st = member_story_by_id.get(mem.id, "")
                if mem_st == st_name or abs(z_hi - st_z) <= 0.25 or (
                    z_lo <= st_z + 0.25 and z_hi >= st_z - 0.25
                ):
                    lines.append(
                        [
                            round(float(ni.xyz[0]), 4),
                            round(float(ni.xyz[1]), 4),
                            round(float(nj.xyz[0]), 4),
                            round(float(nj.xyz[1]), 4),
                        ]
                    )

        for area in model.areas:
            if (area.type or "").strip().lower() != "wall":
                continue
            zs = [float(node_map[nid].xyz[2]) for nid in area.node_ids if nid in node_map]
            if not zs:
                continue
            if (min(zs) - 0.25) <= st_z <= (max(zs) + 0.25):
                seg = _wall_plan_segment_usm(area, node_map)
                if seg is not None:
                    lines.append(seg)

        minimap_stories[st_name] = {
            "lines": lines,
            "cols": cols,
            "bounds": plan_bounds,
        }

    # Walkthrough tri_ranges use compact entity_key ("member:<id>" | "area:<id>")
    walkthrough_tri_ranges: dict[str, list[list[Any]]] = {
        node_name: [[start, count, f"{etype}:{eid}"] for start, count, etype, eid in ranges]
        for node_name, ranges in stats["tri_ranges"].items()
    }

    metadata: dict[str, Any] = {
        "project": model.meta.project,
        "bounds_yup": bounds_yup,
        "has_results": has_results,
        "stories": stories_payload,
        "slab_floors": slab_floors,
        "colliders": colliders,
        "minimap": {"stories": minimap_stories},
        "entities": entities,
        "tri_ranges": walkthrough_tri_ranges,
        "inspection_targets": inspection_targets,
    }
    return glb_bytes, metadata


__all__ = ["build_walkthrough_payload"]
