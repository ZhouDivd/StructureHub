"""Read-only results, viewport focus, selection/view filter, validation, and GB code-check Copilot tools."""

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
    extract_story_elevations,
    infer_area_story,
    infer_member_story,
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


def register_result_and_view_tools(reg: ToolRegistry) -> None:
    """Register the 6 read-only results, viewport, selection, filter, and code-check tools."""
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


__all__ = ["register_result_and_view_tools"]
