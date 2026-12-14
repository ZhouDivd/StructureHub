"""FastMCP orchestration server (``structai-mcp``) exposing 12 high-level engineering tools."""

from __future__ import annotations

import json
import re
import socket
import subprocess  # noqa: F401 - re-exported on server_mod for tools_* & tests
import sys  # noqa: F401 - re-exported on server_mod for tools_* & tests
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from structai.abaqus.handoff import (
    JointHandoffSpec,
    JointType,  # noqa: F401
    extract_joint_handoff,
    load_handoff_spec,  # noqa: F401
    save_handoff_spec,  # noqa: F401
    select_critical_joint,
)
from structai.abaqus.jgj7 import (
    Jgj7ComparisonReport,  # noqa: F401
    compare_abaqus_vs_jgj7,  # noqa: F401
    format_jgj7_markdown,  # noqa: F401
)
from structai.abaqus.odb_export import load_abaqus_result_summary  # noqa: F401
from structai.abaqus.runner import AbaqusJointRunner  # noqa: F401
from structai.codes import (
    StructureSystem,  # noqa: F401
    run_code_checks,  # noqa: F401
)
from structai.mcp_server.state import (
    McpSessionState,
    format_ok,
    inspect_workspace_status,  # noqa: F401
)
from structai.mcp_server.tools_abaqus import register_abaqus_tools
from structai.mcp_server.tools_etabs import register_etabs_tools
from structai.mcp_server.tools_model import register_model_tools
from structai.mcp_server.tools_report import register_report_tools
from structai.mcp_server.tools_viewer import register_viewer_tools
from structai.report import generate_calculation_book  # noqa: F401
from structai.run_manifest import (
    find_manifest_for_usm,  # noqa: F401
    load_manifest,  # noqa: F401
)
from structai.runners.etabs_cli import EtabsCliRunner  # noqa: F401
from structai.runners.rhino_bridge import (
    DEFAULT_STAGE_ROOT,  # noqa: F401
    build_export_csharp_script,  # noqa: F401
    stage_rhino_assemblies,  # noqa: F401
)
from structai.usm import UsmModel, assert_valid_usm, load_usm
from structai.viewer.render import (
    render_deformed_animation,  # noqa: F401
    render_multiview_grid,  # noqa: F401
    render_snapshot,  # noqa: F401
)
from structai.viewer.state import (
    CameraPreset,  # noqa: F401
    DisplayOptions,  # noqa: F401
    ForceComponent,  # noqa: F401
    PickEvent,
    ViewerMode,  # noqa: F401
    resolve_background_color,  # noqa: F401
    resolve_default_case,  # noqa: F401
)
from structai.viewer.submodel import (
    render_abaqus_joint_snapshot,  # noqa: F401
    render_global_local_comparison,  # noqa: F401
)

TOOL_NAMES: tuple[str, ...] = (
    "project_status",
    "rhino_export_usm",
    "usm_validate",
    "etabs_push",
    "etabs_run_and_pull",
    "viewer_open",
    "viewer_render",
    "viewer_get_pick",
    "node_handoff",
    "abaqus_node_run",
    "code_check",
    "build_report",
)


def _error_payload(exc: Exception) -> dict[str, Any]:
    return {"ok": False, "error": str(exc)}


def _sanitize_ascii_stem(raw: str, fallback: str = "etabs_model") -> str:
    ascii_only = raw.encode("ascii", errors="ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", ascii_only).strip("_")
    return cleaned or fallback


def _collect_result_cases(model: UsmModel) -> list[str]:
    if model.results is None:
        return []
    ordered: list[str] = []
    seen: set[str] = set()
    for mapping in (
        model.results.base_reactions,
        model.results.node_displacements,
        model.results.member_forces,
        model.results.story_drifts,
    ):
        for case_name in mapping:
            if case_name not in seen:
                seen.add(case_name)
                ordered.append(case_name)
    return ordered


def _require_existing_file(path_str: str, label: str = "File") -> Path:
    if not path_str or not path_str.strip():
        raise ValueError(f"{label} path must not be empty.")
    resolved = Path(path_str).resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"{label} not found: {resolved}")
    return resolved


def _read_pick_file(path: Path, source: str, session: McpSessionState) -> dict[str, Any]:
    pick = PickEvent.model_validate_json(path.read_text(encoding="utf-8"))
    resolved = str(path.resolve())
    session.pick_state_path = resolved
    picked = pick.object_type != "none" and bool(pick.object_id)
    return format_ok(
        {
            "picked": picked,
            "source": source,
            "pick_file": resolved,
            "pick": pick.model_dump(),
        }
    )


