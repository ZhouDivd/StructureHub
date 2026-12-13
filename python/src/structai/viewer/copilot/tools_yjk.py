"""YJK 8.1 (盈建科) YDB export, headless solve, and result-reading Copilot tools."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from structai.project_paths import resolve_project_dir, resolve_solver_subdir
from structai.viewer.copilot.tools import (
    CopilotHost,
    ToolOutcome,
    ToolRegistry,
    ToolSpec,
    _require_model,
)


def _stage_active_usm(host: CopilotHost, usm_path_arg: str | None) -> tuple[Path, str]:
    from structai.usm.schema import save_usm

    raw = str(usm_path_arg or "").strip()
    if raw:
        resolved = Path(raw).resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"USM file not found: {resolved}")
        return resolved, resolved.stem

    model = _require_model(host)
    model_path = host.get_model_path()
    raw_stem = (
        Path(model_path).stem
        if model_path is not None
        else (getattr(getattr(model, "meta", None), "project", None) or "yjk_model")
    )
    stem = re.sub(r'[<>:"/\\|?*]+', "_", str(raw_stem)).strip() or "yjk_model"
    edit_sess = host.get_edit_session()
    is_dirty = bool(getattr(edit_sess, "dirty", False)) if edit_sess is not None else False
    if model_path is not None:
        resolved_model = Path(model_path).resolve()
        if resolved_model.is_file() and not is_dirty:
            return resolved_model, resolved_model.stem
        resolved_model.parent.mkdir(parents=True, exist_ok=True)
        save_usm(model, resolved_model)
        return resolved_model, resolved_model.stem

    get_dir_fn = getattr(host, "get_project_output_dir", None)
    explicit_dir = get_dir_fn() if callable(get_dir_fn) else None
    proj_dir = resolve_project_dir(explicit_dir=explicit_dir, fallback_name=stem)
    saved_path = proj_dir / f"{stem}.usm"
    saved_path.parent.mkdir(parents=True, exist_ok=True)
    save_usm(model, saved_path)
    return saved_path, stem


def _parse_yjk_params(args: dict[str, Any]) -> Any:
    from structai.yjk.params import YjkPreprocessParams

    params_obj = args.get("params")
    params_json = args.get("params_json")
    if isinstance(params_obj, dict) and params_obj:
        return YjkPreprocessParams.from_input(params_obj)
    if isinstance(params_obj, str) and params_obj.strip():
        return YjkPreprocessParams.from_input(params_obj)
    if isinstance(params_json, str) and params_json.strip():
        return YjkPreprocessParams.from_input(params_json)
    return None


def _handle_yjk_status(_host: CopilotHost, _args: dict[str, Any]) -> ToolOutcome:
    from structai.runners.yjk_bridge import find_yjk_cli
    from structai.yjk.runner import (
        DEFAULT_YJK_STAGE_ROOT,
        discover_yjk_exe,
        is_yjk_launcher_running,
    )

    yjk_exe = discover_yjk_exe()
    cli_exe = find_yjk_cli()
    launcher_running = is_yjk_launcher_running()
    yjk_ok = bool(yjk_exe and yjk_exe.is_file())
    cli_ok = bool(cli_exe and cli_exe.is_file())
    data = {
        "yjk_exe": str(yjk_exe) if yjk_exe else "",
        "yjk_available": yjk_ok,
        "yjk_launcher_running": launcher_running,
        "structai_yjk_cli": str(cli_exe) if cli_exe else "",
        "structai_yjk_cli_available": cli_ok,
        "stage_root": str(DEFAULT_YJK_STAGE_ROOT),
    }
    return ToolOutcome(
        ok=True,
        summary=(
            f"YJK CLI available={cli_ok}, YJK 8.1 exe available={yjk_ok}, "
            f"YjkLauncher running={launcher_running}."
        ),
        data=data,
    )


def _handle_yjk_export_ydb(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.runners.yjk_bridge import export_ydb

    usm_file, stem = _stage_active_usm(host, args.get("usm_path"))
    raw_ydb = str(args.get("ydb_path") or "").strip()
    if raw_ydb:
        requested_ydb = Path(raw_ydb).resolve()
    else:
        get_dir_fn = getattr(host, "get_project_output_dir", None)
        explicit_dir = get_dir_fn() if callable(get_dir_fn) else None
        requested_ydb = (
            resolve_solver_subdir(
                "yjk",
                model_path=host.get_model_path(),
                explicit_project_dir=explicit_dir,
                stem=stem,
            )
            / f"{stem}.ydb"
        )

    requested_ydb.parent.mkdir(parents=True, exist_ok=True)
    sh = float(args["story_height_m"]) if args.get("story_height_m") else None
    write_loads = bool(args.get("write_loads", True))
    pre_params = _parse_yjk_params(args)

    report = export_ydb(
        usm_file,
        requested_ydb,
        story_height_m=sh,
        write_loads=write_loads,
        preprocess_params=pre_params,
    )

    final_ydb = Path(report.output_ydb) if report.output_ydb else requested_ydb
    final_mapping = Path(report.mapping_path) if report.mapping_path else None

    data = {
        "ok": report.ok,
        "input_usm": str(usm_file),
        "staged_ydb": report.output_ydb,
        "output_ydb": str(final_ydb),
        "mapping_path": str(final_mapping) if final_mapping is not None else "",
        "story_count": report.story_count,
        "joint_count": report.joint_count,
        "column_count": report.column_count,
        "beam_count": report.beam_count,
        "brace_count": report.brace_count,
        "wall_count": report.wall_count,
        "slab_count": report.slab_count,
        "section_count": report.section_count,
        "load_count": report.load_count,
        "warnings": list(report.warnings),
    }
    return ToolOutcome(
        ok=bool(report.ok),
        summary=(
            f"Exported YJK `.ydb` to `{final_ydb}` "
            f"(stories={report.story_count}, joints={report.joint_count}, "
            f"cols={report.column_count}, beams={report.beam_count}, "
            f"sections={report.section_count}, loads={report.load_count})."
        ),
        data=data,
        undoable=False,
    )


def _handle_yjk_run_and_pull(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.yjk.runner import YjkRunner

    usm_file, stem = _stage_active_usm(host, args.get("usm_path"))
    get_dir_fn = getattr(host, "get_project_output_dir", None)
    host_proj_dir = get_dir_fn() if callable(get_dir_fn) else None
    model_path = host.get_model_path()
    model_stem = Path(model_path).stem if model_path is not None else stem

    raw_proj_dir = str(args.get("project_dir") or "").strip()
    if raw_proj_dir:
        proj_dir = Path(raw_proj_dir).resolve()
    else:
        proj_dir = resolve_solver_subdir(
            "yjk",
            model_path=model_path,
            explicit_project_dir=host_proj_dir,
            stem=model_stem,
        )

    raw_out = str(args.get("output_usm_path") or "").strip()
    if raw_out:
        out_usm = Path(raw_out).resolve()
    elif model_path is not None:
        orig = Path(model_path)
        out_usm = orig.with_name(f"{orig.stem}_yjk_results.usm")
    else:
        base_dir = resolve_project_dir(explicit_dir=host_proj_dir, fallback_name=model_stem)
        out_usm = base_dir / f"{model_stem}_yjk_results.usm"
    out_usm.parent.mkdir(parents=True, exist_ok=True)

    raw_copy_dir = str(args.get("copy_design_dir") or "").strip()
    copy_dir = Path(raw_copy_dir).resolve() if raw_copy_dir else None
    sh = float(args["story_height_m"]) if args.get("story_height_m") else None
    run_design = bool(args.get("run_design", True))
    pre_params = _parse_yjk_params(args)

    _model, summary = YjkRunner().run(
        usm_file,
        out_usm,
        project_dir=proj_dir,
        copy_design_dir=copy_dir,
        run_design=run_design,
        story_height_m=sh,
        preprocess_params=pre_params,
    )

    load_fn = getattr(host, "load_usm_file", None)
    if summary.ok and callable(load_fn) and out_usm.is_file():
        load_fn(out_usm)

    summary_data = summary.model_dump()
    if not summary.ok:
        err_preview = (
            "; ".join(summary.solver_errors[:5])
            or "YJK 8.1 solver produced no design outputs."
        )
        return ToolOutcome(
            ok=False,
            summary=f"YJK 8.1 solver failed (elapsed={summary.elapsed_s:.1f}s): {err_preview}",
            data=summary_data,
            undoable=False,
        )
    return ToolOutcome(
        ok=True,
        summary=(
            f"Completed YJK 8.1 headless solve -> `{out_usm}` "
            f"(project_dir=`{summary.project_dir or proj_dir}`, elapsed={summary.elapsed_s:.1f}s)."
        ),
        data=summary_data,
        undoable=False,
    )


def _handle_yjk_read_results(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.usm.schema import save_usm
    from structai.usm.validate import assert_valid_usm
    from structai.yjk.out_parser import parse_yjk_output_dir, populate_usm_from_yjk_results

    raw_dir = str(args.get("design_dir") or "").strip()
    if not raw_dir:
        raise ValueError("design_dir is required.")
    d_path = Path(raw_dir).resolve()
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
        "modal": [m.model_dump() for m in parsed.modal],
        "base_reactions": {k: v.model_dump() for k, v in parsed.base_reactions.items()},
        "story_drifts": {k: [item.model_dump() for item in v] for k, v in parsed.story_drifts.items()},
        "column_force_elem_count": len(parsed.column_forces),
        "beam_force_elem_count": len(parsed.beam_forces),
        "concrete_design_count": len(parsed.design_checks),
        "warnings": list(parsed.warnings),
    }

    if args.get("apply_to_active_model"):
        model = _require_model(host)
        raw_map = str(args.get("mapping_path") or "").strip()
        map_file = Path(raw_map).resolve() if raw_map else None
        if map_file is not None and not map_file.is_file():
            raise FileNotFoundError(f"YJK mapping JSON not found: {map_file}")

        updated = populate_usm_from_yjk_results(model, parsed, mapping_path=map_file)
        assert_valid_usm(updated)
        raw_out = str(args.get("output_usm_path") or "").strip()
        if raw_out:
            out_usm = Path(raw_out).resolve()
        else:
            model_path = host.get_model_path()
            get_dir_fn = getattr(host, "get_project_output_dir", None)
            explicit_dir = get_dir_fn() if callable(get_dir_fn) else None
            stem = Path(model_path).stem if model_path is not None else "yjk_model"
            out_dir = resolve_project_dir(
                model_path=model_path,
                explicit_dir=explicit_dir,
                fallback_name=stem,
            )
            out_usm = out_dir / f"{stem}_yjk_results.usm"
        out_usm.parent.mkdir(parents=True, exist_ok=True)
        save_usm(updated, out_usm)
        load_fn = getattr(host, "load_usm_file", None)
        if callable(load_fn) and out_usm.is_file():
            load_fn(out_usm)
        payload["output_usm_path"] = str(out_usm)

    return ToolOutcome(
        ok=True,
        summary=(
            f"Parsed YJK results in `{d_path}` (modes={len(parsed.modal)}, "
            f"col_elems={len(parsed.column_forces)}, beam_elems={len(parsed.beam_forces)}, "
            f"design_checks={len(parsed.design_checks)})."
        ),
        data=payload,
    )


def _handle_yjk_import_ydb(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.yjk import import_yjk_project_to_usm

    raw_ydb = str(args.get("ydb_path") or "").strip()
    if not raw_ydb:
        raise ValueError("ydb_path is required.")
    ydb_p = Path(raw_ydb).resolve()
    if not ydb_p.exists():
        raise FileNotFoundError(f"YJK .ydb file or directory not found: {ydb_p}")

    raw_calc = str(args.get("calc_ydb_path") or "").strip()
    calc_p = Path(raw_calc).resolve() if raw_calc else None
    raw_design = str(args.get("design_dir") or "").strip()
    design_p = Path(raw_design).resolve() if raw_design else None

    load_into_viewer = bool(args.get("load_into_viewer", True))
    raw_out = str(args.get("output_usm_path") or "").strip()
    if raw_out:
        target_usm: Path | None = Path(raw_out).resolve()
    elif load_into_viewer:
        if ydb_p.is_dir():
            target_usm = ydb_p / f"{ydb_p.name}_imported.usm"
        else:
            target_usm = ydb_p.parent / f"{ydb_p.stem}_imported.usm"
    else:
        target_usm = None
    if target_usm is not None:
        target_usm.parent.mkdir(parents=True, exist_ok=True)

    primary_cases_only = bool(args.get("primary_cases_only", True))
    raw_cases = args.get("cases")
    cases = (
        [str(c).strip() for c in raw_cases if str(c).strip()]
        if isinstance(raw_cases, list)
        else None
    )

    model, report = import_yjk_project_to_usm(
        ydb_p,
        calc_ydb_path=calc_p,
        design_dir=design_p,
        output_usm_path=target_usm,
        cases=cases,
        primary_cases_only=primary_cases_only,
    )

    if load_into_viewer and target_usm is not None:
        load_fn = getattr(host, "load_usm_file", None)
        if callable(load_fn) and target_usm.is_file():
            load_fn(target_usm)

    report_data = report.model_dump() if hasattr(report, "model_dump") else dict(vars(report))
    story_cnt = int(report_data.get("story_count", 0) or 0)
    member_cnt = len(model.members)
    area_cnt = len(model.areas)
    load_cnt = int(report_data.get("load_count", 0) or 0)
    case_cnt = len(report_data.get("result_cases") or [])
    dest_label = f"`{target_usm}`" if target_usm is not None else "in-memory USM"
    return ToolOutcome(
        ok=True,
        summary=(
            f"Imported YJK `{ydb_p.name}` -> {dest_label} "
            f"(stories={story_cnt}, members={member_cnt}, slabs={area_cnt}, "
            f"loads={load_cnt}, result_cases={case_cnt})."
        ),
        data={**report_data, "usm_path": str(target_usm) if target_usm else None},
        undoable=False,
    )


def register_yjk_tools(reg: ToolRegistry) -> None:
    """Register native YJK 8.1 status, YDB export, headless solve, and output parser tools."""
    reg.register(
        ToolSpec(
            name="yjk_status",
            description=(
                "Check local YJK 8.1 executable, YjkLauncher state, structai-yjk.exe CLI, "
                "and pure-ASCII staging directory."
            ),
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            risk_level="read",
            handler=_handle_yjk_status,
        )
    )
    reg.register(
        ToolSpec(
            name="yjk_export_ydb",
            description=(
                "Export the active USM model (or a specified usm_path) directly into a YJK "
                "`.ydb` database and `.mapping.json` inside the designated project directory "
                "(supports Chinese/UTF-8 paths directly; works even with 0 load patterns)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "ydb_path": {"type": "string"},
                    "usm_path": {"type": "string"},
                    "story_height_m": {"type": "number", "exclusiveMinimum": 0},
                    "write_loads": {"type": "boolean"},
                    "params": {"type": "object"},
                    "params_json": {"type": "string"},
                },
            },
            risk_level="edit",
            handler=_handle_yjk_export_ydb,
        )
    )
    reg.register(
        ToolSpec(
            name="yjk_run_and_pull",
            description=(
                "Export the active USM model to YJK `.ydb`, run YJK 8.1 headless structural "
                "analysis and design, parse `设计结果\\*.out` back into USM, and load the solved "
                "model into StructAI Workbench."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "usm_path": {"type": "string"},
                    "output_usm_path": {"type": "string"},
                    "project_dir": {"type": "string"},
                    "copy_design_dir": {"type": "string"},
                    "run_design": {"type": "boolean"},
                    "story_height_m": {"type": "number", "exclusiveMinimum": 0},
                    "params": {"type": "object"},
                    "params_json": {"type": "string"},
                },
            },
            risk_level="heavy",
            handler=_handle_yjk_run_and_pull,
        )
    )
    reg.register(
        ToolSpec(
            name="yjk_read_results",
            description=(
                "Parse an existing YJK 8.1 `设计结果` output folder (wmass/wzq/wdisp/wwnl/wpj) "
                "and optionally populate results into the active USM model."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "design_dir": {"type": "string"},
                    "mapping_path": {"type": "string"},
                    "apply_to_active_model": {"type": "boolean"},
                    "output_usm_path": {"type": "string"},
                },
                "required": ["design_dir"],
            },
            risk_level="read",
            handler=_handle_yjk_read_results,
        )
    )


    reg.register(
        ToolSpec(
            name="yjk_import_ydb",
            description=(
                "Reverse-import an existing YJK `.ydb` database (`dtlmodel.ydb` / `model.ydb`, "
                "or a YJK project directory) along with optional `dtlCalc.ydb` and `设计结果` "
                "outputs into a USM model and optionally load it into StructAI Workbench."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "ydb_path": {"type": "string"},
                    "calc_ydb_path": {"type": "string"},
                    "design_dir": {"type": "string"},
                    "output_usm_path": {"type": "string"},
                    "primary_cases_only": {"type": "boolean"},
                    "cases": {"type": "array", "items": {"type": "string"}},
                    "load_into_viewer": {"type": "boolean"},
                },
                "required": ["ydb_path"],
            },
            risk_level="edit",
            handler=_handle_yjk_import_ydb,
        )
    )


__all__ = ["register_yjk_tools"]
