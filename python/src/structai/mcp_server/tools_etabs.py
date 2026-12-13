"""ETABS 22 push and analysis execution MCP tools."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from structai.mcp_server.state import McpSessionState


def register_etabs_tools(
    server: FastMCP,
    session: McpSessionState,
    tools: dict[str, Callable[..., dict[str, Any]]],
) -> None:
    """Register ``etabs_push`` and ``etabs_run_and_pull`` tools."""

    @server.tool()
    def etabs_push(
        usm_path: str,
        edb_path: str = "",
        keep_open: bool = False,
    ) -> dict[str, Any]:
        """Push a USM model into ETABS via ``structai-etabs.exe`` and save an ``.edb`` file."""
        from structai.mcp_server import server as server_mod
        from structai.project_paths import resolve_solver_subdir

        try:
            resolved_usm = server_mod._require_existing_file(usm_path, "USM JSON")
            if edb_path and edb_path.strip():
                final_edb = Path(edb_path).resolve()
            else:
                final_edb = (
                    resolve_solver_subdir(
                        "etabs", model_path=resolved_usm, stem=resolved_usm.stem
                    )
                    / f"{resolved_usm.stem}.edb"
                )
            final_edb.parent.mkdir(parents=True, exist_ok=True)

            summary = server_mod.EtabsCliRunner().push(
                resolved_usm, final_edb, keep_open=keep_open
            )
            session.active_usm_path = str(resolved_usm)
            return server_mod.format_ok(summary.model_dump(), edb_path=str(final_edb))
        except Exception as exc:
            return server_mod._error_payload(exc)

    @server.tool()
    def etabs_run_and_pull(
        usm_path: str,
        output_usm_path: str = "",
        edb_path: str = "",
        keep_open: bool = False,
        assert_equilibrium: bool = True,
    ) -> dict[str, Any]:
        """Run ETABS analysis on a USM model, pull results, and validate the output USM."""
        from structai.mcp_server import server as server_mod
        from structai.project_paths import resolve_solver_subdir

        try:
            resolved_usm = server_mod._require_existing_file(usm_path, "USM JSON")
            out_usm = (
                Path(output_usm_path).resolve()
                if output_usm_path and output_usm_path.strip()
                else resolved_usm.with_name(f"{resolved_usm.stem}_results.usm")
            )
            out_usm.parent.mkdir(parents=True, exist_ok=True)
            if edb_path and edb_path.strip():
                final_edb = Path(edb_path).resolve()
            else:
                final_edb = (
                    resolve_solver_subdir(
                        "etabs", model_path=resolved_usm, stem=resolved_usm.stem
                    )
                    / f"{resolved_usm.stem}.edb"
                )
            final_edb.parent.mkdir(parents=True, exist_ok=True)

            _model, summary = server_mod.EtabsCliRunner().run(
                resolved_usm,
                out_usm,
                edb_path=final_edb,
                keep_open=keep_open,
                assert_equilibrium=assert_equilibrium,
            )
            session.active_usm_path = str(out_usm)
            return server_mod.format_ok(
                summary.model_dump(),
                output_usm_path=str(out_usm),
                edb_path=str(final_edb),
            )
        except Exception as exc:
            return server_mod._error_payload(exc)

    tools["etabs_push"] = etabs_push
    tools["etabs_run_and_pull"] = etabs_run_and_pull
