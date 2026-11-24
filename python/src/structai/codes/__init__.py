"""Unified Chinese structural code-check suite (GB 50017 / GB 50011 / GB 50010 / JGJ 7)."""

from __future__ import annotations

from typing import Any

from structai.codes.gb50011 import (
    DRIFT_LIMIT_DENOMINATORS,
    check_displacement_ratios,
    check_grid_deflection,
    check_period_ratio,
    check_story_drifts,
    infer_structure_system,
    run_global_checks,
)
from structai.codes.models import (
    CheckStatus,
    CodeCheckReport,
    DisplacementRatioCheck,
    GlobalCheckSummary,
    PeriodRatioCheck,
    RcMemberCheck,
    SteelMemberCheck,
    StoryDriftCheck,
    StructureSystem,
)
from structai.codes.rc_design import (
    AXIAL_COMPRESSION_LIMITS,
    check_rc_members_from_usm,
    parse_etabs_rc_design_table,
)
from structai.usm import UsmModel

try:
    from structai.codes.gb50017 import check_all_steel_members
except ImportError:  # pragma: no cover - allows standalone tests before gb50017.py lands
    check_all_steel_members = None  # type: ignore[assignment]


def _has_steel_members(model: UsmModel) -> bool:
    sec_map = {s.id: s for s in model.sections}
    mat_map = {m.id: m for m in model.materials}
    for member in model.members:
        sec = sec_map.get(member.section_id)
        mat = mat_map.get(sec.material_id) if sec is not None else None
        if mat is not None and mat.type == "steel":
            return True
    return False


def _worst_status(statuses: list[CheckStatus]) -> CheckStatus:
    if CheckStatus.FAIL in statuses:
        return CheckStatus.FAIL
    if CheckStatus.WARN in statuses:
        return CheckStatus.WARN
    return CheckStatus.PASS


def _collect_governing_cases(
    global_summary: GlobalCheckSummary,
    steel_checks: list[SteelMemberCheck],
    rc_checks: list[RcMemberCheck],
) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()

    def _add(name: str) -> None:
        if name and name not in seen:
            seen.add(name)
            ordered.append(name)

    for c in global_summary.drift_checks:
        _add(c.case_name)
    for c in global_summary.disp_ratio_checks:
        _add(c.case_name)
    if global_summary.deflection_check_mm is not None:
        _add(str(global_summary.deflection_check_mm.get("governing_case", "")))
    for c in steel_checks:
        _add(c.governing_case)
    for c in rc_checks:
        _add(c.governing_case)
    return ordered


def _collect_exceedances(
    global_summary: GlobalCheckSummary,
    steel_checks: list[SteelMemberCheck],
    rc_checks: list[RcMemberCheck],
) -> list[str]:
    exceedances: list[str] = []

    p_chk = global_summary.period_check
    if p_chk is not None and p_chk.status in (CheckStatus.WARN, CheckStatus.FAIL):
        exceedances.append(
            f"[{p_chk.status.value}] Period ratio T3/T1={p_chk.tt_over_t1:.3f} "
            f"(limit {p_chk.limit_ratio:.2f})"
        )

    for d_chk in global_summary.drift_checks:
        if d_chk.status in (CheckStatus.WARN, CheckStatus.FAIL):
            denom_str = f"1/{d_chk.drift_denominator:.0f}" if d_chk.drift_denominator > 0 else "0"
            exceedances.append(
                f"[{d_chk.status.value}] Drift {d_chk.story} {d_chk.direction} ({d_chk.case_name}): "
                f"{denom_str} vs limit 1/{d_chk.limit_denominator:.0f} (util={d_chk.utilization:.3f})"
            )

    for r_chk in global_summary.disp_ratio_checks:
        if r_chk.status in (CheckStatus.WARN, CheckStatus.FAIL):
            exceedances.append(
                f"[{r_chk.status.value}] Torsional disp ratio {r_chk.story} {r_chk.direction} "
                f"({r_chk.case_name}): {r_chk.disp_ratio:.3f} (limit {r_chk.limit_ratio:.2f})"
            )

    defl = global_summary.deflection_check_mm
    if defl is not None and str(defl.get("status", "PASS")) in ("WARN", "FAIL"):
        exceedances.append(
            f"[{defl['status']}] Grid deflection ({defl.get('governing_case', '')}): "
            f"{defl['max_deflection_mm']} mm vs limit {defl['limit_mm']} mm "
            f"(util={defl['utilization']})"
        )

    for s_chk in steel_checks:
        if s_chk.status in (CheckStatus.WARN, CheckStatus.FAIL):
            exceedances.append(
                f"[{s_chk.status.value}] Steel {s_chk.member_id} ({s_chk.role}, {s_chk.section_id}, "
                f"{s_chk.governing_case}): ratio={s_chk.governing_ratio:.3f}"
            )

    for rc_chk in rc_checks:
        if rc_chk.status in (CheckStatus.WARN, CheckStatus.FAIL):
            exceedances.append(
                f"[{rc_chk.status.value}] RC {rc_chk.member_id} ({rc_chk.role}, {rc_chk.section_id}, "
                f"{rc_chk.governing_case}): ratio={rc_chk.governing_ratio:.3f}"
            )

    return exceedances


