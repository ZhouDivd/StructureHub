"""Pure-Python allow-listed Copilot tool registry and handlers (zero PySide6)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Protocol

from structai.codes import CheckStatus, run_code_checks
from structai.usm import UsmModel, validate_usm
from structai.viewer.copilot.sandbox import run_usm_script
from structai.viewer.editor import RELEASE_PRESETS, RESTRAINT_PRESETS, ModelEditSession
from structai.viewer.state import (
    available_cases,
    extract_member_groups,
    extract_story_elevations,
    has_story_concept,
)

RiskLevel = Literal["read", "edit", "heavy"]


@dataclass
class ToolOutcome:
    """Structured result returned by executing a Copilot tool."""

    ok: bool
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    action_chips: list[dict[str, Any]] = field(default_factory=list)
    undoable: bool = False


class CopilotHost(Protocol):
    """Abstract viewer/session bridge passed to Copilot tool handlers."""

    def get_model(self) -> UsmModel | None: ...

    def get_model_path(self) -> Path | None: ...

    def get_edit_session(self) -> ModelEditSession | None: ...

    def get_selection(self) -> list[tuple[str, str]]: ...

    def get_display_state(self) -> dict[str, Any]: ...

    def get_last_code_report(self) -> Any | None: ...

    def set_last_code_report(self, report: Any) -> None: ...

    def apply_viewport_focus(
        self,
        *,
        mode: str | None = None,
        case_name: str | None = None,
        component: str | None = None,
        member_ids: list[str] | None = None,
        node_ids: list[str] | None = None,
        isolate: bool = False,
    ) -> None: ...

    def notify_model_edited(self, label: str, *, full_rebuild: bool = False) -> None: ...

    def trigger_etabs_solve(self) -> str: ...

    def trigger_report_build(self, output_dir: str | None = None) -> str: ...

    def load_usm_file(self, path: str | Path) -> None: ...


@dataclass
class ToolSpec:
    """Schema + handler metadata for one allow-listed Copilot tool."""

    name: str
    description: str
    parameters: dict[str, Any]
    risk_level: RiskLevel
    handler: Callable[[CopilotHost, dict[str, Any]], ToolOutcome]

    def to_openai_schema(self) -> dict[str, Any]:
        """Serialize this tool spec into OpenAI chat-completions tool schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """Allow-listed registry of Copilot tools."""

    def __init__(self) -> None:
        self._specs: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._specs[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def list_specs(self) -> list[ToolSpec]:
        return list(self._specs.values())

    def to_openai_tools(self) -> list[dict[str, Any]]:
        return [spec.to_openai_schema() for spec in self._specs.values()]

    def execute(
        self,
        name: str,
        host: CopilotHost,
        arguments: dict[str, Any] | None = None,
    ) -> ToolOutcome:
        spec = self.get(name)
        if spec is None:
            return ToolOutcome(ok=False, summary=f"Unknown or non-allowlisted tool '{name}'.")
        try:
            return spec.handler(host, arguments or {})
        except Exception as exc:
            return ToolOutcome(ok=False, summary=f"Tool '{name}' failed: {exc}")


# ----------------------------------------------------------------------
# Shared handler helpers
# ----------------------------------------------------------------------
def _require_model(host: CopilotHost) -> UsmModel:
    model = host.get_model()
    if model is None:
        raise ValueError("No active USM model is currently loaded.")
    return model


def _require_session(host: CopilotHost) -> ModelEditSession:
    session = host.get_edit_session()
    if session is None:
        raise ValueError("No active ModelEditSession is available.")
    return session


def _resolve_member_ids(host: CopilotHost, args: dict[str, Any]) -> list[str]:
    raw = args.get("member_ids")
    if isinstance(raw, list) and raw:
        return [str(mid) for mid in raw if str(mid).strip()]
    selected = [obj_id for obj_type, obj_id in host.get_selection() if obj_type == "member" and obj_id]
    if not selected:
        raise ValueError("No member_ids provided and no members are currently selected.")
    return selected


def _resolve_node_ids(host: CopilotHost, args: dict[str, Any]) -> list[str]:
    raw = args.get("node_ids")
    if isinstance(raw, list) and raw:
        return [str(nid) for nid in raw if str(nid).strip()]
    selected = [obj_id for obj_type, obj_id in host.get_selection() if obj_type == "node" and obj_id]
    if not selected:
        raise ValueError("No node_ids provided and no nodes are currently selected.")
    return selected


def _collect_member_ratios(
    model: UsmModel,
    last_report: Any | None,
) -> dict[str, tuple[float, str, str]]:
    """Return ``{member_id: (ratio, case_name, status)}`` from code report or ETABS results."""
    ratios: dict[str, tuple[float, str, str]] = {}
    if last_report is not None:
        for chk in getattr(last_report, "steel_checks", []) or []:
            status_val = chk.status.value if hasattr(chk.status, "value") else str(chk.status)
            ratios[chk.member_id] = (float(chk.governing_ratio), str(chk.governing_case), status_val)
        for chk in getattr(last_report, "rc_checks", []) or []:
            status_val = chk.status.value if hasattr(chk.status, "value") else str(chk.status)
            ratios[chk.member_id] = (float(chk.governing_ratio), str(chk.governing_case), status_val)
        if ratios:
            return ratios

    if model.results is not None:
        for mid, res in model.results.steel_design.items():
            ratios[mid] = (float(res.pmm_ratio), str(res.pmm_combo), str(res.status))
        for mid, res in model.results.concrete_design.items():
            ratios[mid] = (float(res.pmm_ratio), str(res.governing_combo), "")
    return ratios


# ----------------------------------------------------------------------
# Read tool handlers (1-6)
# ----------------------------------------------------------------------
def _handle_get_model_summary(host: CopilotHost, _args: dict[str, Any]) -> ToolOutcome:
    model = _require_model(host)
    role_counts: dict[str, int] = {}
    for m in model.members:
        role_counts[m.role] = role_counts.get(m.role, 0) + 1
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
        "sections": [s.id for s in model.sections],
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


def _handle_query_members(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    model = _require_model(host)
    node_map = {n.id: n.xyz for n in model.nodes}
    ratios = _collect_member_ratios(model, host.get_last_code_report())

    group_f = str(args["group"]).strip().lower() if args.get("group") else None
    role_f = str(args["role"]).strip().lower() if args.get("role") else None
    sec_f = str(args["section_id"]).strip() if args.get("section_id") else None
    id_set = {str(x) for x in args["member_ids"]} if args.get("member_ids") else None
    min_ratio = float(args["min_ratio"]) if args.get("min_ratio") is not None else None
    case_name = str(args["case_name"]).strip() if args.get("case_name") else None
    limit = max(1, min(200, int(args.get("limit", 30))))

    force_case = case_name
    if force_case is None and model.results is not None and model.results.member_forces:
        force_case = next(iter(model.results.member_forces.keys()))

    case_forces = (
        model.results.member_forces.get(force_case, {}) if (model.results is not None and force_case) else {}
    )

    matched: list[dict[str, Any]] = []
    for m in model.members:
        if id_set is not None and m.id not in id_set:
            continue
        if role_f is not None and m.role.lower() != role_f:
            continue
        if sec_f is not None and m.section_id != sec_f:
            continue
        if group_f is not None and (m.group or "").strip().lower() != group_f:
            continue

        ratio_info = ratios.get(m.id)
        if min_ratio is not None:
            if ratio_info is None or ratio_info[0] < min_ratio:
                continue

        p_i = node_map.get(m.i_node)
        p_j = node_map.get(m.j_node)
        length_m = round(math.dist(p_i, p_j), 4) if (p_i is not None and p_j is not None) else None

        entry: dict[str, Any] = {
            "id": m.id,
            "role": m.role,
            "section_id": m.section_id,
            "i_node": m.i_node,
            "j_node": m.j_node,
            "group": m.group,
            "length_m": length_m,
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
                "label": f"高亮匹配的 {len(shown)} 个构件",
                "member_ids": [item["id"] for item in shown],
            }
        )

    return ToolOutcome(
        ok=True,
        summary=f"Matched {len(matched)} member(s) (showing {len(shown)}).",
        data={"total_matched": len(matched), "members": shown},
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
            data["reactions"] = {cname: res.base_reactions[cname].model_dump() for cname in rx_cases[:top_k]}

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
                [case_req] if (case_req and case_req in res.member_forces) else list(res.member_forces.keys())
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

    sections_present = [k for k in ("modal", "reactions", "deflection", "forces", "ratios") if k in data]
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
        "USM validation passed (0 issues)." if valid else f"USM validation found {len(issues)} issue(s)."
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
        flagged = [c.member_id for c in sorted(all_checks, key=lambda x: x.governing_ratio, reverse=True)[:5]]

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


# ----------------------------------------------------------------------
# Edit tool handlers (7-12)
# ----------------------------------------------------------------------
def _handle_edit_member_section(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    session = _require_session(host)
    targets = _resolve_member_ids(host, args)
    section_id = str(args.get("section_id", "")).strip()
    if not section_id:
        raise ValueError("section_id is required.")

    changed = session.assign_member_section(targets, section_id)
    if changed <= 0:
        return ToolOutcome(ok=False, summary="No matching members found for section assignment.")
    label = f"Assign section {section_id} ({changed} member(s))"
    host.notify_model_edited(label)
    return ToolOutcome(
        ok=True,
        summary=label,
        data={"changed": changed, "member_ids": targets, "section_id": section_id},
        undoable=True,
    )


def _handle_edit_member_releases(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    session = _require_session(host)
    targets = _resolve_member_ids(host, args)
    preset = str(args["preset"]).strip().upper() if args.get("preset") else None
    if preset is not None:
        if preset not in RELEASE_PRESETS:
            raise ValueError(f"Unknown release preset '{preset}'. Expected one of {sorted(RELEASE_PRESETS)}.")
        ri, rj = RELEASE_PRESETS[preset]
    else:
        ri = args.get("releases_i")
        rj = args.get("releases_j")
        if ri is None or rj is None:
            raise ValueError("Provide either 'preset' or both 'releases_i' and 'releases_j'.")

    changed = session.assign_member_releases(targets, ri, rj)
    if changed <= 0:
        return ToolOutcome(ok=False, summary="No matching members found for end releases.")
    label = f"Assign releases {preset or 'custom'} ({changed} member(s))"
    host.notify_model_edited(label)
    return ToolOutcome(
        ok=True,
        summary=label,
        data={"changed": changed, "member_ids": targets},
        undoable=True,
    )


def _handle_edit_member_role(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    session = _require_session(host)
    targets = _resolve_member_ids(host, args)
    role = str(args.get("role", "")).strip()
    if not role:
        raise ValueError("role is required.")
    changed = session.assign_member_role(targets, role)
    if changed <= 0:
        return ToolOutcome(ok=False, summary="No matching members found for role update.")
    label = f"Assign role '{role}' ({changed} member(s))"
    host.notify_model_edited(label)
    return ToolOutcome(
        ok=True,
        summary=label,
        data={"changed": changed, "member_ids": targets, "role": role},
        undoable=True,
    )


def _handle_edit_node_restraint(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    session = _require_session(host)
    targets = _resolve_node_ids(host, args)
    preset = str(args["preset"]).strip().upper() if args.get("preset") else None
    if preset is not None:
        if preset not in RESTRAINT_PRESETS:
            raise ValueError(
                f"Unknown restraint preset '{preset}'. Expected one of {sorted(RESTRAINT_PRESETS)}."
            )
        rest = RESTRAINT_PRESETS[preset]
    elif args.get("restraint") is not None:
        rest = args["restraint"]
    else:
        raise ValueError("Provide either 'preset' or 6-element 'restraint'.")

    changed = session.assign_node_restraint(targets, rest)
    if changed <= 0:
        return ToolOutcome(ok=False, summary="No matching nodes found for restraint assignment.")
    label = f"Assign restraint {preset or 'custom'} ({changed} node(s))"
    host.notify_model_edited(label)
    return ToolOutcome(
        ok=True,
        summary=label,
        data={"changed": changed, "node_ids": targets, "restraint": list(rest)},
        undoable=True,
    )


def _handle_edit_point_loads(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    session = _require_session(host)
    targets = _resolve_node_ids(host, args)
    action = str(args.get("action", "add")).strip().lower()
    pattern_raw = args.get("pattern")
    pattern = str(pattern_raw).strip() if pattern_raw is not None else "DEAD"

    if action == "clear":
        pat_filter = pattern if (pattern_raw is not None and pattern) else None
        cleared = sum(session.clear_node_loads(nid, pat_filter) for nid in targets)
        if cleared > 0:
            label = f"Clear {cleared} point load(s) on {len(targets)} node(s)"
            host.notify_model_edited(label)
        else:
            label = "No matching point loads to clear."
        return ToolOutcome(
            ok=True,
            summary=label,
            data={"cleared": cleared, "node_ids": targets},
            undoable=cleared > 0,
        )

    if action not in {"add", "replace"}:
        raise ValueError(f"Unsupported point load action '{action}'. Expected 'add', 'replace', or 'clear'.")

    forces = args.get("forces")
    if forces is None:
        raise ValueError("'forces' ([fx, fy, fz, ...]) is required for add/replace.")
    replace = action == "replace"
    for nid in targets:
        session.add_point_load(nid, pattern or "DEAD", forces, replace_existing=replace)
    label = f"{'Replace' if replace else 'Add'} point load ({pattern or 'DEAD'}) on {len(targets)} node(s)"
    host.notify_model_edited(label)
    return ToolOutcome(
        ok=True,
        summary=label,
        data={"count": len(targets), "node_ids": targets, "pattern": pattern or "DEAD"},
        undoable=True,
    )


def _handle_edit_line_loads(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    session = _require_session(host)
    targets = _resolve_member_ids(host, args)
    action = str(args.get("action", "add")).strip().lower()
    pattern_raw = args.get("pattern")
    pattern = str(pattern_raw).strip() if pattern_raw is not None else "DEAD"

    if action == "clear":
        pat_filter = pattern if (pattern_raw is not None and pattern) else None
        cleared = sum(session.clear_member_loads(mid, pat_filter) for mid in targets)
        if cleared > 0:
            label = f"Clear {cleared} line load(s) on {len(targets)} member(s)"
            host.notify_model_edited(label)
        else:
            label = "No matching line loads to clear."
        return ToolOutcome(
            ok=True,
            summary=label,
            data={"cleared": cleared, "member_ids": targets},
            undoable=cleared > 0,
        )

    if action not in {"add", "replace"}:
        raise ValueError(f"Unsupported line load action '{action}'. Expected 'add', 'replace', or 'clear'.")

    values = args.get("values")
    if values is None:
        raise ValueError("'values' is required for add/replace line loads.")
    direction = str(args.get("direction", "global_z")).strip() or "global_z"
    load_type = str(args.get("load_type", "force")).strip() or "force"
    start_ratio = float(args.get("start_ratio", 0.0))
    end_ratio = float(args.get("end_ratio", 1.0))
    replace = action == "replace"

    for mid in targets:
        session.add_line_load(
            mid,
            pattern or "DEAD",
            load_type=load_type,
            direction=direction,
            values=values,
            start_ratio=start_ratio,
            end_ratio=end_ratio,
            replace_existing=replace,
        )
    label = f"{'Replace' if replace else 'Add'} line load ({pattern or 'DEAD'}) on {len(targets)} member(s)"
    host.notify_model_edited(label)
    return ToolOutcome(
        ok=True,
        summary=label,
        data={"count": len(targets), "member_ids": targets, "pattern": pattern or "DEAD"},
        undoable=True,
    )


# ----------------------------------------------------------------------
# Heavy tool handlers (13-16)
# ----------------------------------------------------------------------
def _handle_delete_members(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    session = _require_session(host)
    targets = _resolve_member_ids(host, args)
    deleted = session.delete_members(targets)
    if deleted <= 0:
        return ToolOutcome(ok=False, summary="No matching members found to delete.")
    label = f"Delete {deleted} member(s)"
    host.notify_model_edited(label, full_rebuild=True)
    return ToolOutcome(
        ok=True,
        summary=label,
        data={"deleted": deleted, "member_ids": targets},
        undoable=True,
    )


def _handle_run_modeling_script(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    session = _require_session(host)
    code = str(args.get("code", ""))
    if not code.strip():
        raise ValueError("Script 'code' cannot be empty.")
    description = str(args.get("description", "Scripted model update")).strip() or "Scripted model update"

    res = run_usm_script(code, host.get_model())
    session.replace_model(res.model, label=description)
    host.notify_model_edited(description, full_rebuild=True)
    return ToolOutcome(
        ok=True,
        summary=(f"{description}: {res.summary['nodes']} nodes, {res.summary['members']} members."),
        data={
            "summary": res.summary,
            "stdout": res.stdout,
            "warnings": res.warnings,
        },
        undoable=True,
    )


def _handle_run_etabs_analysis(host: CopilotHost, _args: dict[str, Any]) -> ToolOutcome:
    _require_model(host)
    msg = host.trigger_etabs_solve()
    return ToolOutcome(
        ok=True,
        summary=msg or "Triggered ETABS analysis.",
        data={"message": msg},
        undoable=False,
    )


def _handle_build_calculation_report(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    _require_model(host)
    output_dir = str(args["output_dir"]) if args.get("output_dir") else None
    out = host.trigger_report_build(output_dir)
    return ToolOutcome(
        ok=True,
        summary=f"Calculation report generated: {out}" if out else "Triggered calculation report build.",
        data={"output_path": out},
        undoable=False,
    )


def _handle_rhino_get_context(_host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.copilot.rhino_bridge import RhinoBridgeError, get_rhino_bridge

    slot = str(args["slot"]).strip() if args.get("slot") else None
    mcp_args: dict[str, Any] = {"slot": slot} if slot else {}
    try:
        bridge = get_rhino_bridge()
        res = bridge.call_tool("get_context", mcp_args, timeout_s=45.0)
        if not res.get("ok"):
            slots_res = bridge.call_tool("list_slots", {}, timeout_s=30.0)
            return ToolOutcome(
                ok=False,
                summary=res.get("text") or "Rhino 9 context unavailable.",
                data={"context": res, "slots": slots_res},
            )
    except RhinoBridgeError as exc:
        return ToolOutcome(ok=False, summary=str(exc), data={"error": str(exc)})

    return ToolOutcome(
        ok=True,
        summary=res.get("text") or "Retrieved Rhino 9 context.",
        data={"context": res.get("data") or res.get("text", "")},
        undoable=False,
    )


def _handle_rhino_run_python(_host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.copilot.rhino_bridge import RhinoBridgeError, get_rhino_bridge

    script = str(args.get("script") or args.get("code") or "").strip()
    if not script:
        raise ValueError("'script' is required.")
    slot = str(args["slot"]).strip() if args.get("slot") else None
    mcp_args: dict[str, Any] = {"script": script}
    if slot:
        mcp_args["slot"] = slot
    desc = str(args.get("description") or "Executed Rhino 9 Python 3 script").strip()

    try:
        res = get_rhino_bridge().call_tool("run_python", mcp_args, timeout_s=120.0)
    except RhinoBridgeError as exc:
        return ToolOutcome(ok=False, summary=str(exc), data={"error": str(exc)})

    if not res.get("ok"):
        return ToolOutcome(
            ok=False,
            summary=res.get("text") or "Rhino 9 script execution failed.",
            data={"result": res},
        )
    return ToolOutcome(
        ok=True,
        summary=f"{desc}: {res.get('text') or 'OK'}",
        data={"result": res.get("data") or res.get("text", "")},
        undoable=False,
    )


def _handle_rhino_export_usm(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.runners.rhino_bridge import build_export_csharp_script, stage_rhino_assemblies
    from structai.viewer.copilot.rhino_bridge import RhinoBridgeError, get_rhino_bridge

    raw_out = str(args.get("output_usm_path") or "").strip()
    out_path = Path(raw_out) if raw_out else Path(r"C:\Temp\structai_run\rhino_export.usm")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    project_name = str(args["project_name"]).strip() if args.get("project_name") else None
    tol = float(args.get("tolerance_m", 1e-3))
    split_x = bool(args.get("split_intersections", False))
    unit_scale = float(args["unit_scale_to_meters"]) if args.get("unit_scale_to_meters") is not None else None
    slot = str(args["slot"]).strip() if args.get("slot") else None

    try:
        staged_dir = stage_rhino_assemblies()
        cs_script = build_export_csharp_script(
            out_path,
            project_name=project_name,
            tolerance_m=tol,
            split_intersections=split_x,
            unit_scale_to_meters=unit_scale,
            staged_bin_dir=staged_dir,
        )
        mcp_args: dict[str, Any] = {"script": cs_script}
        if slot:
            mcp_args["slot"] = slot
        res = get_rhino_bridge().call_tool("run_csharp", mcp_args, timeout_s=120.0)
    except (RhinoBridgeError, FileNotFoundError, RuntimeError) as exc:
        return ToolOutcome(ok=False, summary=str(exc), data={"error": str(exc)})

    if not res.get("ok"):
        return ToolOutcome(
            ok=False,
            summary=res.get("text") or "Rhino 9 USM export failed.",
            data={"result": res},
        )

    load_fn = getattr(host, "load_usm_file", None)
    if callable(load_fn) and out_path.is_file():
        load_fn(out_path)

    return ToolOutcome(
        ok=True,
        summary=f"Exported Rhino 9 document to USM `{out_path}` and loaded into StructAI Workbench.",
        data={"output_usm_path": str(out_path), "rhino_result": res.get("data") or res.get("text", "")},
        undoable=False,
    )


# ----------------------------------------------------------------------
# 2D Underlay & Layout2D Copilot handlers (20-24)
# ----------------------------------------------------------------------
def _require_underlay(host: CopilotHost) -> Any:
    getter = getattr(host, "get_underlay", None)
    ul = getter() if callable(getter) else None
    if ul is None:
        raise ValueError("No DXF/PDF underlay is currently loaded in the 2D Layout view.")
    return ul


def _resolve_working_plane(host: CopilotHost, model: UsmModel, story_z_m: float | None = None) -> Any:
    from structai.viewer.layout2d.working_plane import WorkingPlane, build_working_planes

    planes = build_working_planes(model)
    if story_z_m is not None:
        target_z = float(story_z_m)
        for p in planes:
            if p.kind in ("story_plan", "z_cut") and abs(p.z_top_m - target_z) <= 0.1:
                return p
        z_bot = round(max(0.0, target_z - 3.6) if target_z > 0.1 else target_z - 3.6, 4)
        return WorkingPlane(
            kind="story_plan",
            name=f"Z={target_z:.2f}m",
            origin_m=(0.0, 0.0, target_z),
            z_bot_m=z_bot,
            z_top_m=target_z,
        )
    getter = getattr(host, "get_layout2d_plane", None)
    active = getter() if callable(getter) else None
    if active is not None:
        return active
    return planes[0]


def _handle_underlay_list_layers(host: CopilotHost, _args: dict[str, Any]) -> ToolOutcome:
    ul = _require_underlay(host)
    layer_list = [
        {
            "name": name,
            "visible": bool(st.visible),
            "dimmed": bool(st.dimmed),
            "color": st.color,
            "segment_count": int(st.segment_count),
            "text_count": int(st.text_count),
        }
        for name, st in ul.layers.items()
    ]
    total_segs = sum(int(st.segment_count) for st in ul.layers.values())
    total_texts = len(getattr(ul, "texts", []) or [])
    return ToolOutcome(
        ok=True,
        summary=(
            f"Underlay `{ul.source_path}` ({ul.source_format}): "
            f"{len(layer_list)} layer(s), {total_segs} segment(s), {total_texts} text label(s)."
        ),
        data={
            "source_path": str(ul.source_path),
            "source_format": str(ul.source_format),
            "unit_scale_to_m": float(ul.unit_scale_to_m),
            "layers": layer_list,
            "total_segments": total_segs,
            "total_texts": total_texts,
        },
    )


def _handle_underlay_detect_grids(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.layout2d.underlay_detect import detect_grids_from_underlay

    ul = _require_underlay(host)
    raw_layers = args.get("layers")
    layers = [str(x) for x in raw_layers] if isinstance(raw_layers, list) and raw_layers else None
    xs, ys = detect_grids_from_underlay(
        ul,
        layers=layers,
        min_length_m=float(args.get("min_length_m", 2.0)),
        angle_tol_deg=float(args.get("angle_tol_deg", 1.5)),
    )
    return ToolOutcome(
        ok=True,
        summary=f"Detected {len(xs)} X-grid(s) and {len(ys)} Y-grid(s) from underlay.",
        data={"grid_xs_m": xs, "grid_ys_m": ys},
    )


def _handle_underlay_detect_columns_walls(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.layout2d.underlay_detect import detect_columns_and_walls_from_underlay

    ul = _require_underlay(host)
    col_layers = args.get("col_layers")
    wall_layers = args.get("wall_layers")
    proposal = detect_columns_and_walls_from_underlay(
        ul,
        col_layers=[str(x) for x in col_layers] if isinstance(col_layers, list) and col_layers else None,
        wall_layers=[str(x) for x in wall_layers] if isinstance(wall_layers, list) and wall_layers else None,
        min_col_size_m=float(args.get("min_col_size_m", args.get("min_col_dim_m", 0.20))),
        max_col_size_m=float(args.get("max_col_size_m", args.get("max_col_dim_m", 2.20))),
        min_wall_thick_m=float(args.get("min_wall_thick_m", 0.12)),
        max_wall_thick_m=float(args.get("max_wall_thick_m", 0.65)),
        min_wall_len_m=float(args.get("min_wall_len_m", 1.20)),
    )
    setter = getattr(host, "set_layout2d_candidates", None)
    if callable(setter):
        setter(proposal)
    return ToolOutcome(
        ok=True,
        summary=(
            f"Detected {len(proposal.columns)} column candidate(s) and {len(proposal.walls)} shear-wall "
            "candidate(s) (previewed in cyan dashed lines on the 2D canvas; not yet committed)."
        ),
        data={
            "grid_xs_m": proposal.grid_xs,
            "grid_ys_m": proposal.grid_ys,
            "columns": [
                {
                    "xy": [c.xy[0], c.xy[1]],
                    "width_m": c.width_m,
                    "depth_m": c.depth_m,
                    "section_spec": c.section_spec,
                    "layer": c.layer,
                }
                for c in proposal.columns
            ],
            "walls": [
                {
                    "p1_xy": [w.p1_xy[0], w.p1_xy[1]],
                    "p2_xy": [w.p2_xy[0], w.p2_xy[1]],
                    "thickness_m": w.thickness_m,
                    "layer": w.layer,
                }
                for w in proposal.walls
            ],
        },
    )


def _handle_layout2d_apply_detected_candidates(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.layout2d.underlay_detect import (
        apply_detected_candidates,
        detect_columns_and_walls_from_underlay,
    )

    session = _require_session(host)
    getter = getattr(host, "get_layout2d_candidates", None)
    proposal = getter() if callable(getter) else None
    if proposal is None:
        ul_getter = getattr(host, "get_underlay", None)
        ul = ul_getter() if callable(ul_getter) else None
        if ul is None:
            raise ValueError(
                "No pending detected column/wall candidates and no underlay loaded. "
                "Call underlay_detect_columns_walls first."
            )
        proposal = detect_columns_and_walls_from_underlay(ul)

    story_z = args.get("story_z_m")
    plane = _resolve_working_plane(
        host,
        session.model,
        float(story_z) if story_z is not None else None,
    )
    res = apply_detected_candidates(
        session,
        plane,
        proposal,
        include_columns=bool(args.get("include_columns", True)),
        include_walls=bool(args.get("include_walls", True)),
        base_restraint=str(args.get("base_restraint", "FIXED")),
    )
    setter = getattr(host, "set_layout2d_candidates", None)
    if callable(setter):
        setter(None)
    note = f"AI 底图识别写入 {len(res['columns'])} 根柱、{len(res['walls'])} 段剪力墙"
    host.notify_model_edited(note, full_rebuild=False)
    return ToolOutcome(
        ok=True,
        summary=(
            f"Committed {len(res['columns'])} column(s) and {len(res['walls'])} shear wall(s) "
            f"onto working plane `{plane.name}`."
        ),
        data={
            "plane": plane.name,
            "created_columns": res["columns"],
            "created_walls": res["walls"],
        },
        undoable=True,
    )


def _handle_layout2d_infill_secondary_beams(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.layout2d.topology_ops import batch_infill_secondary_beams
    from structai.viewer.layout2d.underlay_detect import auto_infill_secondary_beams_in_bay

    session = _require_session(host)
    story_z = args.get("story_z_m")
    plane = _resolve_working_plane(
        host,
        session.model,
        float(story_z) if story_z is not None else None,
    )
    section_spec = str(args.get("section_spec", "H350x175x7x11"))
    pin_ends = bool(args.get("pin_ends", True))

    if args.get("x_beam_count") is not None or args.get("y_beam_count") is not None:
        nx = int(args.get("x_beam_count", 0))
        ny = int(args.get("y_beam_count", 0))
        raw_poly = args.get("bay_polygon_uv")
        bay_polys = (
            [[(float(pt[0]), float(pt[1])) for pt in raw_poly]]
            if isinstance(raw_poly, list) and len(raw_poly) >= 3
            else None
        )
        raw_aids = args.get("area_ids") or ([args["area_id"]] if args.get("area_id") else None)
        sel_aids = raw_aids or [oid for obj_type, oid in host.get_selection() if obj_type == "area" and oid]
        sel_mids = [oid for obj_type, oid in host.get_selection() if obj_type == "member" and oid]
        res = batch_infill_secondary_beams(
            session,
            plane,
            bay_polygons_uv=bay_polys,
            area_ids=sel_aids or None,
            member_ids=sel_mids or None,
            x_beam_count=nx,
            y_beam_count=ny,
            section_spec=section_spec,
            pin_ends=pin_ends,
        )
        created = list(res["created_members"])  # type: ignore[arg-type]
        bay_cnt = int(res["bay_count"])  # type: ignore[arg-type]
        host.notify_model_edited(
            f"批量布置 {len(created)} 段次梁 (X={nx}道, Y={ny}道, {bay_cnt} 跨)", full_rebuild=False
        )
        return ToolOutcome(
            ok=True,
            summary=(
                f"Batch created {len(created)} secondary beam segment(s) "
                f"(X={nx}, Y={ny}) across {bay_cnt} bay(s) on `{plane.name}`."
            ),
            data={
                "plane": plane.name,
                "section_spec": section_spec,
                "bay_count": bay_cnt,
                "x_beam_count": nx,
                "y_beam_count": ny,
                "created_members": created,
            },
            undoable=True,
        )

    poly_uv: list[tuple[float, float]] = []
    raw_poly = args.get("bay_polygon_uv")
    if isinstance(raw_poly, list) and len(raw_poly) >= 3:
        poly_uv = [(float(pt[0]), float(pt[1])) for pt in raw_poly]
    else:
        area_id = args.get("area_id")
        if not area_id:
            selected_areas = [
                obj_id for obj_type, obj_id in host.get_selection() if obj_type == "area" and obj_id
            ]
            area_id = selected_areas[0] if selected_areas else None
        if area_id:
            node_map = {n.id: n for n in session.model.nodes}
            area = next((a for a in session.model.areas if a.id == str(area_id)), None)
            if area is None:
                raise ValueError(f"Area '{area_id}' not found in USM model.")
            poly_uv = [plane.project_point(node_map[nid].xyz) for nid in area.node_ids if nid in node_map]

    if len(poly_uv) < 3:
        raise ValueError(
            "Provide bay_polygon_uv (>=3 [u, v] vertices), area_id, or x_beam_count/y_beam_count."
        )

    created = auto_infill_secondary_beams_in_bay(
        session,
        plane,
        poly_uv,
        max_spacing_m=float(args.get("max_spacing_m", 2.8)),
        n_divisions=args.get("n_divisions"),
        section_spec=section_spec,
        pin_ends=pin_ends,
        along_short_span=bool(args.get("along_short_span", True)),
    )
    host.notify_model_edited(f"自动布置 {len(created)} 段次梁 ({section_spec})", full_rebuild=False)
    return ToolOutcome(
        ok=True,
        summary=f"Created {len(created)} secondary beam segment(s) ({section_spec}) in bay on `{plane.name}`.",
        data={
            "plane": plane.name,
            "section_spec": section_spec,
            "created_members": created,
            "bay_polygon_uv": [[u, v] for u, v in poly_uv],
        },
        undoable=True,
    )


def _handle_web_search(_host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.copilot.web_tools import perform_web_search

    query = str(args.get("query") or "").strip()
    max_results = int(args.get("max_results", 5))
    region = str(args.get("region", "auto") or "auto").strip()
    res = perform_web_search(query, max_results=max_results, region=region)
    results = list(res.get("results") or [])
    if not results:
        errs = "; ".join(res.get("errors") or []) or "no matching results"
        return ToolOutcome(
            ok=False,
            summary=f"Web search for '{query}' returned 0 results ({errs}).",
            data=res,
        )
    return ToolOutcome(
        ok=True,
        summary=f"Web search ({res.get('engine', 'web')}) returned {len(results)} result(s) for '{query}'.",
        data=res,
    )


def _handle_web_fetch(_host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.viewer.copilot.web_tools import perform_web_fetch

    url = str(args.get("url") or "").strip()
    max_chars = int(args.get("max_chars", 6000))
    res = perform_web_fetch(url, max_chars=max_chars)
    return ToolOutcome(
        ok=True,
        summary=f"Fetched `{res.get('url', url)}` ({res.get('char_count', 0)} chars).",
        data=res,
    )


# ----------------------------------------------------------------------
# Registry builder (26 allow-listed tools: 16 USM + 3 Rhino 9 + 5 Layout2D + 2 Web)
# ----------------------------------------------------------------------
def build_default_registry() -> ToolRegistry:
    """Build and return the default registry of allow-listed Copilot tools."""
    reg = ToolRegistry()

    # 1-6: read
    reg.register(
        ToolSpec(
            name="get_model_summary",
            description="Return overall structural model counts, stories, sections, cases, selection, and display state.",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            risk_level="read",
            handler=_handle_get_model_summary,
        )
    )
    reg.register(
        ToolSpec(
            name="query_members",
            description="Query structural members filtered by group, role, section_id, member_ids, or minimum code ratio.",
            parameters={
                "type": "object",
                "properties": {
                    "group": {"type": "string"},
                    "role": {"type": "string", "enum": ["column", "beam", "brace", "truss", "other"]},
                    "section_id": {"type": "string"},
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
            description="Query analysis results (forces, utilization ratios, nodal deflections, base reactions, modal periods).",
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
            description="Focus the 3D VTK viewport on specific mode, load case, force component, or member/node IDs.",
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
            description="Validate the active USM model against JSON Schema and structural consistency rules.",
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

    # 7-12: edit
    reg.register(
        ToolSpec(
            name="edit_member_section",
            description="Assign an existing section ID or GB section spec string to specified or selected members.",
            parameters={
                "type": "object",
                "properties": {
                    "member_ids": {"type": "array", "items": {"type": "string"}},
                    "section_id": {"type": "string"},
                },
                "required": ["section_id"],
            },
            risk_level="edit",
            handler=_handle_edit_member_section,
        )
    )
    reg.register(
        ToolSpec(
            name="edit_member_releases",
            description="Assign member end-release presets (FIXED_FIXED, PIN_PIN, PIN_I, PIN_J) or 6-DOF flags.",
            parameters={
                "type": "object",
                "properties": {
                    "member_ids": {"type": "array", "items": {"type": "string"}},
                    "preset": {"type": "string", "enum": ["FIXED_FIXED", "PIN_PIN", "PIN_I", "PIN_J"]},
                    "releases_i": {
                        "type": "array",
                        "items": {"type": "boolean"},
                        "minItems": 6,
                        "maxItems": 6,
                    },
                    "releases_j": {
                        "type": "array",
                        "items": {"type": "boolean"},
                        "minItems": 6,
                        "maxItems": 6,
                    },
                },
            },
            risk_level="edit",
            handler=_handle_edit_member_releases,
        )
    )
    reg.register(
        ToolSpec(
            name="edit_member_role",
            description="Update structural role (column, beam, brace, truss, other) for specified or selected members.",
            parameters={
                "type": "object",
                "properties": {
                    "member_ids": {"type": "array", "items": {"type": "string"}},
                    "role": {"type": "string", "enum": ["column", "beam", "brace", "truss", "other"]},
                },
                "required": ["role"],
            },
            risk_level="edit",
            handler=_handle_edit_member_role,
        )
    )
    reg.register(
        ToolSpec(
            name="edit_node_restraint",
            description="Assign support restraint presets (FIXED, PINNED, ROLLER_Z, FREE) or 6-DOF boolean flags to nodes.",
            parameters={
                "type": "object",
                "properties": {
                    "node_ids": {"type": "array", "items": {"type": "string"}},
                    "preset": {"type": "string", "enum": ["FIXED", "PINNED", "ROLLER_Z", "FREE"]},
                    "restraint": {
                        "type": "array",
                        "items": {"type": "boolean"},
                        "minItems": 6,
                        "maxItems": 6,
                    },
                },
            },
            risk_level="edit",
            handler=_handle_edit_node_restraint,
        )
    )
    reg.register(
        ToolSpec(
            name="edit_point_loads",
            description="Add, replace, or clear nodal PointLoads (kN, kN*m) on specified or selected nodes.",
            parameters={
                "type": "object",
                "properties": {
                    "node_ids": {"type": "array", "items": {"type": "string"}},
                    "pattern": {"type": "string"},
                    "forces": {"type": "array", "items": {"type": "number"}},
                    "action": {"type": "string", "enum": ["add", "replace", "clear"]},
                },
            },
            risk_level="edit",
            handler=_handle_edit_point_loads,
        )
    )
    reg.register(
        ToolSpec(
            name="edit_line_loads",
            description="Add, replace, or clear member LineLoads (kN/m) on specified or selected members.",
            parameters={
                "type": "object",
                "properties": {
                    "member_ids": {"type": "array", "items": {"type": "string"}},
                    "pattern": {"type": "string"},
                    "values": {
                        "oneOf": [
                            {"type": "number"},
                            {"type": "array", "items": {"type": "number"}},
                        ]
                    },
                    "direction": {"type": "string"},
                    "load_type": {"type": "string", "enum": ["force", "moment"]},
                    "start_ratio": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                    "end_ratio": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                    "action": {"type": "string", "enum": ["add", "replace", "clear"]},
                },
            },
            risk_level="edit",
            handler=_handle_edit_line_loads,
        )
    )

    # 13-16: heavy
    reg.register(
        ToolSpec(
            name="delete_members",
            description="Delete specified or selected structural members and their attached line loads.",
            parameters={
                "type": "object",
                "properties": {
                    "member_ids": {"type": "array", "items": {"type": "string"}},
                },
            },
            risk_level="heavy",
            handler=_handle_delete_members,
        )
    )
    reg.register(
        ToolSpec(
            name="run_modeling_script",
            description="Execute a sandboxed Python parametric USM modeling script and swap the active model undoably.",
            parameters={
                "type": "object",
                "properties": {
                    "code": {"type": "string"},
                    "description": {"type": "string"},
                },
                "required": ["code"],
            },
            risk_level="heavy",
            handler=_handle_run_modeling_script,
        )
    )
    reg.register(
        ToolSpec(
            name="run_etabs_analysis",
            description="Trigger ETABS 22 global finite-element analysis on the active model.",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            risk_level="heavy",
            handler=_handle_run_etabs_analysis,
        )
    )
    reg.register(
        ToolSpec(
            name="build_calculation_report",
            description="Generate Word/Markdown structural calculation book for the active model.",
            parameters={
                "type": "object",
                "properties": {
                    "output_dir": {"type": "string"},
                },
            },
            risk_level="heavy",
            handler=_handle_build_calculation_report,
        )
    )

    # 17-19: Rhino 9 MCP integration
    reg.register(
        ToolSpec(
            name="rhino_get_context",
            description="Inspect the open Rhino 9 document, active selection, layers, viewport, and Grasshopper summary.",
            parameters={
                "type": "object",
                "properties": {
                    "slot": {"type": "string"},
                },
            },
            risk_level="read",
            handler=_handle_rhino_get_context,
        )
    )
    reg.register(
        ToolSpec(
            name="rhino_run_python",
            description=(
                "Execute a Rhino 9 Python 3 / RhinoCommon script (NURBS surfaces, Breps, freeform geometry). "
                "Always use `__rhino_doc__` as the RhinoDoc handle and call `__rhino_doc__.Views.Redraw()`."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "script": {"type": "string"},
                    "description": {"type": "string"},
                    "slot": {"type": "string"},
                },
                "required": ["script"],
            },
            risk_level="heavy",
            handler=_handle_rhino_run_python,
        )
    )
    reg.register(
        ToolSpec(
            name="rhino_export_usm",
            description="Export the active Rhino 9 structural model to a .usm file and load it into StructAI Workbench.",
            parameters={
                "type": "object",
                "properties": {
                    "output_usm_path": {"type": "string"},
                    "project_name": {"type": "string"},
                    "tolerance_m": {"type": "number"},
                    "split_intersections": {"type": "boolean"},
                    "unit_scale_to_meters": {"type": "number", "exclusiveMinimum": 0},
                    "slot": {"type": "string"},
                },
            },
            risk_level="heavy",
            handler=_handle_rhino_export_usm,
        )
    )

    # 20-24: 2D Underlay inspection & Copilot layout automation (M4)
    reg.register(
        ToolSpec(
            name="underlay_list_layers",
            description=(
                "List CAD/PDF underlay layers, visibility/dimmed flags, colors, segment counts, "
                "and text counts."
            ),
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            risk_level="read",
            handler=_handle_underlay_list_layers,
        )
    )
    reg.register(
        ToolSpec(
            name="underlay_detect_grids",
            description=(
                "Detect orthogonal X and Y structural axis coordinates (m) from the loaded DXF/PDF underlay."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "layers": {"type": "array", "items": {"type": "string"}},
                    "min_length_m": {"type": "number", "minimum": 0.2},
                    "angle_tol_deg": {"type": "number", "minimum": 0.1, "maximum": 15.0},
                },
            },
            risk_level="read",
            handler=_handle_underlay_detect_grids,
        )
    )
    reg.register(
        ToolSpec(
            name="underlay_detect_columns_walls",
            description=(
                "Detect rectangular columns and parallel double-line shear walls from the DXF/PDF underlay, "
                "highlighting preview candidates on the 2D canvas without modifying the USM model."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "col_layers": {"type": "array", "items": {"type": "string"}},
                    "wall_layers": {"type": "array", "items": {"type": "string"}},
                    "min_col_size_m": {"type": "number"},
                    "max_col_size_m": {"type": "number"},
                    "min_wall_thick_m": {"type": "number"},
                    "max_wall_thick_m": {"type": "number"},
                    "min_wall_len_m": {"type": "number"},
                },
            },
            risk_level="read",
            handler=_handle_underlay_detect_columns_walls,
        )
    )
    reg.register(
        ToolSpec(
            name="layout2d_apply_detected_candidates",
            description=(
                "Commit detected underlay column and shear-wall candidates into the active USM working plane "
                "(undoable via ModelEditSession)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "story_z_m": {"type": "number"},
                    "include_columns": {"type": "boolean"},
                    "include_walls": {"type": "boolean"},
                    "base_restraint": {"type": "string", "enum": ["FIXED", "PINNED", "ROLLER_Z", "FREE"]},
                },
            },
            risk_level="edit",
            handler=_handle_layout2d_apply_detected_candidates,
        )
    )
    reg.register(
        ToolSpec(
            name="layout2d_infill_secondary_beams",
            description=(
                "Automatically generate uniformly spaced pinned secondary beams inside a structural bay "
                "(with automatic split intersections on boundary girders)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "bay_polygon_uv": {
                        "type": "array",
                        "items": {
                            "type": "array",
                            "items": {"type": "number"},
                            "minItems": 2,
                            "maxItems": 2,
                        },
                        "minItems": 3,
                    },
                    "area_id": {"type": "string"},
                    "area_ids": {"type": "array", "items": {"type": "string"}},
                    "story_z_m": {"type": "number"},
                    "max_spacing_m": {"type": "number", "minimum": 0.3},
                    "n_divisions": {"type": "integer", "minimum": 2, "maximum": 20},
                    "x_beam_count": {"type": "integer", "minimum": 0, "maximum": 20},
                    "y_beam_count": {"type": "integer", "minimum": 0, "maximum": 20},
                    "section_spec": {"type": "string"},
                    "pin_ends": {"type": "boolean"},
                    "along_short_span": {"type": "boolean"},
                },
            },
            risk_level="edit",
            handler=_handle_layout2d_infill_secondary_beams,
        )
    )

    # 25-26: Live web search & page fetch (for DeepSeek / all OpenAI-compat providers)
    reg.register(
        ToolSpec(
            name="web_search",
            description=(
                "Search the live internet for latest building codes, structural engineering specs, "
                "material properties, or documentation, returning titles, URLs, and snippets."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "max_results": {"type": "integer", "minimum": 1, "maximum": 10},
                    "region": {"type": "string", "enum": ["auto", "cn", "global"]},
                },
                "required": ["query"],
            },
            risk_level="read",
            handler=_handle_web_search,
        )
    )
    reg.register(
        ToolSpec(
            name="web_fetch",
            description=(
                "Fetch and extract readable plain text from a public http(s) URL returned by web_search."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "max_chars": {"type": "integer", "minimum": 300, "maximum": 20000},
                },
                "required": ["url"],
            },
            risk_level="read",
            handler=_handle_web_fetch,
        )
    )

    return reg


__all__ = [
    "CopilotHost",
    "RiskLevel",
    "ToolOutcome",
    "ToolRegistry",
    "ToolSpec",
    "build_default_registry",
]
