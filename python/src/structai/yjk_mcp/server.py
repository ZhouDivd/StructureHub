"""Standalone FastMCP server (``yjk-mcp``) for YJK 8.1 headless workflow."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from structai.runners.yjk_bridge import export_ydb, find_yjk_cli
from structai.usm.schema import load_usm, save_usm
from structai.usm.validate import assert_valid_usm
from structai.yjk.out_parser import parse_yjk_output_dir, populate_usm_from_yjk_results
from structai.yjk.params import YjkPreprocessParams, save_yjk_params
from structai.yjk.runner import (
    DEFAULT_YJK_STAGE_ROOT,
    YjkRunner,
    discover_yjk_exe,
    is_yjk_launcher_running,
)

TOOL_NAMES: tuple[str, ...] = (
    "yjk_status",
    "yjk_configure_params",
    "yjk_export_ydb",
    "yjk_run_and_pull",
    "yjk_read_results",
)


@dataclass
class YjkMcpSessionState:
    active_usm_path: str | None = None
    last_ydb_path: str | None = None
    last_mapping_path: str | None = None
    last_design_dir: str | None = None
    last_output_usm_path: str | None = None
    last_params_dict: dict[str, Any] | None = None


def _ok(data: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": True}
    if data:
        out.update(data)
    if extra:
        out.update(extra)
    return out


def _err(exc: Exception) -> dict[str, Any]:
    return {"ok": False, "error": str(exc)}


def _sanitize_ascii_stem(raw: str, fallback: str = "yjk_model") -> str:
    ascii_only = raw.encode("ascii", errors="ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", ascii_only).strip("_")
    return cleaned or fallback


def _require_file(path_str: str, label: str = "File") -> Path:
    if not path_str or not path_str.strip():
        raise ValueError(f"{label} path must not be empty.")
    p = Path(path_str).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"{label} not found: {p}")
    return p


def _register_tools(
    server: FastMCP,
    session: YjkMcpSessionState,
) -> dict[str, Callable[..., dict[str, Any]]]:
    tools: dict[str, Callable[..., dict[str, Any]]] = {}

    @server.tool()
    def yjk_status() -> dict[str, Any]:
        """Inspect YJK 8.1 executable, YjkLauncher state, structai-yjk CLI, and staging dir."""
        try:
            yjk_exe = discover_yjk_exe()
            cli_exe = find_yjk_cli()
            launcher_running = is_yjk_launcher_running()
            return _ok({
                "yjk_exe": str(yjk_exe) if yjk_exe else "",
                "yjk_available": bool(yjk_exe and yjk_exe.is_file()),
                "yjk_launcher_running": launcher_running,
                "structai_yjk_cli": str(cli_exe) if cli_exe else "",
                "structai_yjk_cli_available": bool(cli_exe and cli_exe.is_file()),
                "stage_root": str(DEFAULT_YJK_STAGE_ROOT),
                "active_usm_path": session.active_usm_path,
                "last_ydb_path": session.last_ydb_path,
                "last_mapping_path": session.last_mapping_path,
                "last_design_dir": session.last_design_dir,
                "last_output_usm_path": session.last_output_usm_path,
            })
        except Exception as exc:
            return _err(exc)

    @server.tool()
    def yjk_configure_params(
        initial_params_json: str = "",
        output_json_path: str = "",
        interactive: bool = True,
    ) -> dict[str, Any]:
        """Open the YJK pre-processing parameter panel (or validate JSON) and return the configured dict."""
        try:
            init_obj = (
                YjkPreprocessParams.from_input(initial_params_json)
                if initial_params_json and initial_params_json.strip()
                else (
                    YjkPreprocessParams.from_input(session.last_params_dict)
                    if session.last_params_dict is not None
                    else YjkPreprocessParams()
                )
            )
            saved_path: str | None = None
            if interactive:
                from structai.viewer.yjk_params_dialog import launch_yjk_params_dialog

                out_p = Path(output_json_path).resolve() if output_json_path.strip() else None
                res_dict = launch_yjk_params_dialog(init_obj, output_json_path=out_p)
                if res_dict is None:
                    return _ok({"canceled": True, "params": None, "output_json_path": None})
                session.last_params_dict = res_dict
                if out_p is not None:
                    saved_path = str(out_p)
                return _ok({"canceled": False, "params": res_dict, "output_json_path": saved_path})

            res_dict = init_obj.model_dump()
            session.last_params_dict = res_dict
            if output_json_path and output_json_path.strip():
                saved_path = str(save_yjk_params(init_obj, output_json_path))
            return _ok({"canceled": False, "params": res_dict, "output_json_path": saved_path})
        except Exception as exc:
            return _err(exc)

    @server.tool()
    def yjk_export_ydb(
        usm_path: str,
        ydb_path: str = "",
        story_height_m: float = 0.0,
        write_loads: bool = True,
        params_json: str = "",
    ) -> dict[str, Any]:
        """Export a USM ``.json`` model into a YJK ``.ydb`` database and companion ID ``.mapping.json``."""
        from structai.project_paths import resolve_solver_subdir

        try:
            resolved_usm = _require_file(usm_path, "USM JSON")
            if ydb_path and ydb_path.strip():
                final_ydb = Path(ydb_path).resolve()
            else:
                final_ydb = (
                    resolve_solver_subdir("yjk", model_path=resolved_usm, stem=resolved_usm.stem)
                    / f"{resolved_usm.stem}.ydb"
                )
            final_ydb.parent.mkdir(parents=True, exist_ok=True)

            pre_params: Any = None
            if params_json and params_json.strip():
                pre_params = YjkPreprocessParams.from_input(params_json)
            elif session.last_params_dict is not None:
                pre_params = session.last_params_dict

            sh = story_height_m if story_height_m > 0.0 else None
            report = export_ydb(
                resolved_usm,
                final_ydb,
                story_height_m=sh,
                write_loads=write_loads,
                preprocess_params=pre_params,
            )
            session.active_usm_path = str(resolved_usm)
            session.last_ydb_path = report.output_ydb
            session.last_mapping_path = report.mapping_path
            return _ok(report.__dict__)
        except Exception as exc:
            return _err(exc)

    @server.tool()
    def yjk_run_and_pull(
        usm_path: str,
        output_usm_path: str = "",
        copy_design_dir: str = "",
        run_design: bool = True,
        story_height_m: float = 0.0,
        params_json: str = "",
        project_dir: str = "",
    ) -> dict[str, Any]:
        """Export USM -> YDB, run YJK 8.1 headless solve, parse ``设计结果\\*.out``, and save USM."""
        from structai.project_paths import resolve_solver_subdir

        try:
            resolved_usm = _require_file(usm_path, "USM JSON")
            out_usm = (
                Path(output_usm_path).resolve()
                if output_usm_path and output_usm_path.strip()
                else resolved_usm.with_name(f"{resolved_usm.stem}_yjk_results.usm")
            )
            copy_dir = (
                Path(copy_design_dir).resolve()
                if copy_design_dir and copy_design_dir.strip()
                else None
            )
            target_project_dir = (
                Path(project_dir).resolve()
                if project_dir and project_dir.strip()
                else resolve_solver_subdir("yjk", model_path=resolved_usm, stem=resolved_usm.stem)
            )
            pre_params: Any = None
            if params_json and params_json.strip():
                pre_params = YjkPreprocessParams.from_input(params_json)
            elif session.last_params_dict is not None:
                pre_params = session.last_params_dict
            sh = story_height_m if story_height_m > 0.0 else None

            _model, summary = YjkRunner().run(
                resolved_usm,
                out_usm,
                project_dir=target_project_dir,
                copy_design_dir=copy_dir,
                run_design=run_design,
                story_height_m=sh,
                preprocess_params=pre_params,
            )
            session.last_ydb_path = summary.ydb_path
            session.last_mapping_path = summary.mapping_path
            session.last_design_dir = summary.design_result_dir
            if not summary.ok:
                err_msg = "; ".join(summary.solver_errors[:5]) or "YJK 8.1 solver failed."
                payload = summary.model_dump()
                payload["error"] = err_msg
                payload["ok"] = False
                return payload
            session.active_usm_path = str(out_usm)
            session.last_output_usm_path = str(out_usm)
            return _ok(summary.model_dump())
        except Exception as exc:
            return _err(exc)

    @server.tool()
    def yjk_read_results(
        design_dir: str,
        usm_path: str = "",
        mapping_path: str = "",
        output_usm_path: str = "",
    ) -> dict[str, Any]:
        """Parse an existing YJK ``设计结果`` folder (wmass/wzq/wdisp/wwnl/wpj) into JSON/USM."""
        try:
            d_path = Path(design_dir).resolve()
            if not d_path.exists():
                raise FileNotFoundError(f"YJK output directory not found: {d_path}")

            parsed = parse_yjk_output_dir(d_path)
            payload: dict[str, Any] = {
                "design_dir": str(d_path),
                "concrete_unit_weight_kn_m3": parsed.concrete_unit_weight_kn_m3,
                "dead_mass_t": parsed.dead_mass_t,
                "live_mass_t": parsed.live_mass_t,
                "total_mass_t": parsed.total_mass_t,
                "modal_mass_x_pct": parsed.modal_mass_x_pct,
                "modal_mass_y_pct": parsed.modal_mass_y_pct,
                "torsion_period_ratio": parsed.torsion_period_ratio,
                "shear_weight_limit_pct": parsed.shear_weight_limit_pct,
                "min_shear_weight_x_pct": parsed.min_shear_weight_x_pct,
                "min_shear_weight_y_pct": parsed.min_shear_weight_y_pct,
                "min_stiffness_ratio_x": parsed.min_stiffness_ratio_x,
                "min_stiffness_ratio_y": parsed.min_stiffness_ratio_y,
                "min_stiff_weight_seismic_x": parsed.min_stiff_weight_seismic_x,
                "min_stiff_weight_seismic_y": parsed.min_stiff_weight_seismic_y,
                "min_stiff_weight_wind_x": parsed.min_stiff_weight_wind_x,
                "min_stiff_weight_wind_y": parsed.min_stiff_weight_wind_y,
                "floor_calc_rows": [r.model_dump() for r in parsed.floor_calc_rows],
                "overturning_checks": [o.model_dump() for o in parsed.overturning_checks],
                "modal": [m.model_dump() for m in parsed.modal],
                "base_reactions": {k: v.model_dump() for k, v in parsed.base_reactions.items()},
                "story_drifts": {
                    k: [item.model_dump() for item in v]
                    for k, v in parsed.story_drifts.items()
                },
                "column_force_elem_count": len(parsed.column_forces),
                "beam_force_elem_count": len(parsed.beam_forces),
                "concrete_design_count": len(parsed.design_checks),
                "warnings": parsed.warnings,
            }

            if usm_path and usm_path.strip():
                resolved_usm = _require_file(usm_path, "USM JSON")
                model = load_usm(resolved_usm)
                map_file: Path | None = None
                if mapping_path and mapping_path.strip():
                    map_file = _require_file(mapping_path, "YJK mapping JSON")
                elif session.last_mapping_path and Path(session.last_mapping_path).is_file():
                    map_file = Path(session.last_mapping_path)

                updated = populate_usm_from_yjk_results(model, parsed, mapping_path=map_file)
                assert_valid_usm(updated)
                out_usm = (
                    Path(output_usm_path).resolve()
                    if output_usm_path and output_usm_path.strip()
                    else resolved_usm.with_name(f"{resolved_usm.stem}_yjk_results.usm")
                )
                save_usm(updated, out_usm)
                session.active_usm_path = str(out_usm)
                session.last_output_usm_path = str(out_usm)
                payload["output_usm_path"] = str(out_usm)
                payload["member_force_case_counts"] = {
                    k: len(v)
                    for k, v in (updated.results.member_forces.items() if updated.results else ())
                }
            session.last_design_dir = str(d_path)
            return _ok(payload)
        except Exception as exc:
            return _err(exc)

    tools["yjk_status"] = yjk_status
    tools["yjk_configure_params"] = yjk_configure_params
    tools["yjk_export_ydb"] = yjk_export_ydb
    tools["yjk_run_and_pull"] = yjk_run_and_pull
    tools["yjk_read_results"] = yjk_read_results
    return tools


def create_server(session: YjkMcpSessionState | None = None) -> tuple[FastMCP, YjkMcpSessionState]:
    """Create an isolated FastMCP ``yjk-mcp`` instance bound to ``session``."""
    sess = session if session is not None else YjkMcpSessionState()
    server = FastMCP("yjk-mcp")
    _register_tools(server, sess)
    return server, sess


SESSION = YjkMcpSessionState()
mcp = FastMCP("yjk-mcp")
_DEFAULT_TOOLS = _register_tools(mcp, SESSION)

yjk_status = _DEFAULT_TOOLS["yjk_status"]
yjk_configure_params = _DEFAULT_TOOLS["yjk_configure_params"]
yjk_export_ydb = _DEFAULT_TOOLS["yjk_export_ydb"]
yjk_run_and_pull = _DEFAULT_TOOLS["yjk_run_and_pull"]
yjk_read_results = _DEFAULT_TOOLS["yjk_read_results"]

__all__ = [
    "SESSION",
    "TOOL_NAMES",
    "create_server",
    "mcp",
    "yjk_configure_params",
    "yjk_export_ydb",
    "yjk_read_results",
    "yjk_run_and_pull",
    "yjk_status",
]
