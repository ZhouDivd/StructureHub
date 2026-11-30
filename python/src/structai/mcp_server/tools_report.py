"""GB code checking and calculation book generation MCP tools."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from structai.mcp_server.state import McpSessionState


def register_report_tools(
    server: FastMCP,
    session: McpSessionState,
    tools: dict[str, Callable[..., dict[str, Any]]],
) -> None:
    """Register ``code_check`` and ``build_report`` tools."""

    @server.tool()
    def code_check(
        usm_path: str,
        structure_system: str = "",
        seismic_grade: int = 3,
        output_json_path: str = "",
    ) -> dict[str, Any]:
        """Run GB 50011 global checks and GB 50017 / GB 50010 member checks on a USM model."""
        from structai.mcp_server import server as server_mod

        try:
            resolved_usm = server_mod._require_existing_file(usm_path, "USM JSON")
            model = server_mod.load_usm(resolved_usm)
            sys_enum = (
                server_mod.StructureSystem(structure_system) if structure_system else None
            )
            report = server_mod.run_code_checks(
                model, system=sys_enum, seismic_grade=seismic_grade
            )

            saved_json_path: str | None = None
            if output_json_path and output_json_path.strip():
                out_json = Path(output_json_path).resolve()
                out_json.parent.mkdir(parents=True, exist_ok=True)
                out_json.write_text(report.model_dump_json(indent=2), encoding="utf-8")
                saved_json_path = str(out_json)

            session.active_usm_path = str(resolved_usm)
            return server_mod.format_ok(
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
            return server_mod._error_payload(exc)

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
        yjk_design_dir: str = "",
    ) -> dict[str, Any]:
        """Generate Chinese Markdown (.md) and Word (.docx) structural calculation books."""
        from structai.mcp_server import server as server_mod

        try:
            if not output_dir or not output_dir.strip():
                raise ValueError("output_dir must not be empty.")
            resolved_usm = server_mod._require_existing_file(usm_path, "USM JSON")
            model = server_mod.load_usm(resolved_usm)

            summary_candidate = abaqus_summary_path or session.last_abaqus_summary_path or ""
            handoff_candidate = handoff_spec_path or session.last_handoff_path or ""
            jgj7_report: server_mod.Jgj7ComparisonReport | None = None
            if summary_candidate and handoff_candidate:
                sum_path = Path(summary_candidate)
                spec_path = Path(handoff_candidate)
                if sum_path.is_file() and spec_path.is_file():
                    spec = server_mod.load_handoff_spec(spec_path)
                    abq_summary = server_mod.load_abaqus_result_summary(sum_path)
                    if spec.joint_type == server_mod.JointType.WELDED_HOLLOW_SPHERE:
                        jgj7_report = server_mod.compare_abaqus_vs_jgj7(
                            spec, abq_summary.model_dump()
                        )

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
                manifest = server_mod.load_manifest(
                    server_mod._require_existing_file(run_manifest_path, "Run manifest")
                )
            else:
                manifest = server_mod.find_manifest_for_usm(resolved_usm)

            resolved_yjk_dir: Path | None = None
            if yjk_design_dir and yjk_design_dir.strip():
                resolved_yjk_dir = Path(yjk_design_dir).resolve()
            elif (resolved_usm.parent / "design_results").is_dir():
                resolved_yjk_dir = (resolved_usm.parent / "design_results").resolve()

            bundle = server_mod.generate_calculation_book(
                model,
                out_dir,
                basename=basename or None,
                jgj7_report=jgj7_report,
                extra_images=extra_images,
                auto_render=auto_render,
                background_color=background_color,
                title=title,
                run_manifest=manifest,
                yjk_design_dir=resolved_yjk_dir,
            )

            session.active_usm_path = str(resolved_usm)
            session.last_report_dir = str(out_dir)
            session.last_report_docx = bundle.docx_path
            return server_mod.format_ok(bundle.model_dump())
        except Exception as exc:
            return server_mod._error_payload(exc)

    tools["code_check"] = code_check
    tools["build_report"] = build_report
