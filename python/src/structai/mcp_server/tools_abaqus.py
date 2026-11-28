"""Abaqus 2025 joint handoff and headless submodel execution MCP tools."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from structai.mcp_server.state import McpSessionState


def register_abaqus_tools(
    server: FastMCP,
    session: McpSessionState,
    tools: dict[str, Callable[..., dict[str, Any]]],
) -> None:
    """Register ``node_handoff`` and ``abaqus_node_run`` tools."""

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
        from structai.mcp_server import server as server_mod

        try:
            resolved_usm = server_mod._require_existing_file(usm_path, "USM JSON")
            model = server_mod.load_usm(resolved_usm)
            resolved_node_id = node_id or server_mod.select_critical_joint(model, case_name)
            spec = server_mod.extract_joint_handoff(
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
            server_mod.save_handoff_spec(spec, spec_path)
            session.active_usm_path = str(resolved_usm)
            session.last_handoff_path = str(spec_path)

            return server_mod.format_ok(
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
            return server_mod._error_payload(exc)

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
        from structai.mcp_server import server as server_mod

        try:
            if not output_dir or not output_dir.strip():
                raise ValueError("output_dir must not be empty.")
            in_path = server_mod._require_existing_file(
                spec_or_usm_path, "JointHandoffSpec or USM JSON"
            )
            spec, usm_model = server_mod._load_spec_and_optional_usm(
                in_path,
                node_id=node_id,
                case_name=case_name,
                joint_type=joint_type,
                session=session,
            )

            out_dir = Path(output_dir).resolve()
            out_dir.mkdir(parents=True, exist_ok=True)
            run_res = server_mod.AbaqusJointRunner(num_cpus=num_cpus).run(spec, out_dir)

            session.last_handoff_path = run_res.handoff_path
            session.last_vtu_path = run_res.vtu_path
            session.last_abaqus_summary_path = run_res.summary_path

            jgj7_md_path: str | None = None
            if run_res.jgj7_report is not None:
                md_target = out_dir / "jgj7_report.md"
                md_target.write_text(
                    server_mod.format_jgj7_markdown(run_res.jgj7_report), encoding="utf-8"
                )
                jgj7_md_path = str(md_target)

            mises_png_path: str | None = None
            comparison_png_path: str | None = None
            if render_comparison:
                mises_png = server_mod.render_abaqus_joint_snapshot(
                    run_res.vtu_path,
                    out_dir / "ws_joint_mises.png",
                    scalar="Mises_MPa",
                    background_color=background_color,
                    title=f"Abaqus 2025 节点 Mises 应力 ({spec.node_id})",
                )
                mises_png_path = str(Path(mises_png).resolve())
                if usm_model is not None:
                    has_disp = bool(usm_model.results and usm_model.results.node_displacements)
                    comp_opts = server_mod.DisplayOptions(
                        mode=(
                            server_mod.ViewerMode.DEFORMED
                            if has_disp
                            else server_mod.ViewerMode.UTILIZATION
                        ),
                        case_name=spec.case_name,
                        background_color=server_mod.resolve_background_color(background_color),
                        single_line_contours=True,
                    )
                    comp_png = server_mod.render_global_local_comparison(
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
            return server_mod.format_ok(payload)
        except Exception as exc:
            return server_mod._error_payload(exc)

    tools["node_handoff"] = node_handoff
    tools["abaqus_node_run"] = abaqus_node_run
