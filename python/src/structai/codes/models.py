"""Shared Pydantic v2 data models for GB 50017 / GB 50011 / GB 50010 code checks."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class StructureSystem(str, Enum):
    """Supported Chinese seismic / structural system classifications."""

    RC_FRAME = "rc_frame"
    RC_WALL_FRAME = "rc_wall_frame"
    RC_SHEAR_WALL = "rc_shear_wall"
    STEEL_FRAME = "steel_frame"
    SPACE_GRID = "space_grid"


class CheckStatus(str, Enum):
    """Standardized pass/warning/fail status for member and global checks."""

    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class SteelMemberCheck(BaseModel):
    """GB 50017-2017 member strength, global stability, and slenderness verification."""

    member_id: str
    role: str
    section_id: str
    shape: str
    material_grade: str
    governing_case: str
    length_m: float
    k_eff: float
    area_cm2: float
    ix_cm: float
    iy_cm: float
    wx_cm3: float
    wy_cm3: float
    n_kn: float
    v2_kn: float
    v3_kn: float
    m2_knm: float
    m3_knm: float
    f_design_mpa: float
    fv_design_mpa: float
    buckling_class: Literal["a", "b", "c", "d"] = "b"
    lambda_x: float
    lambda_y: float
    lambda_max: float
    lambda_limit: float
    slenderness_ratio: float
    phi_x: float
    phi_y: float
    phi_min: float
    strength_ratio: float
    stability_ratio: float
    governing_ratio: float
    status: CheckStatus
    notes: str = ""


class RcMemberCheck(BaseModel):
    """GB 50010 / GB 50011 reinforced-concrete member verification (ETABS or analytical)."""

    member_id: str
    role: str
    section_id: str
    material_grade: str
    governing_case: str
    source: Literal["etabs_gb50010", "usm_analytical"] = "usm_analytical"
    axial_force_kn: float
    shear_force_kn: float
    moment_knm: float
    axial_compression_ratio: float
    axial_limit: float
    as_req_mm2: float
    as_ratio_pct: float
    shear_ratio: float
    governing_ratio: float
    status: CheckStatus
    notes: str = ""


class StoryDriftCheck(BaseModel):
    """GB 50011 elastic inter-story drift angle check."""

    story: str
    direction: str
    case_name: str
    max_drift: float
    drift_denominator: float
    limit_drift: float
    limit_denominator: float
    utilization: float
    status: CheckStatus


class DisplacementRatioCheck(BaseModel):
    """GB 50011 Section 3.4.3 torsional displacement irregularity ratio check."""

    story: str
    direction: str
    case_name: str
    max_disp_mm: float
    avg_disp_mm: float
    disp_ratio: float
    limit_ratio: float = 1.5
    status: CheckStatus


class PeriodRatioCheck(BaseModel):
    """JGJ 3 / GB 50011 torsional-to-translational fundamental period ratio check."""

    t1_s: float
    t2_s: float
    t3_s: float
    tt_over_t1: float
    limit_ratio: float = 0.9
    status: CheckStatus


class GlobalCheckSummary(BaseModel):
    """Aggregated global seismic, drift, torsional, deflection, and base reaction summary."""

    structure_system: StructureSystem
    period_check: PeriodRatioCheck | None = None
    drift_checks: list[StoryDriftCheck] = Field(default_factory=list)
    disp_ratio_checks: list[DisplacementRatioCheck] = Field(default_factory=list)
    max_drift_utilization: float = 0.0
    max_disp_ratio: float = 1.0
    base_reactions_summary: dict[str, dict[str, float]] = Field(default_factory=dict)
    deflection_check_mm: dict[str, float | str] | None = None
    overall_status: CheckStatus = CheckStatus.PASS


class CodeCheckReport(BaseModel):
    """Top-level unified code-check report consumed by Markdown & Word calculation books."""

    project: str
    structure_system: StructureSystem
    governing_cases: list[str] = Field(default_factory=list)
    global_summary: GlobalCheckSummary
    steel_checks: list[SteelMemberCheck] = Field(default_factory=list)
    rc_checks: list[RcMemberCheck] = Field(default_factory=list)
    exceedances: list[str] = Field(default_factory=list)
    overall_status: CheckStatus = CheckStatus.PASS
    counts: dict[str, Any] = Field(default_factory=dict)


__all__ = [
    "CheckStatus",
    "CodeCheckReport",
    "DisplacementRatioCheck",
    "GlobalCheckSummary",
    "PeriodRatioCheck",
    "RcMemberCheck",
    "SteelMemberCheck",
    "StoryDriftCheck",
    "StructureSystem",
]
