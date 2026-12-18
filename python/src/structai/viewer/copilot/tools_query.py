"""Read-only model, results, viewport, validation, and GB code-check Copilot tools."""

from __future__ import annotations

import math
from typing import Any

from structai.viewer.copilot.tools import (
    CopilotHost,
    ToolOutcome,
    ToolRegistry,
    ToolSpec,
    _collect_member_ratios,
    _require_model,
)
from structai.viewer.copilot.tools_query_results import (
    _handle_focus_viewport as _handle_focus_viewport,
)
from structai.viewer.copilot.tools_query_results import (
    _handle_query_results as _handle_query_results,
)
from structai.viewer.copilot.tools_query_results import (
    _handle_run_gb_code_check as _handle_run_gb_code_check,
)
from structai.viewer.copilot.tools_query_results import (
    _handle_select_and_filter_objects as _handle_select_and_filter_objects,
)
from structai.viewer.copilot.tools_query_results import (
    _handle_set_story_view_filter as _handle_set_story_view_filter,
)
from structai.viewer.copilot.tools_query_results import (
    _handle_validate_usm as _handle_validate_usm,
)
from structai.viewer.copilot.tools_query_results import (
    _normalize_roles_arg as _normalize_roles_arg,
)
from structai.viewer.copilot.tools_query_results import (
    register_result_and_view_tools,
)
from structai.viewer.state import (
    available_cases,
    extract_member_groups,
    extract_story_elevations,
    has_story_concept,
)


def _update_bbox_xy(
    bboxes: dict[str, list[float]],
    key: str,
    p_i: tuple[float, float, float],
    p_j: tuple[float, float, float],
) -> None:
    x_lo = min(float(p_i[0]), float(p_j[0]))
    x_hi = max(float(p_i[0]), float(p_j[0]))
    y_lo = min(float(p_i[1]), float(p_j[1]))
    y_hi = max(float(p_i[1]), float(p_j[1]))
    cur = bboxes.get(key)
    if cur is None:
        bboxes[key] = [round(x_lo, 3), round(y_lo, 3), round(x_hi, 3), round(y_hi, 3)]
    else:
        cur[0] = round(min(cur[0], x_lo), 3)
        cur[1] = round(min(cur[1], y_lo), 3)
        cur[2] = round(max(cur[2], x_hi), 3)
        cur[3] = round(max(cur[3], y_hi), 3)


def _handle_get_model_summary(host: CopilotHost, _args: dict[str, Any]) -> ToolOutcome:
    model = _require_model(host)
    node_map = {n.id: n.xyz for n in model.nodes}
    role_counts: dict[str, int] = {}
    section_counts: dict[str, int] = {}
    group_counts: dict[str, int] = {}
    section_bboxes_xy: dict[str, list[float]] = {}
    for m in model.members:
        role_counts[m.role] = role_counts.get(m.role, 0) + 1
        section_counts[m.section_id] = section_counts.get(m.section_id, 0) + 1
        grp_key = m.group or "(none)"
        group_counts[grp_key] = group_counts.get(grp_key, 0) + 1
        p_i = node_map.get(m.i_node)
        p_j = node_map.get(m.j_node)
        if p_i is not None and p_j is not None:
            _update_bbox_xy(section_bboxes_xy, m.section_id, p_i, p_j)

    model_bbox_xyz: list[float] | None = None
    if model.nodes:
        xs = [float(n.xyz[0]) for n in model.nodes]
        ys = [float(n.xyz[1]) for n in model.nodes]
        zs = [float(n.xyz[2]) for n in model.nodes]
        model_bbox_xyz = [
            round(min(xs), 3),
            round(min(ys), 3),
            round(min(zs), 3),
            round(max(xs), 3),
            round(max(ys), 3),
            round(max(zs), 3),
        ]

    has_stories = has_story_concept(model)
    stories = extract_story_elevations(model)
    groups = extract_member_groups(model)
    cases = available_cases(model)
    model_path = host.get_model_path()

    data = {
        "project": model.meta.project,
        "units": model.meta.units,
        "model_path": str(model_path) if model_path is not None else None,
        "has_story_concept": has_stories,
        "model_bbox_xyz": model_bbox_xyz,
        "counts": {
            "nodes": len(model.nodes),
            "members": len(model.members),
            "areas": len(model.areas),
            "materials": len(model.materials),
            "sections": len(model.sections),
            "load_patterns": len(model.load_patterns),
            "combinations": len(model.combinations),
            "point_loads": len(model.loads.point),
            "line_loads": len(model.loads.line),
            "slab_line_loads": len(model.loads.slab_line),
        },
        "roles": role_counts,
        "groups": groups,
        "group_counts": group_counts,
        "sections": [s.id for s in model.sections],
        "section_counts": section_counts,
        "section_bboxes_xy": section_bboxes_xy,
        "stories": [{"name": name, "elevation_m": elev} for name, elev in stories],
        "cases": cases,
        "has_results": model.results is not None,
        "selection": host.get_selection(),
        "display_state": host.get_display_state(),
    }
    story_desc = f"{len(stories)} stories" if has_stories else "spatial structure (no stories)"
    summary = (
        f"Project '{model.meta.project}': {len(model.nodes)} nodes, {len(model.members)} members, "
        f"{len(model.areas)} areas, {story_desc}, results={'yes' if model.results else 'no'}."
    )
    return ToolOutcome(ok=True, summary=summary, data=data)


