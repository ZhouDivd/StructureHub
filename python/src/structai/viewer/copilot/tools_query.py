"""Read-only model, results, viewport, validation, and GB code-check Copilot tools."""

from __future__ import annotations

import math
from typing import Any

from structai.codes import CheckStatus, run_code_checks
from structai.usm import validate_usm
from structai.viewer.copilot.tools import (
    CopilotHost,
    ToolOutcome,
    ToolRegistry,
    ToolSpec,
    _area_section_label,
    _collect_member_ratios,
    _require_model,
)
from structai.viewer.state import (
    available_cases,
    extract_member_groups,
    extract_story_elevations,
    has_story_concept,
    infer_area_story,
    infer_member_story,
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


def _handle_query_results(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    model = _require_model(host)
    report = host.get_last_code_report()
    kind = str(args.get("kind", "all")).strip().lower()
    case_req = str(args["case_name"]).strip() if args.get("case_name") else None
    top_k = max(1, min(100, int(args.get("top_k", 10))))

    if model.results is None and report is None:
        return ToolOutcome(
            ok=True,
            summary="No analysis or code-check results are available on the current model.",
            data={"has_results": False},
        )

    data: dict[str, Any] = {"has_results": model.results is not None}
    focus_ids: list[str] = []

    if model.results is not None:
        res = model.results
        if kind in ("all", "modal") and res.modal:
            data["modal"] = [
                {
                    "mode": m.mode,
                    "period_s": round(m.period_s, 4),
                    "frequency_hz": round(m.frequency_hz, 4),
                }
                for m in res.modal[:top_k]
            ]

        if kind in ("all", "reactions") and res.base_reactions:
            rx_cases = (
                [case_req]
                if (case_req and case_req in res.base_reactions)
                else list(res.base_reactions.keys())
            )
            data["reactions"] = {
                cname: res.base_reactions[cname].model_dump() for cname in rx_cases[:top_k]
            }

        if kind in ("all", "deflection") and res.node_displacements:
            disp_cases = (
                [case_req]
                if (case_req and case_req in res.node_displacements)
                else list(res.node_displacements.keys())
            )
            disp_rows: list[dict[str, Any]] = []
            for cname in disp_cases:
                for nid, d in res.node_displacements[cname].items():
                    mag_mm = math.sqrt(d.u1**2 + d.u2**2 + d.u3**2) * 1000.0
                    disp_rows.append(
                        {
                            "case_name": cname,
                            "node_id": nid,
                            "disp_mm": round(mag_mm, 3),
                            "u1_mm": round(d.u1 * 1000.0, 3),
                            "u2_mm": round(d.u2 * 1000.0, 3),
                            "u3_mm": round(d.u3 * 1000.0, 3),
                        }
                    )
            disp_rows.sort(key=lambda r: r["disp_mm"], reverse=True)
            data["deflection"] = disp_rows[:top_k]

        if kind in ("all", "forces") and res.member_forces:
            f_cases = (
                [case_req]
                if (case_req and case_req in res.member_forces)
                else list(res.member_forces.keys())
            )
            force_rows: list[dict[str, Any]] = []
            for cname in f_cases:
                for mid, mf in res.member_forces[cname].items():
                    max_p = max((abs(v) for v in mf.p), default=0.0)
                    max_v2 = max((abs(v) for v in mf.v2), default=0.0)
                    max_m3 = max((abs(v) for v in mf.m3), default=0.0)
                    force_rows.append(
                        {
                            "case_name": cname,
                            "member_id": mid,
                            "max_abs_p_kn": round(max_p, 3),
                            "max_abs_v2_kn": round(max_v2, 3),
                            "max_abs_m3_knm": round(max_m3, 3),
                        }
                    )
            force_rows.sort(key=lambda r: (r["max_abs_m3_knm"], r["max_abs_p_kn"]), reverse=True)
            top_forces = force_rows[:top_k]
            data["forces"] = top_forces
            focus_ids.extend(r["member_id"] for r in top_forces[:5])

    if kind in ("all", "ratios"):
        ratios = _collect_member_ratios(model, report)
        ratio_rows = [
            {
                "member_id": mid,
                "ratio": round(val[0], 4),
                "case_name": val[1],
                "status": val[2],
            }
            for mid, val in ratios.items()
        ]
        ratio_rows.sort(key=lambda r: r["ratio"], reverse=True)
        top_ratios = ratio_rows[:top_k]
        if top_ratios:
            data["ratios"] = top_ratios
            if not focus_ids:
                focus_ids.extend(r["member_id"] for r in top_ratios[:5])

    chips: list[dict[str, Any]] = []
    dedup_focus = list(dict.fromkeys(focus_ids))
    if dedup_focus:
        chips.append(
            {
                "type": "focus_members",
                "label": "高亮最不利构件",
                "member_ids": dedup_focus,
            }
        )

    sections_present = [
        k for k in ("modal", "reactions", "deflection", "forces", "ratios") if k in data
    ]
    return ToolOutcome(
        ok=True,
        summary=f"Queried analysis results ({', '.join(sections_present) or 'empty'}).",
        data=data,
        action_chips=chips,
    )


def _handle_focus_viewport(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    _require_model(host)
    mode = str(args["mode"]) if args.get("mode") is not None else None
    case_name = str(args["case_name"]) if args.get("case_name") is not None else None
    component = str(args["component"]) if args.get("component") is not None else None
    member_ids = [str(x) for x in args["member_ids"]] if args.get("member_ids") else None
    node_ids = [str(x) for x in args["node_ids"]] if args.get("node_ids") else None
    isolate = bool(args.get("isolate", False))

    host.apply_viewport_focus(
        mode=mode,
        case_name=case_name,
        component=component,
        member_ids=member_ids,
        node_ids=node_ids,
        isolate=isolate,
    )
    return ToolOutcome(
        ok=True,
        summary="Updated 3D viewport focus.",
        data={
            "mode": mode,
            "case_name": case_name,
            "component": component,
            "member_ids": member_ids or [],
            "node_ids": node_ids or [],
            "isolate": isolate,
        },
    )


def _handle_validate_usm(host: CopilotHost, _args: dict[str, Any]) -> ToolOutcome:
    model = _require_model(host)
    issues = validate_usm(model)
    valid = len(issues) == 0
    summary = (
        "USM validation passed (0 issues)."
        if valid
        else f"USM validation found {len(issues)} issue(s)."
    )
    return ToolOutcome(
        ok=True,
        summary=summary,
        data={"valid": valid, "issue_count": len(issues), "issues": issues},
    )


def _handle_run_gb_code_check(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    model = _require_model(host)
    seismic_grade = int(args.get("seismic_grade", 3))
    cases = [str(c) for c in args["cases"]] if args.get("cases") else None
    report = run_code_checks(model, seismic_grade=seismic_grade, cases=cases)
    host.set_last_code_report(report)

    all_checks = list(report.steel_checks) + list(report.rc_checks)
    flagged = [
        c.member_id
        for c in sorted(all_checks, key=lambda x: x.governing_ratio, reverse=True)
        if c.status in (CheckStatus.FAIL, CheckStatus.WARN)
    ]
    if not flagged and all_checks:
        flagged = [
            c.member_id
            for c in sorted(all_checks, key=lambda x: x.governing_ratio, reverse=True)[:5]
        ]

    chips: list[dict[str, Any]] = []
    if flagged:
        chips.append(
            {
                "type": "focus_members",
                "label": "高亮超限/最不利构件",
                "member_ids": flagged,
            }
        )

    summary = (
        f"GB code check [{report.overall_status.value}] ({report.structure_system.value}): "
        f"{report.counts.get('exceedance_count', 0)} exceedance(s), "
        f"{report.counts.get('steel_total', 0)} steel, {report.counts.get('rc_total', 0)} RC."
    )
    return ToolOutcome(
        ok=True,
        summary=summary,
        data=report.model_dump(mode="json"),
        action_chips=chips,
    )


_ROLE_ALIASES = {
    "nodes": "node",
    "members": "member",
    "areas": "area",
    "slabs": "slab",
    "walls": "wall",
    "membranes": "membrane",
    "beams": "beam",
    "columns": "column",
    "braces": "brace",
    "trusses": "truss",
}


def _normalize_roles_arg(raw_roles: Any) -> set[str]:
    items: list[str] = []
    if isinstance(raw_roles, str) and raw_roles.strip():
        items = [part.strip().lower() for part in raw_roles.split(",") if part.strip()]
    elif isinstance(raw_roles, list):
        items = [str(part).strip().lower() for part in raw_roles if str(part).strip()]
    return {_ROLE_ALIASES.get(item, item) for item in items}


def _handle_select_and_filter_objects(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    model = _require_model(host)
    if bool(args.get("clear", False)):
        if hasattr(host, "select_objects"):
            host.select_objects(member_ids=[], area_ids=[], node_ids=[], append=False)
        return ToolOutcome(
            ok=True,
            summary="Cleared current viewer selection.",
            data={
                "cleared": True,
                "member_count": 0,
                "area_count": 0,
                "node_count": 0,
                "total": 0,
                "member_ids": [],
                "area_ids": [],
                "node_ids": [],
            },
        )

    within_selection = bool(args.get("within_selection", False))
    story = str(args.get("story") or "").strip().lower()
    roles_set = _normalize_roles_arg(args.get("roles"))
    section_id = str(args.get("section_id") or "").strip().lower()
    append = bool(args.get("append", False))

    sel_members: set[str] = set()
    sel_areas: set[str] = set()
    sel_nodes: set[str] = set()
    if within_selection:
        for obj_type, obj_id in host.get_selection():
            if obj_type == "member" and obj_id:
                sel_members.add(obj_id)
            elif obj_type == "area" and obj_id:
                sel_areas.add(obj_id)
            elif obj_type == "node" and obj_id:
                sel_nodes.add(obj_id)

    node_map = {n.id: n for n in model.nodes} if story else {}
    story_elevs = extract_story_elevations(model) if story else []
    story_z: float | None = None
    if story:
        for s_name, s_elev in story_elevs:
            if s_name.strip().lower() == story:
                story_z = float(s_elev)
                break

    member_ids: list[str] = []
    for m in model.members:
        if within_selection and m.id not in sel_members:
            continue
        m_role = (m.role or "").strip().lower()
        if roles_set and "member" not in roles_set and m_role not in roles_set:
            continue
        if story and infer_member_story(m, node_map, story_elevs).strip().lower() != story:
            continue
        if section_id and (m.section_id or "").strip().lower() != section_id:
            continue
        member_ids.append(m.id)

    area_ids: list[str] = []
    for a in model.areas:
        if within_selection and a.id not in sel_areas:
            continue
        a_type = (a.type or "slab").strip().lower()
        if roles_set and "area" not in roles_set and a_type not in roles_set:
            continue
        if story and infer_area_story(a, node_map, story_elevs).strip().lower() != story:
            continue
        if section_id and _area_section_label(a).lower() != section_id:
            continue
        area_ids.append(a.id)

    node_ids: list[str] = []
    if not section_id and (not roles_set or "node" in roles_set):
        for n in model.nodes:
            if within_selection and n.id not in sel_nodes:
                continue
            if story and (story_z is None or abs(float(n.xyz[2]) - story_z) > 0.2):
                continue
            node_ids.append(n.id)

    if hasattr(host, "select_objects"):
        host.select_objects(
            member_ids=member_ids,
            area_ids=area_ids,
            node_ids=node_ids,
            append=append,
        )

    total = len(member_ids) + len(area_ids) + len(node_ids)
    summary = (
        f"Selected {total} object(s): "
        f"{len(member_ids)} member(s), {len(area_ids)} area(s), {len(node_ids)} node(s)."
    )
    return ToolOutcome(
        ok=True,
        summary=summary,
        data={
            "member_count": len(member_ids),
            "area_count": len(area_ids),
            "node_count": len(node_ids),
            "total": total,
            "member_ids": member_ids[:20],
            "area_ids": area_ids[:20],
            "node_ids": node_ids[:20],
            "append": append,
            "within_selection": within_selection,
        },
    )


def _handle_set_story_view_filter(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    _require_model(host)
    reset = bool(args.get("reset", False))
    plan_story = str(args["plan_story"]).strip() if args.get("plan_story") is not None else None
    plan_story = plan_story or None
    elev_raw = args.get("elevation_axis")
    elevation_axis = str(elev_raw).strip() if elev_raw is not None else None
    elevation_axis = elevation_axis or None
    sec_raw = args.get("section_id")
    section_id = str(sec_raw).strip() if sec_raw is not None else None
    section_id = section_id or None

    raw_stories = args.get("stories")
    stories: list[str] | None = None
    if isinstance(raw_stories, list):
        stories = [str(s).strip() for s in raw_stories if str(s).strip()]
    elif isinstance(raw_stories, str) and raw_stories.strip():
        stories = [s.strip() for s in raw_stories.split(",") if s.strip()]

    raw_roles = args.get("roles")
    roles: list[str] | None = None
    if isinstance(raw_roles, list):
        roles = [str(r).strip() for r in raw_roles if str(r).strip()]
    elif isinstance(raw_roles, str) and raw_roles.strip():
        roles = [r.strip() for r in raw_roles.split(",") if r.strip()]

    if hasattr(host, "set_view_filter"):
        state = host.set_view_filter(
            stories=stories,
            roles=roles,
            section_id=section_id,
            plan_story=plan_story,
            elevation_axis=elevation_axis,
            reset=reset,
        )
    else:
        state = {
            "stories": stories,
            "roles": roles,
            "section_id": section_id,
            "plan_story": plan_story,
            "elevation_axis": elevation_axis,
            "reset": reset,
        }

    if reset:
        summary = "Reset story/role view filter."
    else:
        parts = [
            f"plan_story={plan_story}" if plan_story else "",
            f"elevation_axis={elevation_axis}" if elevation_axis else "",
            f"stories={stories}" if stories is not None else "",
            f"roles={roles}" if roles is not None else "",
            f"section_id={section_id}" if section_id else "",
        ]
        detail = ", ".join(p for p in parts if p) or "no changes"
        summary = f"Updated story/role view filter ({detail})."

    data = state if isinstance(state, dict) else {"state": state}
    return ToolOutcome(ok=True, summary=summary, data=data)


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
    reg.register(
        ToolSpec(
            name="query_results",
            description=(
                "Query analysis results (forces, utilization ratios, nodal deflections, "
                "base reactions, modal periods)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["all", "forces", "ratios", "deflection", "reactions", "modal"],
                    },
                    "case_name": {"type": "string"},
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 100},
                },
            },
            risk_level="read",
            handler=_handle_query_results,
        )
    )
    reg.register(
        ToolSpec(
            name="focus_viewport",
            description=(
                "Focus the 3D VTK viewport on specific mode, load case, force component, "
                "or member/node IDs."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "mode": {"type": "string"},
                    "case_name": {"type": "string"},
                    "component": {"type": "string"},
                    "member_ids": {"type": "array", "items": {"type": "string"}},
                    "node_ids": {"type": "array", "items": {"type": "string"}},
                    "isolate": {"type": "boolean"},
                },
            },
            risk_level="read",
            handler=_handle_focus_viewport,
        )
    )
    reg.register(
        ToolSpec(
            name="validate_usm",
            description="Validate the active USM model against JSON Schema and consistency rules.",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            risk_level="read",
            handler=_handle_validate_usm,
        )
    )
    reg.register(
        ToolSpec(
            name="run_gb_code_check",
            description="Run Chinese GB 50011 / GB 50017 / GB 50010 code checks on the active USM model.",
            parameters={
                "type": "object",
                "properties": {
                    "seismic_grade": {"type": "integer", "minimum": 1, "maximum": 4},
                    "cases": {"type": "array", "items": {"type": "string"}},
                },
            },
            risk_level="read",
            handler=_handle_run_gb_code_check,
        )
    )
    reg.register(
        ToolSpec(
            name="select_and_filter_objects",
            description=(
                "Select or filter structural objects (members, areas, nodes) by story, roles "
                "(e.g. slab/wall/beam/column/brace/node), or section_id, across the full model "
                "or within the current selection, or clear selection."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "within_selection": {"type": "boolean"},
                    "story": {"type": "string"},
                    "roles": {
                        "oneOf": [
                            {"type": "string"},
                            {"type": "array", "items": {"type": "string"}},
                        ]
                    },
                    "section_id": {"type": "string"},
                    "append": {"type": "boolean"},
                    "clear": {"type": "boolean"},
                },
            },
            risk_level="read",
            handler=_handle_select_and_filter_objects,
        )
    )
    reg.register(
        ToolSpec(
            name="set_story_view_filter",
            description=(
                "Switch plan story, elevation axis, or filter visible 3D objects by stories, "
                "roles, or section_id (or reset view filters)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "plan_story": {"type": "string"},
                    "elevation_axis": {"type": "string"},
                    "stories": {"type": "array", "items": {"type": "string"}},
                    "roles": {"type": "array", "items": {"type": "string"}},
                    "section_id": {"type": "string"},
                    "reset": {"type": "boolean"},
                },
            },
            risk_level="read",
            handler=_handle_set_story_view_filter,
        )
    )


__all__ = ["register_query_tools"]
