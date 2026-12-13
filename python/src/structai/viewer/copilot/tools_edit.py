"""Undoable model editing, load assignment, deletion, and script execution Copilot tools."""

from __future__ import annotations

from typing import Any

from structai.usm.sections import resolve_section_spec
from structai.viewer.copilot.sandbox import run_usm_script
from structai.viewer.copilot.tools import (
    CopilotHost,
    ToolOutcome,
    ToolRegistry,
    ToolSpec,
    _require_session,
    _resolve_area_ids,
    _resolve_member_ids,
    _resolve_node_ids,
)
from structai.viewer.editor import RELEASE_PRESETS, RESTRAINT_PRESETS


def _handle_edit_member_section(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    session = _require_session(host)
    targets = _resolve_member_ids(host, args, allow_filters=False)
    raw_section_id = str(args.get("section_id", "")).strip()
    if not raw_section_id:
        raise ValueError("section_id is required.")
    section_id = resolve_section_spec(
        raw_section_id,
        [sec.id for sec in session.model.sections],
    )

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
            raise ValueError(
                f"Unknown release preset '{preset}'. Expected one of {sorted(RELEASE_PRESETS)}."
            )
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
    targets = _resolve_member_ids(host, args, allow_filters=False)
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
        raise ValueError(
            f"Unsupported point load action '{action}'. Expected 'add', 'replace', or 'clear'."
        )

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
        raise ValueError(
            f"Unsupported line load action '{action}'. Expected 'add', 'replace', or 'clear'."
        )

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
    label = (
        f"{'Replace' if replace else 'Add'} line load ({pattern or 'DEAD'}) "
        f"on {len(targets)} member(s)"
    )
    host.notify_model_edited(label)
    return ToolOutcome(
        ok=True,
        summary=label,
        data={"count": len(targets), "member_ids": targets, "pattern": pattern or "DEAD"},
        undoable=True,
    )


def _handle_edit_area_loads(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    session = _require_session(host)
    targets = _resolve_area_ids(host, args)
    action = str(args.get("action", "add")).strip().lower()
    pattern_raw = args.get("pattern")
    pattern = str(pattern_raw).strip() if pattern_raw is not None else "DEAD"

    if action == "clear":
        pat_filter = pattern if (pattern_raw is not None and pattern) else None
        cleared = sum(session.clear_area_loads(aid, pat_filter) for aid in targets)
        if cleared > 0:
            label = f"Clear {cleared} area load(s) on {len(targets)} area(s)"
            host.notify_model_edited(label)
        else:
            label = "No matching area loads to clear."
        return ToolOutcome(
            ok=True,
            summary=label,
            data={"cleared": cleared, "area_ids": targets},
            undoable=cleared > 0,
        )

    if action not in {"add", "replace"}:
        raise ValueError(
            f"Unsupported area load action '{action}'. Expected 'add', 'replace', or 'clear'."
        )

    raw_val = args.get("value")
    if raw_val is None:
        raise ValueError("'value' (kN/m^2) is required for add/replace area loads.")
    value = float(raw_val)
    direction = str(args.get("direction", "gravity")).strip() or "gravity"
    replace = action == "replace"

    for aid in targets:
        session.add_area_load(
            aid,
            pattern or "DEAD",
            direction=direction,
            value=value,
            replace_existing=replace,
        )
    label = (
        f"{'Replace' if replace else 'Add'} area load ({pattern or 'DEAD'}={value:.2f} kPa) "
        f"on {len(targets)} area(s)"
    )
    host.notify_model_edited(label)
    return ToolOutcome(
        ok=True,
        summary=label,
        data={"count": len(targets), "area_ids": targets, "pattern": pattern or "DEAD", "value": value},
        undoable=True,
    )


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

    underlay = host.get_underlay() if hasattr(host, "get_underlay") else None
    res = run_usm_script(code, host.get_model(), underlay=underlay)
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


def register_edit_tools(reg: ToolRegistry) -> None:
    """Register undoable model edit, load, deletion, and sandbox script tools."""
    reg.register(
        ToolSpec(
            name="edit_member_section",
            description=(
                "Assign an existing section ID or GB section spec string to specified "
                "or selected members."
            ),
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
            description=(
                "Assign member end-release presets (FIXED_FIXED, PIN_PIN, PIN_I, PIN_J) "
                "or 6-DOF flags."
            ),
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
            description=(
                "Update structural role (column, beam, brace, truss, other) for specified "
                "or selected members."
            ),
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
            description=(
                "Assign support restraint presets (FIXED, PINNED, ROLLER_Z, FREE) "
                "or 6-DOF boolean flags to nodes."
            ),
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
            description=(
                "Add, replace, or clear member LineLoads (kN/m) on specified, selected, "
                "or scoped members (by story, role, section_id, or apply_to_all)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "member_ids": {"type": "array", "items": {"type": "string"}},
                    "story": {"type": "string"},
                    "role": {"type": "string"},
                    "section_id": {"type": "string"},
                    "apply_to_all": {"type": "boolean"},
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
    reg.register(
        ToolSpec(
            name="edit_area_loads",
            description=(
                "Add, replace, or clear slab/wall AreaLoads (kN/m^2, gravity downward positive). "
                "When area_ids are omitted, auto-filters slabs/areas from current selection or "
                "scopes by story, section_id, area_type, or apply_to_all."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "area_ids": {"type": "array", "items": {"type": "string"}},
                    "story": {"type": "string"},
                    "section_id": {"type": "string"},
                    "apply_to_all": {"type": "boolean"},
                    "area_type": {"type": "string", "enum": ["slab", "wall", "membrane"]},
                    "pattern": {"type": "string"},
                    "value": {"type": "number"},
                    "direction": {"type": "string"},
                    "action": {"type": "string", "enum": ["add", "replace", "clear"]},
                },
            },
            risk_level="edit",
            handler=_handle_edit_area_loads,
        )
    )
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
            description=(
                "Execute a sandboxed Python parametric USM modeling script and swap "
                "the active model undoably."
            ),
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


__all__ = ["register_edit_tools"]
