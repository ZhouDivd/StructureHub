"""External solver, report builder, Rhino 9 MCP, and web search Copilot tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from structai.viewer.copilot.tools import (
    CopilotHost,
    ToolOutcome,
    ToolRegistry,
    ToolSpec,
    _require_model,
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
        summary=(
            f"Calculation report generated: {out}" if out else "Triggered calculation report build."
        ),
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
    unit_scale = (
        float(args["unit_scale_to_meters"]) if args.get("unit_scale_to_meters") is not None else None
    )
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
        data={
            "output_usm_path": str(out_path),
            "rhino_result": res.get("data") or res.get("text", ""),
        },
        undoable=False,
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


def register_external_tools(reg: ToolRegistry) -> None:
    """Register ETABS solver, report builder, Rhino 9 MCP, and web search/fetch tools."""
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
    reg.register(
        ToolSpec(
            name="rhino_get_context",
            description=(
                "Inspect the open Rhino 9 document, active selection, layers, viewport, "
                "and Grasshopper summary."
            ),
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
                "Execute a Rhino 9 Python 3 / RhinoCommon script (NURBS surfaces, Breps, "
                "freeform geometry). Always use `__rhino_doc__` as the RhinoDoc handle and "
                "call `__rhino_doc__.Views.Redraw()`."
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
            description=(
                "Export the active Rhino 9 structural model to a .usm file and load it into "
                "StructAI Workbench."
            ),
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


__all__ = ["register_external_tools"]
