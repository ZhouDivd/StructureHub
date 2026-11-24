"""JGJ 7-2010 analytical bearing-capacity check for welded hollow spherical joints."""

from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, Field

from structai.abaqus.handoff import JointHandoffSpec


class Jgj7SphereCapacity(BaseModel):
    """Analytical JGJ 7-2010 capacity and geometry compliance for one pipe-sphere interface."""

    sphere_d_mm: float
    sphere_t_mm: float
    pipe_od_mm: float
    pipe_tw_mm: float
    has_rib: bool
    f_design_mpa: float
    eta_c: float
    eta_t: float
    nc_kn: float
    nt_kn: float
    d_over_t: float
    t_over_tw: float
    geometry_ok: bool
    geometry_warnings: list[str] = Field(default_factory=list)


class Jgj7StubComparison(BaseModel):
    """Stub-level axial demand vs JGJ 7-2010 analytical capacity."""

    member_id: str
    section_id: str
    pipe_od_mm: float
    axial_force_kn: float
    load_sense: str
    capacity_kn: float
    jgj7_utilization: float
    geometry_ok: bool


class Jgj7ComparisonReport(BaseModel):
    """Combined JGJ 7-2010 analytical vs Abaqus FEA verification summary."""

    node_id: str
    case_name: str
    sphere_d_mm: float
    sphere_t_mm: float
    has_rib: bool
    controlling_member_id: str
    max_jgj7_utilization: float
    abaqus_max_mises_mpa: float
    material_fy_mpa: float
    abaqus_stress_ratio: float
    abaqus_max_peeq: float
    abaqus_max_disp_mm: float
    converged: bool
    stub_checks: list[Jgj7StubComparison] = Field(default_factory=list)
    geometry_warnings: list[str] = Field(default_factory=list)


def _steel_design_strength_mpa(fy_mpa: float) -> float:
    """Return GB 50017 / JGJ 7 design strength ``f`` (MPa) from nominal yield strength."""
    if fy_mpa <= 250.0:
        return 215.0
    if fy_mpa <= 360.0:
        return 305.0
    if fy_mpa <= 400.0:
        return 345.0
    return 375.0


def jgj7_sphere_capacity(
    sphere_d_mm: float,
    sphere_t_mm: float,
    pipe_od_mm: float,
    *,
    pipe_tw_mm: float = 6.0,
    f_design_mpa: float = 305.0,
    has_rib: bool = False,
) -> Jgj7SphereCapacity:
    """Compute welded hollow sphere capacity per JGJ 7-2010 Eqs. (5.2.3-1) & (5.2.3-2).

    * Compression: ``Nc = (0.29 + 0.54 * d / D) * pi * t * d * f * eta_c``
    * Tension:     ``Nt = 0.60 * pi * t * d * f * eta_t``
    where ``eta_c = 1.4`` and ``eta_t = 1.1`` when an internal stiffening rib is present.
    """
    eta_c = 1.4 if has_rib else 1.0
    eta_t = 1.1 if has_rib else 1.0

    ratio_d = pipe_od_mm / max(sphere_d_mm, 1e-6)
    nc_kn = (0.29 + 0.54 * ratio_d) * math.pi * sphere_t_mm * pipe_od_mm * f_design_mpa * eta_c / 1000.0
    nt_kn = 0.60 * math.pi * sphere_t_mm * pipe_od_mm * f_design_mpa * eta_t / 1000.0

    d_over_t = sphere_d_mm / max(sphere_t_mm, 1e-6)
    t_over_tw = sphere_t_mm / max(pipe_tw_mm, 1e-6)

    warnings: list[str] = []
    if not (120.0 <= sphere_d_mm <= 900.0):
        warnings.append(f"Sphere diameter D={sphere_d_mm:.1f} mm outside JGJ 7 range [120, 900] mm.")
    if not (25.0 <= d_over_t <= 45.0):
        warnings.append(f"Ratio D/t={d_over_t:.1f} outside recommended JGJ 7 range [25, 45].")
    if t_over_tw < 1.5:
        warnings.append(f"Wall thickness ratio t/tw={t_over_tw:.2f} < 1.50.")
    if sphere_d_mm / max(pipe_od_mm, 1e-6) < 2.4:
        warnings.append(f"Diameter ratio D/d={sphere_d_mm / max(pipe_od_mm, 1e-6):.2f} < 2.40.")

    return Jgj7SphereCapacity(
        sphere_d_mm=sphere_d_mm,
        sphere_t_mm=sphere_t_mm,
        pipe_od_mm=pipe_od_mm,
        pipe_tw_mm=pipe_tw_mm,
        has_rib=has_rib,
        f_design_mpa=f_design_mpa,
        eta_c=eta_c,
        eta_t=eta_t,
        nc_kn=nc_kn,
        nt_kn=nt_kn,
        d_over_t=d_over_t,
        t_over_tw=t_over_tw,
        geometry_ok=len(warnings) == 0,
        geometry_warnings=warnings,
    )