def run_code_checks(
    model: UsmModel,
    *,
    system: StructureSystem | None = None,
    etabs_rc_rows: list[dict[str, Any]] | None = None,
    seismic_grade: int = 3,
    cases: list[str] | None = None,
) -> CodeCheckReport:
    """Run unified GB 50011 global checks and GB 50017 / GB 50010 member checks on ``model``."""
    resolved_system = system if system is not None else infer_structure_system(model)
    global_summary = run_global_checks(model, system=resolved_system, cases=cases)

    steel_checks: list[SteelMemberCheck] = []
    if _has_steel_members(model):
        if check_all_steel_members is None:
            raise ImportError(
                "structai.codes.gb50017.check_all_steel_members is required to check steel members."
            )
        steel_checks = check_all_steel_members(model, cases=cases)

    if etabs_rc_rows is not None:
        member_role_map = {m.id: m.role for m in model.members}
        rc_checks = parse_etabs_rc_design_table(etabs_rc_rows, member_role_map=member_role_map)
    else:
        rc_checks = check_rc_members_from_usm(
            model,
            resolved_system,
            seismic_grade=seismic_grade,
            cases=cases,
        )

    exceedances = _collect_exceedances(global_summary, steel_checks, rc_checks)
    governing_cases = _collect_governing_cases(global_summary, steel_checks, rc_checks)

    all_statuses = [global_summary.overall_status]
    all_statuses.extend(c.status for c in steel_checks)
    all_statuses.extend(c.status for c in rc_checks)
    overall_status = _worst_status(all_statuses)

    counts: dict[str, Any] = {
        "steel_total": len(steel_checks),
        "steel_fail": sum(1 for c in steel_checks if c.status == CheckStatus.FAIL),
        "steel_warn": sum(1 for c in steel_checks if c.status == CheckStatus.WARN),
        "rc_total": len(rc_checks),
        "rc_fail": sum(1 for c in rc_checks if c.status == CheckStatus.FAIL),
        "rc_warn": sum(1 for c in rc_checks if c.status == CheckStatus.WARN),
        "drift_total": len(global_summary.drift_checks),
        "drift_fail": sum(1 for c in global_summary.drift_checks if c.status == CheckStatus.FAIL),
        "disp_ratio_fail": sum(
            1 for c in global_summary.disp_ratio_checks if c.status == CheckStatus.FAIL
        ),
        "exceedance_count": len(exceedances),
    }

    return CodeCheckReport(
        project=model.meta.project,
        structure_system=resolved_system,
        governing_cases=governing_cases,
        global_summary=global_summary,
        steel_checks=steel_checks,
        rc_checks=rc_checks,
        exceedances=exceedances,
        overall_status=overall_status,
        counts=counts,
    )


__all__ = [
    "AXIAL_COMPRESSION_LIMITS",
    "CheckStatus",
    "CodeCheckReport",
    "DRIFT_LIMIT_DENOMINATORS",
    "DisplacementRatioCheck",
    "GlobalCheckSummary",
    "PeriodRatioCheck",
    "RcMemberCheck",
    "SteelMemberCheck",
    "StoryDriftCheck",
    "StructureSystem",
    "check_all_steel_members",
    "check_displacement_ratios",
    "check_grid_deflection",
    "check_period_ratio",
    "check_rc_members_from_usm",
    "check_story_drifts",
    "infer_structure_system",
    "parse_etabs_rc_design_table",
    "run_code_checks",
    "run_global_checks",
]