def _query_viewer_ipc_ping(ipc_port: int, session: McpSessionState) -> dict[str, Any]:
    with socket.create_connection(("127.0.0.1", int(ipc_port)), timeout=2.0) as conn:
        conn.sendall(b'{"action":"ping"}\n')
        raw_line = conn.makefile("r", encoding="utf-8").readline().strip()
    if not raw_line:
        raise RuntimeError(f"Viewer IPC on 127.0.0.1:{ipc_port} closed connection without response.")
    resp = json.loads(raw_line)
    session.viewer_ipc_port = int(ipc_port)

    payload = resp.get("payload", {}) if isinstance(resp, dict) else {}
    pick_data = payload.get("pick") if isinstance(payload, dict) else None
    if isinstance(pick_data, dict):
        pick = PickEvent.model_validate(pick_data)
        return format_ok(
            {
                "picked": pick.object_type != "none" and bool(pick.object_id),
                "source": "ipc",
                "ipc_port": int(ipc_port),
                "pick": pick.model_dump(),
                "ipc_response": resp,
            }
        )
    return format_ok(
        {
            "picked": False,
            "source": "ipc",
            "ipc_port": int(ipc_port),
            "ipc_response": resp,
            "message": "Viewer IPC responded to ping; no pick event payload.",
        }
    )


def _load_spec_and_optional_usm(
    in_path: Path,
    *,
    node_id: str,
    case_name: str,
    joint_type: str,
    session: McpSessionState,
) -> tuple[JointHandoffSpec, UsmModel | None]:
    raw_data = json.loads(in_path.read_text(encoding="utf-8"))
    if not isinstance(raw_data, dict):
        raise ValueError(f"Expected JSON object in '{in_path}'.")

    if "stubs" in raw_data and "joint_type" in raw_data:
        spec = JointHandoffSpec.model_validate(raw_data)
        usm_model: UsmModel | None = None
        if session.active_usm_path and Path(session.active_usm_path).is_file():
            try:
                usm_model = load_usm(session.active_usm_path)
            except Exception:
                usm_model = None
        return spec, usm_model

    usm_model = UsmModel.model_validate(raw_data)
    assert_valid_usm(usm_model)
    resolved_node_id = node_id or select_critical_joint(usm_model, case_name)
    spec = extract_joint_handoff(
        usm_model,
        resolved_node_id,
        case_name=case_name,
        joint_type=joint_type or None,
    )
    session.active_usm_path = str(in_path)
    return spec, usm_model


def _register_tools(
    server: FastMCP,
    session: McpSessionState,
) -> dict[str, Callable[..., dict[str, Any]]]:
    tools: dict[str, Callable[..., dict[str, Any]]] = {}
    register_model_tools(server, session, tools)
    register_etabs_tools(server, session, tools)
    register_viewer_tools(server, session, tools)
    register_abaqus_tools(server, session, tools)
    register_report_tools(server, session, tools)
    return tools


def create_server(session: McpSessionState | None = None) -> tuple[FastMCP, McpSessionState]:
    """Create an isolated FastMCP server instance bound to ``session``."""
    sess = session if session is not None else McpSessionState()
    server = FastMCP("structai-mcp")
    _register_tools(server, sess)
    return server, sess


SESSION = McpSessionState()
mcp = FastMCP("structai-mcp")
_DEFAULT_TOOLS = _register_tools(mcp, SESSION)

project_status = _DEFAULT_TOOLS["project_status"]
rhino_export_usm = _DEFAULT_TOOLS["rhino_export_usm"]
usm_validate = _DEFAULT_TOOLS["usm_validate"]
etabs_push = _DEFAULT_TOOLS["etabs_push"]
etabs_run_and_pull = _DEFAULT_TOOLS["etabs_run_and_pull"]
viewer_open = _DEFAULT_TOOLS["viewer_open"]
viewer_render = _DEFAULT_TOOLS["viewer_render"]
viewer_get_pick = _DEFAULT_TOOLS["viewer_get_pick"]
node_handoff = _DEFAULT_TOOLS["node_handoff"]
abaqus_node_run = _DEFAULT_TOOLS["abaqus_node_run"]
code_check = _DEFAULT_TOOLS["code_check"]
build_report = _DEFAULT_TOOLS["build_report"]

__all__ = [
    "SESSION",
    "TOOL_NAMES",
    "abaqus_node_run",
    "build_report",
    "code_check",
    "create_server",
    "etabs_push",
    "etabs_run_and_pull",
    "mcp",
    "node_handoff",
    "project_status",
    "rhino_export_usm",
    "usm_validate",
    "viewer_get_pick",
    "viewer_open",
    "viewer_render",
]