def compare_abaqus_vs_jgj7(
    spec: JointHandoffSpec,
    abaqus_summary: dict[str, Any],
) -> Jgj7ComparisonReport:
    """Compare ETABS-transferred stub demands against JGJ 7-2010 and Abaqus FEA peak stress."""
    d_mm = float(spec.geometry_params_mm.get("D_mm", 350.0))
    t_mm = float(spec.geometry_params_mm.get("t_mm", 12.0))
    has_rib = float(spec.geometry_params_mm.get("has_rib", 0.0)) >= 0.5
    f_design = _steel_design_strength_mpa(spec.material_fy_mpa)

    stub_checks: list[Jgj7StubComparison] = []
    all_warnings: list[str] = []
    seen_warnings: set[str] = set()

    for stub in spec.stubs:
        od_mm = float(stub.dims_mm.get("od", stub.dims_mm.get("h", 89.0)))
        tw_mm = float(stub.dims_mm.get("tw", 6.0))
        cap = jgj7_sphere_capacity(
            d_mm,
            t_mm,
            od_mm,
            pipe_tw_mm=tw_mm,
            f_design_mpa=f_design,
            has_rib=has_rib,
        )
        p_kn = float(stub.forces_local_kN_kNm.get("P", 0.0))
        if p_kn < 0.0:
            sense = "compression"
            cap_kn = cap.nc_kn
        else:
            sense = "tension"
            cap_kn = cap.nt_kn
        util = abs(p_kn) / max(cap_kn, 1e-6)
        stub_checks.append(
            Jgj7StubComparison(
                member_id=stub.member_id,
                section_id=stub.section_id,
                pipe_od_mm=od_mm,
                axial_force_kn=p_kn,
                load_sense=sense,
                capacity_kn=cap_kn,
                jgj7_utilization=util,
                geometry_ok=cap.geometry_ok,
            )
        )
        for w in cap.geometry_warnings:
            if w not in seen_warnings:
                seen_warnings.add(w)
                all_warnings.append(w)

    controlling = max(stub_checks, key=lambda c: c.jgj7_utilization) if stub_checks else None
    max_mises = float(abaqus_summary.get("max_mises_mpa", 0.0))
    max_peeq = float(abaqus_summary.get("max_peeq", 0.0))
    max_disp = float(abaqus_summary.get("max_disp_mm", 0.0))
    converged = bool(abaqus_summary.get("converged", False))

    return Jgj7ComparisonReport(
        node_id=spec.node_id,
        case_name=spec.case_name,
        sphere_d_mm=d_mm,
        sphere_t_mm=t_mm,
        has_rib=has_rib,
        controlling_member_id=controlling.member_id if controlling else "",
        max_jgj7_utilization=controlling.jgj7_utilization if controlling else 0.0,
        abaqus_max_mises_mpa=max_mises,
        material_fy_mpa=spec.material_fy_mpa,
        abaqus_stress_ratio=max_mises / max(spec.material_fy_mpa, 1e-6),
        abaqus_max_peeq=max_peeq,
        abaqus_max_disp_mm=max_disp,
        converged=converged,
        stub_checks=stub_checks,
        geometry_warnings=all_warnings,
    )


def format_jgj7_markdown(report: Jgj7ComparisonReport) -> str:
    """Format a Markdown engineering summary table comparing JGJ 7-2010 and Abaqus FEA."""
    rib_text = "带加劲肋 (Ribbed)" if report.has_rib else "无加劲肋 (Unribbed)"
    lines = [
        f"# 焊接空心球节点 JGJ 7-2010 与 Abaqus 2025 校核对比报告 ({report.node_id})",
        "",
        f"- **控制工况**: `{report.case_name}`",
        f"- **球体规格**: `WS{report.sphere_d_mm:.0f}x{report.sphere_t_mm:.0f}` ({rib_text})",
        f"- **材料屈服强度**: `{report.material_fy_mpa:.1f} MPa`",
        (
            f"- **JGJ 7 最大承载力利用比**: `{report.max_jgj7_utilization:.3f}`"
            f"（控制杆件 `{report.controlling_member_id}`）"
        ),
        (
            f"- **Abaqus 2025 峰值 Mises 应力**: `{report.abaqus_max_mises_mpa:.2f} MPa`"
            f"（`Mises / fy = {report.abaqus_stress_ratio:.3f}`）"
        ),
        f"- **Abaqus 2025 最大等效塑性应变 PEEQ**: `{report.abaqus_max_peeq:.6f}`",
        (
            f"- **Abaqus 2025 最大相对位移**: `{report.abaqus_max_disp_mm:.3f} mm`"
            f"（收敛状态：`{report.converged}`）"
        ),
        "",
        "## 各汇交杆件 JGJ 7-2010 承载力校核表",
        "",
        "| 杆件 ID | 截面 | 管外径 d (mm) | 轴力 N (kN) | 受力状态 | JGJ 7 承载力 (kN) | 利用比 | 构造检查 |",
        "| :--- | :--- | ---: | ---: | :---: | ---: | ---: | :---: |",
    ]
    for c in report.stub_checks:
        ok_str = "PASS" if c.geometry_ok else "WARN"
        lines.append(
            f"| `{c.member_id}` | `{c.section_id}` | {c.pipe_od_mm:.1f} | "
            f"{c.axial_force_kn:.2f} | {c.load_sense} | {c.capacity_kn:.2f} | "
            f"{c.jgj7_utilization:.3f} | {ok_str} |"
        )
    if report.geometry_warnings:
        lines.extend(["", "## 构造提示", ""])
        for w in report.geometry_warnings:
            lines.append(f"- {w}")
    return "\n".join(lines) + "\n"


__all__ = [
    "Jgj7ComparisonReport",
    "Jgj7SphereCapacity",
    "Jgj7StubComparison",
    "compare_abaqus_vs_jgj7",
    "format_jgj7_markdown",
    "jgj7_sphere_capacity",
]
