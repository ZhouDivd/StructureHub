"""Session state and workspace environment inspection for ``structai-mcp``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from structai.abaqus.runner import find_abaqus_executable
from structai.runners.etabs_cli import _discover_etabs_exe
from structai.runners.gh_bridge import verify_gh_plugin_installed
from structai.runners.rhino_bridge import _discover_rhino_bin_dir

_DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[4]


class WorkspaceStatus(BaseModel):
    """Availability of StructAI tools, solvers, plugins, and recent outputs."""

    repo_root: str
    etabs_exe: str
    etabs_available: bool
    abaqus_exe: str | None = None
    abaqus_available: bool
    gh_plugin_installed: bool
    rhino_dll_dir: str
    rhino_dll_built: bool
    active_usm_path: str | None = None
    last_handoff_path: str | None = None
    last_vtu_path: str | None = None
    last_abaqus_summary_path: str | None = None
    last_report_docx: str | None = None
    viewer_pid: int | None = None
    viewer_ipc_port: int | None = None
    output_files_summary: dict[str, list[str]] = Field(default_factory=dict)


@dataclass
class McpSessionState:
    """In-memory session pointers updated across sequential MCP tool calls."""

    repo_root: Path = _DEFAULT_REPO_ROOT
    active_usm_path: str | None = None
    last_handoff_path: str | None = None
    last_vtu_path: str | None = None
    last_abaqus_summary_path: str | None = None
    last_report_dir: str | None = None
    last_report_docx: str | None = None
    viewer_pid: int | None = None
    viewer_ipc_port: int | None = None
    pick_state_path: str | None = None


def _collect_recent_files(output_dir: Path, pattern: str, limit: int = 8) -> list[str]:
    if not output_dir.is_dir():
        return []
    matches = sorted(
        output_dir.rglob(pattern),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return [str(p) for p in matches[:limit]]


def inspect_workspace_status(
    workspace_dir: str | Path | None = None,
    session: McpSessionState | None = None,
) -> WorkspaceStatus:
    """Inspect local C#/.NET binaries, Abaqus 2025, GH1 plugin, and recent outputs."""
    root = Path(workspace_dir).resolve() if workspace_dir else _DEFAULT_REPO_ROOT
    etabs_exe = _discover_etabs_exe()
    etabs_ok = etabs_exe.is_file()

    try:
        abaqus_exe_path = find_abaqus_executable()
        abaqus_exe = str(abaqus_exe_path)
        abaqus_ok = abaqus_exe_path.is_file()
    except FileNotFoundError:
        abaqus_exe = None
        abaqus_ok = False

    rhino_dir = _discover_rhino_bin_dir()
    rhino_ok = (rhino_dir / "StructAI.Rhino.dll").is_file() and (
        rhino_dir / "StructAI.Core.dll"
    ).is_file()

    try:
        gh_ok = bool(verify_gh_plugin_installed())
    except Exception:
        gh_ok = False

    out_dir = root / "output"
    summary: dict[str, list[str]] = {
        "usm_files": (
            _collect_recent_files(out_dir, "*.usm", limit=6)
            + _collect_recent_files(out_dir, "*.json", limit=6)
        )[:6],
        "abaqus_vtu": _collect_recent_files(out_dir, "*.vtu", limit=4),
        "report_docx": _collect_recent_files(out_dir, "*.docx", limit=4),
    }

    sess = session or McpSessionState(repo_root=root)
    return WorkspaceStatus(
        repo_root=str(root),
        etabs_exe=str(etabs_exe),
        etabs_available=etabs_ok,
        abaqus_exe=abaqus_exe,
        abaqus_available=abaqus_ok,
        gh_plugin_installed=gh_ok,
        rhino_dll_dir=str(rhino_dir),
        rhino_dll_built=rhino_ok,
        active_usm_path=sess.active_usm_path,
        last_handoff_path=sess.last_handoff_path,
        last_vtu_path=sess.last_vtu_path,
        last_abaqus_summary_path=sess.last_abaqus_summary_path,
        last_report_docx=sess.last_report_docx,
        viewer_pid=sess.viewer_pid,
        viewer_ipc_port=sess.viewer_ipc_port,
        output_files_summary=summary,
    )


def format_ok(data: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    """Build a uniform success payload for MCP tool responses."""
    payload: dict[str, Any] = {"ok": True}
    if data:
        payload.update(data)
    payload.update(extra)
    return payload


__all__ = [
    "McpSessionState",
    "WorkspaceStatus",
    "format_ok",
    "inspect_workspace_status",
]
