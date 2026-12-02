"""Model, workspace, Rhino export, and USM validation MCP tools."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from structai.mcp_server.state import McpSessionState


def register_model_tools(
    server: FastMCP,
    session: McpSessionState,
    tools: dict[str, Callable[..., dict[str, Any]]],
) -> None:
    """Register ``project_status``, ``rhino_export_usm``, and ``usm_validate`` tools."""

    @server.tool()
    def project_status(workspace_dir: str = "") -> dict[str, Any]:
        """Inspect workspace binaries (ETABS, Abaqus 2025, Rhino/GH1) and session state."""
        from structai.mcp_server import server as server_mod

        try:
            status = server_mod.inspect_workspace_status(workspace_dir or None, session)
            return server_mod.format_ok(status.model_dump())
        except Exception as exc:
            return server_mod._error_payload(exc)

    @server.tool()
    def rhino_export_usm(
        output_usm_path: str,
        project_name: str = "RhinoExport",
        tolerance_m: float = 0.01,
        split_intersections: bool = False,
        unit_scale_to_meters: float | None = None,
        stage_dir: str = "",
    ) -> dict[str, Any]:
        """Stage Rhino assemblies and emit a C# script for ``rhino-ai`` ``run_csharp``."""
        from structai.mcp_server import server as server_mod

        try:
            if not output_usm_path or not output_usm_path.strip():
                raise ValueError("output_usm_path must not be empty.")
            resolved_out = str(Path(output_usm_path).resolve())
            staged = server_mod.stage_rhino_assemblies(stage_root=stage_dir or server_mod.DEFAULT_STAGE_ROOT)
            script = server_mod.build_export_csharp_script(
                resolved_out,
                project_name=project_name,
                tolerance_m=tolerance_m,
                split_intersections=split_intersections,
                unit_scale_to_meters=unit_scale_to_meters,
                staged_bin_dir=staged,
            )
            session.active_usm_path = resolved_out
            return server_mod.format_ok(
                {
                    "output_usm_path": resolved_out,
                    "staged_dir": str(staged),
                    "script": script,
                    "usage_hint": (
                        "Execute `script` with the `rhino-ai` MCP tool `run_csharp` "
                        "inside an active Rhino 9 document to write the USM JSON."
                    ),
                }
            )
        except Exception as exc:
            return server_mod._error_payload(exc)

    @server.tool()
    def usm_validate(usm_path: str) -> dict[str, Any]:
        """Load, schema-validate, and summarize a USM v0.1 JSON model."""
        from structai.mcp_server import server as server_mod

        try:
            resolved = server_mod._require_existing_file(usm_path, "USM JSON")
            model = server_mod.load_usm(resolved)
            server_mod.assert_valid_usm(model)
            session.active_usm_path = str(resolved)
            counts = {
                "nodes": len(model.nodes),
                "members": len(model.members),
                "areas": len(model.areas),
                "materials": len(model.materials),
                "sections": len(model.sections),
                "load_patterns": len(model.load_patterns),
                "combinations": len(model.combinations),
            }
            return server_mod.format_ok(
                {
                    "usm_path": str(resolved),
                    "project": model.meta.project,
                    "units": model.meta.units,
                    "counts": counts,
                    "result_cases": server_mod._collect_result_cases(model),
                    "modal_count": len(model.results.modal) if model.results is not None else 0,
                }
            )
        except Exception as exc:
            return server_mod._error_payload(exc)

    tools["project_status"] = project_status
    tools["rhino_export_usm"] = rhino_export_usm
    tools["usm_validate"] = usm_validate
