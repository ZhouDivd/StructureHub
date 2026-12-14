"""Project-level YJK reverse-import orchestrator (``.ydb`` + ``dtlCalc.ydb`` + ``设计结果``)."""

from __future__ import annotations

import re
from pathlib import Path

from structai.usm.schema import UsmModel
from structai.yjk.importer.geometry import import_ydb_model
from structai.yjk.importer.models import YdbImportIndex, YdbImportReport


def _attach_out_dir_results(
    model: UsmModel,
    design_dir: Path,
    index: YdbImportIndex,
    report: YdbImportReport,
    *,
    forces_already_attached: bool,
) -> UsmModel:
    """Attach modal/drift/base-reaction results (and forces if no dtlCalc) from ``设计结果``."""
    from structai.usm import ConcreteDesignResult, UsmResults
    from structai.yjk.out_parser import parse_yjk_output_dir

    parsed = parse_yjk_output_dir(design_dir)
    report.warnings.extend(parsed.warnings)
    if (
        not parsed.modal
        and not parsed.story_drifts
        and not parsed.base_reactions
        and not parsed.design_checks
    ):
        if forces_already_attached or (not parsed.column_forces and not parsed.beam_forces):
            return model

    res = model.results.model_copy(deep=True) if model.results is not None else UsmResults()
    if parsed.modal and not res.modal:
        res.modal = list(parsed.modal)
    if parsed.story_drifts:
        for cname, rows in parsed.story_drifts.items():
            remapped = []
            for row in rows:
                match = re.search(r"(\d+)", str(row.story or ""))
                sno = int(match.group(1)) if match else None
                if sno is not None and sno in index.story_top_m_by_no:
                    remapped.append(
                        row.model_copy(
                            update={
                                "z": round(index.story_top_m_by_no[sno], 6),
                                "story": index.story_name_by_no.get(sno, row.story),
                            }
                        )
                    )
                else:
                    remapped.append(row)
            res.story_drifts.setdefault(cname, remapped)
    if parsed.base_reactions:
        for cname, br in parsed.base_reactions.items():
            res.base_reactions.setdefault(cname, br)

    if not forces_already_attached:
        matched_ids: set[str] = set()
        for role_key, force_table in (
            ("column", parsed.column_forces),
            ("beam", parsed.beam_forces),
        ):
            for (story_no, elem_no), case_map in force_table.items():
                mid = index.member_by_story_kind_no.get((story_no, role_key, elem_no))
                if mid is None:
                    continue
                matched_ids.add(mid)
                for cname, mf in case_map.items():
                    res.member_forces.setdefault(cname, {})[mid] = mf
        if matched_ids or parsed.modal or parsed.story_drifts:
            report.result_source = "out_dir"
            report.result_cases = sorted(res.member_forces.keys() or res.story_drifts.keys())
            report.result_member_count = max(report.result_member_count, len(matched_ids))

    for (role, story_no, elem_no), chk in parsed.design_checks.items():
        mid = index.member_by_story_kind_no.get((story_no, role, elem_no))
        if mid is None:
            continue
        res.concrete_design.setdefault(
            mid,
            ConcreteDesignResult(
                role=role,
                governing_combo=chk.governing_combo,
                as_top_cm2=chk.as_top_cm2,
                as_bot_cm2=chk.as_bot_cm2,
                as_col_cm2=chk.as_col_cm2,
                pmm_ratio=chk.pmm_ratio,
                av_maj_cm2_per_m=chk.av_maj_cm2_per_m,
                warning_summary=chk.warning_summary,
            ),
        )

    return model.model_copy(update={"results": res})


def import_yjk_project_to_usm(
    ydb_or_dir: str | Path,
    *,
    calc_ydb_path: str | Path | None = None,
    design_dir: str | Path | None = None,
    output_usm_path: str | Path | None = None,
    cases: list[str] | None = None,
    primary_cases_only: bool = True,
) -> tuple[UsmModel, YdbImportReport]:
    """Reverse-import a YJK ``.ydb`` project (+ optional ``dtlCalc.ydb`` / ``设计结果``) to USM."""
    from structai.usm import save_usm
    from structai.yjk.dtlcalc_reader import attach_dtlcalc_results, discover_yjk_companion_files

    comp = discover_yjk_companion_files(ydb_or_dir)
    resolved_model_ydb = comp["model_ydb"]
    if resolved_model_ydb is None or not resolved_model_ydb.is_file():
        raise FileNotFoundError(
            f"Could not locate a YJK modeling .ydb (dtlmodel.ydb / model.ydb) from '{ydb_or_dir}'."
        )

    resolved_calc_ydb = Path(calc_ydb_path).resolve() if calc_ydb_path else comp["calc_ydb"]
    resolved_design_dir = Path(design_dir).resolve() if design_dir else comp["design_dir"]

    model, report, index = import_ydb_model(resolved_model_ydb)
    forces_attached = False

    if resolved_calc_ydb is not None and resolved_calc_ydb.is_file():
        report.calc_ydb_path = str(resolved_calc_ydb)
        model, calc_summary = attach_dtlcalc_results(
            model,
            resolved_calc_ydb,
            index.member_by_story_kind_no,
            cases=cases,
            primary_cases_only=primary_cases_only,
        )
        report.result_source = "dtlCalc.ydb"
        report.result_cases = list(calc_summary.imported_cases)
        report.result_member_count = calc_summary.matched_members
        report.warnings.extend(calc_summary.warnings)
        forces_attached = True

    if resolved_design_dir is not None and resolved_design_dir.is_dir():
        report.design_dir = str(resolved_design_dir)
        model = _attach_out_dir_results(
            model,
            resolved_design_dir,
            index,
            report,
            forces_already_attached=forces_attached,
        )

    report.combination_count = len(model.combinations)
    if model.results is not None:
        report.design_result_count = (
            len(model.results.concrete_design) + len(model.results.steel_design)
        )

    if output_usm_path is not None:
        save_usm(model, Path(output_usm_path))

    return model, report
