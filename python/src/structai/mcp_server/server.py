"""FastMCP orchestration server (``structai-mcp``) exposing 12 high-level engineering tools."""

from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from structai.abaqus.handoff import (
    JointHandoffSpec,
    JointType,
    extract_joint_handoff,
    load_handoff_spec,
    save_handoff_spec,
    select_critical_joint,
)
from structai.abaqus.jgj7 import Jgj7ComparisonReport, compare_abaqus_vs_jgj7, format_jgj7_markdown
from structai.abaqus.odb_export import load_abaqus_result_summary
from structai.abaqus.runner import AbaqusJointRunner
from structai.codes import StructureSystem, run_code_checks
from structai.mcp_server.state import McpSessionState, format_ok, inspect_workspace_status
from structai.report import generate_calculation_book
from structai.run_manifest import find_manifest_for_usm, load_manifest
from structai.runners.etabs_cli import EtabsCliRunner
from structai.runners.rhino_bridge import (
    DEFAULT_STAGE_ROOT,
    build_export_csharp_script,
    stage_rhino_assemblies,
)
from structai.usm import UsmModel, assert_valid_usm, load_usm
from structai.viewer.render import (
    render_deformed_animation,
    render_multiview_grid,
    render_snapshot,
)
from structai.viewer.state import (
    CameraPreset,
    DisplayOptions,
    ForceComponent,
    PickEvent,
    ViewerMode,
    resolve_background_color,
    resolve_default_case,
)
from structai.viewer.submodel import (
    render_abaqus_joint_snapshot,
    render_global_local_comparison,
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
    @server.tool()
    def project_status(workspace_dir: str = "") -> dict[str, Any]:
        """Inspect workspace binaries (ETABS, Abaqus 2025, Rhino/GH1) and session state."""
        try:
            status = inspect_workspace_status(workspace_dir or None, session)
            return format_ok(status.model_dump())
        except Exception as exc:
            return _error_payload(exc)

    @server.tool()
    def rhino_export_usm(
        output_usm_path: str,
        project_name: str = "RhinoExport",
        tolerance_m: float = 0.01,
        split_intersections: bool = False,
        stage_dir: str = "",
    ) -> dict[str, Any]:
        """Stage Rhino assemblies and emit a C# script for ``rhino-ai`` ``run_csharp``."""
        try:
            if not output_usm_path or not output_usm_path.strip():
                raise ValueError("output_usm_path must not be empty.")
            resolved_out = str(Path(output_usm_path).resolve())
            staged = stage_rhino_assemblies(stage_root=stage_dir or DEFAULT_STAGE_ROOT)
            script = build_export_csharp_script(
                resolved_out,
                project_name=project_name,
                tolerance_m=tolerance_m,
                split_intersections=split_intersections,
                staged_bin_dir=staged,
            )
            session.active_usm_path = resolved_out
            return format_ok(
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
            return _error_payload(exc)

    @server.tool()
    def usm_validate(usm_path: str) -> dict[str, Any]:
        """Load, schema-validate, and summarize a USM v0.1 JSON model."""
        try:
            resolved = _require_existing_file(usm_path, "USM JSON")
            model = load_usm(resolved)
            assert_valid_usm(model)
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
            return format_ok(
                {
                    "usm_path": str(resolved),
                    "project": model.meta.project,
                    "units": model.meta.units,
                    "counts": counts,
                    "result_cases": _collect_result_cases(model),
                    "modal_count": len(model.results.modal) if model.results is not None else 0,
                }
            )
        except Exception as exc:
            return _error_payload(exc)

    @server.tool()
    def etabs_push(
        usm_path: str,
        edb_path: str = "",
        keep_open: bool = False,
    ) -> dict[str, Any]:
        """Push a USM model into ETABS via ``structai-etabs.exe`` and save an ``.edb`` file."""
        try:
            resolved_usm = _require_existing_file(usm_path, "USM JSON")
            if edb_path and edb_path.strip():
                target_edb = Path(edb_path).resolve()
            else:
                stem_ascii = _sanitize_ascii_stem(resolved_usm.stem, fallback="etabs_model")
                target_edb = Path(r"C:\Temp\structai_run") / f"{stem_ascii}.edb"
            target_edb.parent.mkdir(parents=True, exist_ok=True)

            summary = EtabsCliRunner().push(resolved_usm, target_edb, keep_open=keep_open)
            session.active_usm_path = str(resolved_usm)
            return format_ok(summary.model_dump())
        except Exception as exc:
            return _error_payload(exc)

    @server.tool()
    def etabs_run_and_pull(
        usm_path: str,
        output_usm_path: str = "",
        edb_path: str = "",
        keep_open: bool = False,
        assert_equilibrium: bool = True,
    ) -> dict[str, Any]:
        """Run ETABS analysis on a USM model, pull results, and validate the output USM."""
        try:
            resolved_usm = _require_existing_file(usm_path, "USM JSON")
            out_usm = (
                Path(output_usm_path).resolve()
                if output_usm_path and output_usm_path.strip()
                else resolved_usm.with_name(f"{resolved_usm.stem}_results.json")
            )
            out_usm.parent.mkdir(parents=True, exist_ok=True)
            target_edb = Path(edb_path).resolve() if edb_path and edb_path.strip() else None
            if target_edb is not None:
                target_edb.parent.mkdir(parents=True, exist_ok=True)

            _model, summary = EtabsCliRunner().run(
                resolved_usm,
                out_usm,
                edb_path=target_edb,
                keep_open=keep_open,
                assert_equilibrium=assert_equilibrium,
            )
            session.active_usm_path = str(out_usm)
            return format_ok(summary.model_dump(), output_usm_path=str(out_usm))
        except Exception as exc:
            return _error_payload(exc)

    @server.tool()
    def viewer_open(
        usm_path: str,
        mode: str = "deformed",
        case_name: str = "",
        background_color: str = "#11161f",
        enable_ipc: bool = True,
    ) -> dict[str, Any]:
        """Launch the detached StructAI 3D VTK/PySide6 viewer on a USM file."""
        try:
            resolved_usm = _require_existing_file(usm_path, "USM JSON")
            resolved_mode = ViewerMode(mode).value
            cmd = [
                sys.executable,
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

            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            session.viewer_pid = proc.pid
            session.active_usm_path = str(resolved_usm)
            return format_ok(
                {
                    "pid": proc.pid,
                    "cmd": cmd,
                    "mode": resolved_mode,
                    "usm_path": str(resolved_usm),
                    "enable_ipc": enable_ipc,
                }
            )
        except Exception as exc:
            return _error_payload(exc)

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
        try:
            if not output_path or not output_path.strip():
                raise ValueError("output_path must not be empty.")
            resolved_usm = _require_existing_file(usm_path, "USM JSON")
            model = load_usm(resolved_usm)
            resolved_case = case_name
            if not resolved_case and model.results is not None:
                resolved_case = resolve_default_case(model, "")

            options = DisplayOptions(
                mode=ViewerMode(mode),
                case_name=resolved_case,
                force_component=ForceComponent(component),
                camera_preset=CameraPreset(camera),
                background_color=resolve_background_color(background_color),
                single_line_contours=single_line,
                show_areas=show_areas,
            )

            out_target = Path(output_path).resolve()
            if multiview:
                rendered = render_multiview_grid(model, out_target, options=options, title=title)
            elif animate:
                rendered = render_deformed_animation(model, out_target, options=options, title=title)
            else:
                rendered = render_snapshot(model, out_target, options=options, title=title)

            rendered_path = Path(rendered).resolve()
            session.active_usm_path = str(resolved_usm)
            return format_ok(
                {
                    "output_path": str(rendered_path),
                    "size_bytes": rendered_path.stat().st_size,
                    "mode": options.mode.value,
                    "case_name": options.case_name,
                }
            )
        except Exception as exc:
            return _error_payload(exc)

    @server.tool()
    def viewer_get_pick(
        ipc_port: int = 0,
        pick_file: str = "",
    ) -> dict[str, Any]:
        """Read the latest VTK PickEvent from a pick file, viewer IPC port, or session state."""
        try:
            if pick_file and Path(pick_file).is_file():
                return _read_pick_file(Path(pick_file), "pick_file", session)
            if ipc_port > 0:
                return _query_viewer_ipc_ping(ipc_port, session)
            if session.pick_state_path and Path(session.pick_state_path).is_file():
                return _read_pick_file(Path(session.pick_state_path), "session_pick_state", session)
            return format_ok({"picked": False, "message": "No active pick event."})
        except Exception as exc:
            return _error_payload(exc)

    @server.tool()
    def node_handoff(
        usm_path: str,
        output_spec_path: str = "",
        node_id: str = "",
        case_name: str = "",
        joint_type: str = "",
        stub_length_mm: float = 400.0,
    ) -> dict[str, Any]:
        """Extract a balanced N-mm-MPa Abaqus joint handoff spec from a USM model."""
        try:
            resolved_usm = _require_existing_file(usm_path, "USM JSON")
            model = load_usm(resolved_usm)
            resolved_node_id = node_id or select_critical_joint(model, case_name)
            spec = extract_joint_handoff(
                model,
                resolved_node_id,
                case_name=case_name,
                joint_type=joint_type or None,
                stub_length_mm=stub_length_mm,
            )
            spec_path = (
                Path(output_spec_path).resolve()
                if output_spec_path and output_spec_path.strip()
                else resolved_usm.parent / f"abaqus_{resolved_node_id}_handoff.json"
            )
            save_handoff_spec(spec, spec_path)
            session.active_usm_path = str(resolved_usm)
            session.last_handoff_path = str(spec_path)

            return format_ok(
                {
                    "handoff_path": str(spec_path),
                    "node_id": spec.node_id,
                    "joint_type": spec.joint_type.value,
                    "case_name": spec.case_name,
                    "stub_count": len(spec.stubs),
                    "anchor_stub_member_id": spec.anchor_stub_member_id,
                    "equilibrium": spec.equilibrium.model_dump(),
                    "geometry_params_mm": spec.geometry_params_mm,
                    "spec": spec.model_dump(),
                }
            )
        except Exception as exc:
            return _error_payload(exc)

    @server.tool()
    def abaqus_node_run(
        spec_or_usm_path: str,
        output_dir: str,
        node_id: str = "",
        case_name: str = "",
        joint_type: str = "",
        num_cpus: int = 2,
        render_comparison: bool = True,
        background_color: str = "white",
    ) -> dict[str, Any]:
        """Run headless Abaqus 2025 joint submodeling, JGJ 7 check, and VTU rendering."""
        try:
            if not output_dir or not output_dir.strip():
                raise ValueError("output_dir must not be empty.")
            in_path = _require_existing_file(spec_or_usm_path, "JointHandoffSpec or USM JSON")
            spec, usm_model = _load_spec_and_optional_usm(
                in_path,
                node_id=node_id,
                case_name=case_name,
                joint_type=joint_type,
                session=session,
            )

            out_dir = Path(output_dir).resolve()
            out_dir.mkdir(parents=True, exist_ok=True)
            run_res = AbaqusJointRunner(num_cpus=num_cpus).run(spec, out_dir)

            session.last_handoff_path = run_res.handoff_path
            session.last_vtu_path = run_res.vtu_path
            session.last_abaqus_summary_path = run_res.summary_path

            jgj7_md_path: str | None = None
            if run_res.jgj7_report is not None:
                md_target = out_dir / "jgj7_report.md"
                md_target.write_text(format_jgj7_markdown(run_res.jgj7_report), encoding="utf-8")
                jgj7_md_path = str(md_target)

            mises_png_path: str | None = None
            comparison_png_path: str | None = None
            if render_comparison:
                mises_png = render_abaqus_joint_snapshot(
                    run_res.vtu_path,
                    out_dir / "ws_joint_mises.png",
                    scalar="Mises_MPa",
                    background_color=background_color,
                    title=f"Abaqus 2025 节点 Mises 应力 ({spec.node_id})",
                )
                mises_png_path = str(Path(mises_png).resolve())
                if usm_model is not None:
                    has_disp = bool(usm_model.results and usm_model.results.node_displacements)
                    comp_opts = DisplayOptions(
                        mode=ViewerMode.DEFORMED if has_disp else ViewerMode.UTILIZATION,
                        case_name=spec.case_name,
                        background_color=resolve_background_color(background_color),
                        single_line_contours=True,
                    )
                    comp_png = render_global_local_comparison(
                        usm_model,
                        spec,
                        run_res.vtu_path,
                        out_dir / "global_local_comparison.png",
                        options=comp_opts,
                        scalar="Mises_MPa",
                        title=f"整体模型与 Abaqus 局部节点对比 ({spec.node_id})",
                    )
                    comparison_png_path = str(Path(comp_png).resolve())

            payload = run_res.model_dump()
            payload["jgj7_report_md_path"] = jgj7_md_path
            payload["mises_png_path"] = mises_png_path
            payload["comparison_png_path"] = comparison_png_path
            return format_ok(payload)
        except Exception as exc:
            return _error_payload(exc)

    @server.tool()
    def code_check(
        usm_path: str,
        structure_system: str = "",
        seismic_grade: int = 3,
        output_json_path: str = "",
    ) -> dict[str, Any]:
        """Run GB 50011 global checks and GB 50017 / GB 50010 member checks on a USM model."""
        try:
            resolved_usm = _require_existing_file(usm_path, "USM JSON")
            model = load_usm(resolved_usm)
            sys_enum = StructureSystem(structure_system) if structure_system else None
            report = run_code_checks(model, system=sys_enum, seismic_grade=seismic_grade)

            saved_json_path: str | None = None
            if output_json_path and output_json_path.strip():
                out_json = Path(output_json_path).resolve()
                out_json.parent.mkdir(parents=True, exist_ok=True)
                out_json.write_text(report.model_dump_json(indent=2), encoding="utf-8")
                saved_json_path = str(out_json)

            session.active_usm_path = str(resolved_usm)
            return format_ok(
                {
                    "overall_status": report.overall_status.value,
                    "structure_system": report.structure_system.value,
                    "counts": report.counts,
                    "max_drift_utilization": report.global_summary.max_drift_utilization,
                    "max_disp_ratio": report.global_summary.max_disp_ratio,
                    "exceedances": report.exceedances,
                    "governing_cases": report.governing_cases,
                    "output_json_path": saved_json_path,
                }
            )
        except Exception as exc:
            return _error_payload(exc)

    @server.tool()
    def build_report(
        usm_path: str,
        output_dir: str,
        basename: str = "",
        title: str = "",
        abaqus_summary_path: str = "",
        handoff_spec_path: str = "",
        extra_images_json: str = "",
        auto_render: bool = True,
        background_color: str = "white",
        run_manifest_path: str = "",
    ) -> dict[str, Any]:
        """Generate Chinese Markdown (.md) and Word (.docx) structural calculation books."""
        try:
            if not output_dir or not output_dir.strip():
                raise ValueError("output_dir must not be empty.")
            resolved_usm = _require_existing_file(usm_path, "USM JSON")
            model = load_usm(resolved_usm)

            summary_candidate = abaqus_summary_path or session.last_abaqus_summary_path or ""
            handoff_candidate = handoff_spec_path or session.last_handoff_path or ""
            jgj7_report: Jgj7ComparisonReport | None = None
            if summary_candidate and handoff_candidate:
                sum_path = Path(summary_candidate)
                spec_path = Path(handoff_candidate)
                if sum_path.is_file() and spec_path.is_file():
                    spec = load_handoff_spec(spec_path)
                    abq_summary = load_abaqus_result_summary(sum_path)
                    if spec.joint_type == JointType.WELDED_HOLLOW_SPHERE:
                        jgj7_report = compare_abaqus_vs_jgj7(spec, abq_summary.model_dump())

            extra_images: dict[str, str | Path] | None = None
            if extra_images_json and extra_images_json.strip():
                parsed = json.loads(extra_images_json)
                if not isinstance(parsed, dict):
                    raise ValueError(
                        "extra_images_json must decode to a JSON object mapping label -> path."
                    )
                extra_images = {str(k): str(v) for k, v in parsed.items()}

            out_dir = Path(output_dir).resolve()
            if run_manifest_path and run_manifest_path.strip():
                manifest = load_manifest(_require_existing_file(run_manifest_path, "Run manifest"))
            else:
                manifest = find_manifest_for_usm(resolved_usm)
            bundle = generate_calculation_book(
                model,
                out_dir,
                basename=basename or None,
                jgj7_report=jgj7_report,
                extra_images=extra_images,
                auto_render=auto_render,
                background_color=background_color,
                title=title,
                run_manifest=manifest,
            )

            session.active_usm_path = str(resolved_usm)
            session.last_report_dir = str(out_dir)
            session.last_report_docx = bundle.docx_path
            return format_ok(bundle.model_dump())
        except Exception as exc:
            return _error_payload(exc)

    return {
        "project_status": project_status,
        "rhino_export_usm": rhino_export_usm,
        "usm_validate": usm_validate,
        "etabs_push": etabs_push,
        "etabs_run_and_pull": etabs_run_and_pull,
        "viewer_open": viewer_open,
        "viewer_render": viewer_render,
        "viewer_get_pick": viewer_get_pick,
        "node_handoff": node_handoff,
        "abaqus_node_run": abaqus_node_run,
        "code_check": code_check,
        "build_report": build_report,
    }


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