def _in_range(val: float, rng: Any, tol: float = 0.05) -> bool:
    if not isinstance(rng, (list, tuple)) or len(rng) != 2:
        return True
    lo, hi = float(rng[0]), float(rng[1])
    if lo > hi:
        lo, hi = hi, lo
    return (lo - tol) <= val <= (hi + tol)


def _matches_orientation(
    p_i: tuple[float, float, float],
    p_j: tuple[float, float, float],
    orient: str,
) -> bool:
    dx = float(p_j[0]) - float(p_i[0])
    dy = float(p_j[1]) - float(p_i[1])
    dz = float(p_j[2]) - float(p_i[2])
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length <= 1e-9:
        return False
    ux, uy, uz = abs(dx) / length, abs(dy) / length, abs(dz) / length
    if orient == "vertical":
        return uz >= 0.85
    if orient == "horizontal":
        return uz < 0.2
    if orient == "x":
        return uz < 0.2 and ux >= 0.85
    if orient == "y":
        return uz < 0.2 and uy >= 0.85
    if orient == "inclined":
        return 0.2 <= uz < 0.85
    return True


def _handle_query_members(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    model = _require_model(host)
    node_map = {n.id: n.xyz for n in model.nodes}
    ratios = _collect_member_ratios(model, host.get_last_code_report())

    group_f = str(args["group"]).strip().lower() if args.get("group") else None
    role_f = str(args["role"]).strip().lower() if args.get("role") else None
    sec_f = str(args["section_id"]).strip().lower() if args.get("section_id") else None
    sec_sub = str(args["section_contains"]).strip().lower() if args.get("section_contains") else None
    orient_f = str(args["orientation"]).strip().lower() if args.get("orientation") else None
    x_rng = args.get("x_range")
    y_rng = args.get("y_range")
    z_rng = args.get("z_range")
    id_set = {str(x) for x in args["member_ids"]} if args.get("member_ids") else None
    min_ratio = float(args["min_ratio"]) if args.get("min_ratio") is not None else None
    case_name = str(args["case_name"]).strip() if args.get("case_name") else None
    limit = max(1, min(200, int(args.get("limit", 30))))

    force_case = case_name
    if force_case is None and model.results is not None and model.results.member_forces:
        force_case = next(iter(model.results.member_forces.keys()))

    case_forces = (
        model.results.member_forces.get(force_case, {})
        if (model.results is not None and force_case)
        else {}
    )

    matched: list[dict[str, Any]] = []
    matched_ids: list[str] = []
    section_counts: dict[str, int] = {}
    group_counts: dict[str, int] = {}
    bbox_xy: list[float] | None = None

    for m in model.members:
        if id_set is not None and m.id not in id_set:
            continue
        if role_f is not None and m.role.lower() != role_f:
            continue
        if sec_f is not None and m.section_id.lower() != sec_f:
            continue
        if sec_sub is not None and sec_sub not in m.section_id.lower():
            continue
        if group_f is not None and (m.group or "").strip().lower() != group_f:
            continue

        p_i = node_map.get(m.i_node)
        p_j = node_map.get(m.j_node)
        if orient_f is not None:
            if p_i is None or p_j is None or not _matches_orientation(p_i, p_j, orient_f):
                continue
        if x_rng is not None or y_rng is not None or z_rng is not None:
            if p_i is None or p_j is None:
                continue
            mx = 0.5 * (float(p_i[0]) + float(p_j[0]))
            my = 0.5 * (float(p_i[1]) + float(p_j[1]))
            mz = 0.5 * (float(p_i[2]) + float(p_j[2]))
            if not (_in_range(mx, x_rng) and _in_range(my, y_rng) and _in_range(mz, z_rng)):
                continue

        ratio_info = ratios.get(m.id)
        if min_ratio is not None:
            if ratio_info is None or ratio_info[0] < min_ratio:
                continue

        length_m = round(math.dist(p_i, p_j), 4) if (p_i is not None and p_j is not None) else None
        mid_xyz = (
            [
                round(0.5 * (float(p_i[0]) + float(p_j[0])), 3),
                round(0.5 * (float(p_i[1]) + float(p_j[1])), 3),
                round(0.5 * (float(p_i[2]) + float(p_j[2])), 3),
            ]
            if (p_i is not None and p_j is not None)
            else None
        )
        if p_i is not None and p_j is not None:
            x_lo = min(float(p_i[0]), float(p_j[0]))
            x_hi = max(float(p_i[0]), float(p_j[0]))
            y_lo = min(float(p_i[1]), float(p_j[1]))
            y_hi = max(float(p_i[1]), float(p_j[1]))
            if bbox_xy is None:
                bbox_xy = [round(x_lo, 3), round(y_lo, 3), round(x_hi, 3), round(y_hi, 3)]
            else:
                bbox_xy[0] = round(min(bbox_xy[0], x_lo), 3)
                bbox_xy[1] = round(min(bbox_xy[1], y_lo), 3)
                bbox_xy[2] = round(max(bbox_xy[2], x_hi), 3)
                bbox_xy[3] = round(max(bbox_xy[3], y_hi), 3)

        matched_ids.append(m.id)
        section_counts[m.section_id] = section_counts.get(m.section_id, 0) + 1
        grp_k = m.group or "(none)"
        group_counts[grp_k] = group_counts.get(grp_k, 0) + 1

        entry: dict[str, Any] = {
            "id": m.id,
            "role": m.role,
            "section_id": m.section_id,
            "i_node": m.i_node,
            "j_node": m.j_node,
            "group": m.group,
            "length_m": length_m,
            "mid_xyz": mid_xyz,
        }
        if ratio_info is not None:
            entry["ratio"] = round(ratio_info[0], 4)
            entry["ratio_case"] = ratio_info[1]
            if ratio_info[2]:
                entry["status"] = ratio_info[2]

        mf = case_forces.get(m.id)
        if mf is not None:
            entry["case_name"] = force_case
            entry["max_abs_p_kn"] = round(max((abs(v) for v in mf.p), default=0.0), 3)
            entry["max_abs_v2_kn"] = round(max((abs(v) for v in mf.v2), default=0.0), 3)
            entry["max_abs_m3_knm"] = round(max((abs(v) for v in mf.m3), default=0.0), 3)

        matched.append(entry)

    shown = matched[:limit]
    chips: list[dict[str, Any]] = []
    if shown:
        chips.append(
            {
                "type": "focus_members",
                "label": f"高亮匹配的 {len(matched)} 个构件",
                "member_ids": matched_ids[:200],
            }
        )

    return ToolOutcome(
        ok=True,
        summary=f"Matched {len(matched)} member(s) (showing {len(shown)}).",
        data={
            "total_matched": len(matched),
            "bbox_xy": bbox_xy,
            "section_counts": section_counts,
            "group_counts": group_counts,
            "matched_ids": matched_ids[:500],
            "matched_ids_truncated": len(matched_ids) > 500,
            "members": shown,
        },
        action_chips=chips,
    )


def register_query_tools(reg: ToolRegistry) -> None:
    """Register the 8 read-only query, selection, filter, and code-check tools."""
    reg.register(
        ToolSpec(
            name="get_model_summary",
            description=(
                "Return overall structural model counts, stories, sections, cases, "
                "selection, and display state."
            ),
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            risk_level="read",
            handler=_handle_get_model_summary,
        )
    )
    reg.register(
        ToolSpec(
            name="query_members",
            description=(
                "Query structural members filtered by group, role, section_id, section_contains, "
                "orientation (x/y/vertical/horizontal/inclined), XY/Z bounding ranges, "
                "member_ids, or minimum code ratio. Also returns bbox_xy, section_counts, and matched_ids."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "group": {"type": "string"},
                    "role": {"type": "string", "enum": ["column", "beam", "brace", "truss", "other"]},
                    "section_id": {"type": "string"},
                    "section_contains": {"type": "string"},
                    "orientation": {
                        "type": "string",
                        "enum": ["x", "y", "vertical", "horizontal", "inclined"],
                    },
                    "x_range": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                    "y_range": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                    "z_range": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                    "member_ids": {"type": "array", "items": {"type": "string"}},
                    "min_ratio": {"type": "number"},
                    "case_name": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 200},
                },
            },
            risk_level="read",
            handler=_handle_query_members,
        )
    )
    register_result_and_view_tools(reg)


__all__ = [
    "_handle_focus_viewport",
    "_handle_get_model_summary",
    "_handle_query_members",
    "_handle_query_results",
    "_handle_run_gb_code_check",
    "_handle_select_and_filter_objects",
    "_handle_set_story_view_filter",
    "_handle_validate_usm",
    "register_query_tools",
]
