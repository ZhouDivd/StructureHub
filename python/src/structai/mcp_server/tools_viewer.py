"""3D VTK/PySide6 viewer launch, offscreen rendering, and picking MCP tools."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from structai.mcp_server.state import McpSessionState


def register_viewer_tools(
    server: FastMCP,
    session: McpSessionState,
    tools: dict[str, Callable[..., dict[str, Any]]],
) -> None:
    """Register ``viewer_open``, ``viewer_render``, and ``viewer_get_pick`` tools."""

    @server.tool()
    def viewer_open(
        usm_path: str,
        mode: str = "deformed",
        case_name: str = "",
        background_color: str = "#11161f",
        enable_ipc: bool = True,
    ) -> dict[str, Any]:
        """Launch the detached StructAI 3D VTK/PySide6 viewer on a USM file."""
        from structai.mcp_server import server as server_mod

        try:
            resolved_usm = server_mod._require_existing_file(usm_path, "USM JSON")
            resolved_mode = server_mod.ViewerMode(mode).value
            cmd = [
                server_mod.sys.executable,
                "-m",
                "structai.viewer",
                str(resolved_usm),
                "--mode",
                resolved_mode,
                "--background",
                background_color,
            ]
            if case_name:
                cmd.extend(["--case", case_name])
            if enable_ipc:
                cmd.append("--ipc")

            proc = server_mod.subprocess.Popen(
                cmd,
                stdin=server_mod.subprocess.DEVNULL,
                stdout=server_mod.subprocess.DEVNULL,
                stderr=server_mod.subprocess.DEVNULL,
            )
            session.viewer_pid = proc.pid
            session.active_usm_path = str(resolved_usm)
            return server_mod.format_ok(
                {
                    "pid": proc.pid,
                    "cmd": cmd,
                    "mode": resolved_mode,
                    "usm_path": str(resolved_usm),
                    "enable_ipc": enable_ipc,
                }
            )
        except Exception as exc:
            return server_mod._error_payload(exc)

    @server.tool()
    def viewer_render(
        usm_path: str,
        output_path: str,
        mode: str = "deformed",
        case_name: str = "",
        component: str = "m3",
        camera: str = "iso",
        background_color: str = "white",
        single_line: bool = True,
        show_areas: bool = True,
        multiview: bool = False,
        animate: bool = False,
        title: str = "",
    ) -> dict[str, Any]:
        """Headlessly render a USM snapshot, 2x2 multiview PNG, or deformed MP4/GIF animation."""
        from structai.mcp_server import server as server_mod

        try:
            if not output_path or not output_path.strip():
                raise ValueError("output_path must not be empty.")
            resolved_usm = server_mod._require_existing_file(usm_path, "USM JSON")
            model = server_mod.load_usm(resolved_usm)
            resolved_case = case_name
            if not resolved_case and model.results is not None:
                resolved_case = server_mod.resolve_default_case(model, "")

            options = server_mod.DisplayOptions(
                mode=server_mod.ViewerMode(mode),
                case_name=resolved_case,
                force_component=server_mod.ForceComponent(component),
                camera_preset=server_mod.CameraPreset(camera),
                background_color=server_mod.resolve_background_color(background_color),
                single_line_contours=single_line,
                show_areas=show_areas,
            )

            out_target = Path(output_path).resolve()
            if multiview:
                rendered = server_mod.render_multiview_grid(
                    model, out_target, options=options, title=title
                )
            elif animate:
                rendered = server_mod.render_deformed_animation(
                    model, out_target, options=options, title=title
                )
            else:
                rendered = server_mod.render_snapshot(
                    model, out_target, options=options, title=title
                )

            rendered_path = Path(rendered).resolve()
            session.active_usm_path = str(resolved_usm)
            return server_mod.format_ok(
                {
                    "output_path": str(rendered_path),
                    "size_bytes": rendered_path.stat().st_size,
                    "mode": options.mode.value,
                    "case_name": options.case_name,
                }
            )
        except Exception as exc:
            return server_mod._error_payload(exc)

    @server.tool()
    def viewer_get_pick(
        ipc_port: int = 0,
        pick_file: str = "",
    ) -> dict[str, Any]:
        """Read the latest VTK PickEvent from a pick file, viewer IPC port, or session state."""
        from structai.mcp_server import server as server_mod

        try:
            if pick_file and Path(pick_file).is_file():
                return server_mod._read_pick_file(Path(pick_file), "pick_file", session)
            if ipc_port > 0:
                return server_mod._query_viewer_ipc_ping(ipc_port, session)
            if session.pick_state_path and Path(session.pick_state_path).is_file():
                return server_mod._read_pick_file(
                    Path(session.pick_state_path), "session_pick_state", session
                )
            return server_mod.format_ok({"picked": False, "message": "No active pick event."})
        except Exception as exc:
            return server_mod._error_payload(exc)

    tools["viewer_open"] = viewer_open
    tools["viewer_render"] = viewer_render
    tools["viewer_get_pick"] = viewer_get_pick
