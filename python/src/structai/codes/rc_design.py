"""Chinese GB 50010 / GB 50011 reinforced-concrete member design checks and ETABS table parser."""

from __future__ import annotations

from typing import Any

from structai.codes.models import CheckStatus, RcMemberCheck, StructureSystem
from structai.usm import Material, Member, Section, UsmModel, parse_section, section_area_m2

# GB 50011-2010 Table 6.3.6 & Table 6.4.2 axial compression ratio limits by (system, seismic_grade)
AXIAL_COMPRESSION_LIMITS: dict[tuple[StructureSystem, int], float] = {
    (StructureSystem.RC_FRAME, 1): 0.65,
    (StructureSystem.RC_FRAME, 2): 0.75,
    (StructureSystem.RC_FRAME, 3): 0.85,
    (StructureSystem.RC_FRAME, 4): 0.90,
    (StructureSystem.RC_WALL_FRAME, 1): 0.75,
    (StructureSystem.RC_WALL_FRAME, 2): 0.85,
    (StructureSystem.RC_WALL_FRAME, 3): 0.90,
    (StructureSystem.RC_WALL_FRAME, 4): 0.95,
    (StructureSystem.RC_SHEAR_WALL, 1): 0.50,
    (StructureSystem.RC_SHEAR_WALL, 2): 0.60,
    (StructureSystem.RC_SHEAR_WALL, 3): 0.65,
    (StructureSystem.RC_SHEAR_WALL, 4): 0.70,
}

# GB 50010-2010 Table 4.1.4-1 & Table 4.1.4-2: (fc_mpa, ft_mpa)
_GB_CONCRETE_STRENGTHS_MPA: dict[str, tuple[float, float]] = {
    "C20": (9.6, 1.10),
    "C25": (11.9, 1.27),
    "C30": (14.3, 1.43),
    "C35": (16.7, 1.57),
    "C40": (19.1, 1.71),
    "C45": (21.1, 1.80),
    "C50": (23.1, 1.89),
    "C55": (25.3, 1.96),
    "C60": (27.5, 2.04),
    "C65": (29.7, 2.09),
    "C70": (31.8, 2.14),
    "C75": (33.8, 2.18),
    "C80": (35.9, 2.22),
}

_FY_REBAR_MPA = 360.0  # HRB400 design yield strength (MPa)
_COVER_CENTROID_MM = 40.0
_MAX_BEAM_REBAR_PCT = 2.5  # GB 50011 Sec. 6.3.3
_MAX_COL_REBAR_PCT = 5.0  # GB 50010 Sec. 8.5.1


def _status_from_ratio(ratio: float) -> CheckStatus:
    if ratio > 1.0:
        return CheckStatus.FAIL
    if ratio > 0.95:
        return CheckStatus.WARN
    return CheckStatus.PASS


def _get_axial_limit(system: StructureSystem, seismic_grade: int) -> float:
    grade = max(1, min(4, int(seismic_grade)))
    if (system, grade) in AXIAL_COMPRESSION_LIMITS:
        return AXIAL_COMPRESSION_LIMITS[(system, grade)]
    return AXIAL_COMPRESSION_LIMITS[(StructureSystem.RC_FRAME, grade)]


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    text = str(val).strip()
    if not text or text.upper() in {"N/A", "NA", "NONE", "-"}:
        return default
    try:
        return float(text)
    except ValueError:
        return default


def _first_present(row: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in row and row[key] is not None and str(row[key]).strip() != "":
            return row[key]
    lower_map = {str(k).lower(): v for k, v in row.items()}
    for key in keys:
        lk = key.lower()
        if lk in lower_map and lower_map[lk] is not None and str(lower_map[lk]).strip() != "":
            return lower_map[lk]
    return None


def parse_etabs_rc_design_table(
    rows: list[dict[str, Any]],
    member_role_map: dict[str, str] | None = None,
) -> list[RcMemberCheck]:
    """Parse ETABS Chinese GB 50010 concrete design summary rows into ``RcMemberCheck``."""
    role_map = member_role_map or {}
    by_member: dict[str, RcMemberCheck] = {}

    for row in rows:
        raw_id = _first_present(row, ("UniqueName", "Frame", "Member", "member_id", "Name"))
        member_id = str(raw_id).strip() if raw_id is not None else ""
        if not member_id:
            continue

        raw_role = _first_present(row, ("DesignType", "Role", "ElementType", "role"))
        if member_id in role_map:
            role = role_map[member_id]
        elif raw_role is not None:
            role_low = str(raw_role).strip().lower()
            role = "beam" if "beam" in role_low else "column"
        elif (
            _first_present(row, ("AsTop", "AsBot", "AsTopLeft", "AsBotLeft")) is not None
            and _first_present(row, ("AxialRatio", "PMMRatio")) is None
        ):
            role = "beam"
        else:
            role = "column"

        section_id = str(
            _first_present(row, ("DesignSect", "Section", "SectionID", "section_id")) or ""
        ).strip()
        material_grade = str(
            _first_present(row, ("MatProp", "Concrete", "Material", "material_grade")) or "C30"
        ).strip()
        governing_case = str(
            _first_present(row, ("Combo", "PMMCombo", "ShearCombo", "VCombo", "LoadCombo", "Case"))
            or ""
        ).strip()
        story = str(_first_present(row, ("Story", "Level")) or "").strip()

        axial_kn = abs(_to_float(_first_present(row, ("P", "N", "AxialForce", "axial_force_kn"))))
        shear_kn = abs(_to_float(_first_present(row, ("V2", "V", "Shear", "ShearForce", "shear_force_kn"))))
        moment_knm = abs(_to_float(_first_present(row, ("M3", "M", "Moment", "moment_knm"))))

        raw_as = _first_present(row, ("As", "AsReq", "AsTotal", "AsMajor", "as_req_mm2"))
        if raw_as is not None:
            as_req_mm2 = _to_float(raw_as)
        else:
            as_top = _to_float(_first_present(row, ("AsTop", "AsTopLeft", "AsTopMid", "AsTopRight")))
            as_bot = _to_float(_first_present(row, ("AsBot", "AsBotLeft", "AsBotMid", "AsBotRight")))
            as_req_mm2 = max(as_top, as_bot)

        as_ratio_pct = _to_float(_first_present(row, ("AsPct", "RebarPct", "RhoPct", "AsRatio")))
        axial_ratio = _to_float(
            _first_present(row, ("AxialRatio", "Nu", "AxialCompRatio", "axial_compression_ratio"))
        )
        default_ax_limit = 1.0 if role == "beam" else 0.85
        axial_limit = _to_float(
            _first_present(row, ("AxialLimit", "NuLimit", "axial_limit")),
            default=default_ax_limit,
        )
        shear_ratio = _to_float(_first_present(row, ("ShearRatio", "VRatio", "shear_ratio")))
        pmm_ratio = _to_float(_first_present(row, ("PMMRatio", "PMM", "FlexureRatio")))

        axial_util = (axial_ratio / axial_limit) if (axial_ratio > 0.0 and axial_limit > 0.0) else 0.0
        raw_gov = _first_present(row, ("GoverningRatio", "governing_ratio"))
        if raw_gov is not None:
            governing_ratio = _to_float(raw_gov)
        else:
            governing_ratio = max(pmm_ratio, shear_ratio, axial_util)

        status = _status_from_ratio(governing_ratio)
        raw_status = str(_first_present(row, ("Status", "ErrMsg", "Warning")) or "").upper()
        if any(tok in raw_status for tok in ("FAIL", "OVERSTRESS", "ERROR", "Exceed")):
            status = CheckStatus.FAIL

        note_parts: list[str] = []
        if story:
            note_parts.append(f"Story={story}")
        if pmm_ratio > 0.0:
            note_parts.append(f"PMM={pmm_ratio:.3f}")
        if raw_status and raw_status not in {"PASS", "OK", "NO MESSAGES"}:
            note_parts.append(raw_status)

        check = RcMemberCheck(
            member_id=member_id,
            role=role,
            section_id=section_id,
            material_grade=material_grade,
            governing_case=governing_case,
            source="etabs_gb50010",
            axial_force_kn=axial_kn,
            shear_force_kn=shear_kn,
            moment_knm=moment_knm,
            axial_compression_ratio=axial_ratio,
            axial_limit=axial_limit,
            as_req_mm2=as_req_mm2,
            as_ratio_pct=as_ratio_pct,
            shear_ratio=shear_ratio,
            governing_ratio=governing_ratio,
            status=status,
            notes="; ".join(note_parts),
        )

        prev = by_member.get(member_id)
        if prev is None or check.governing_ratio > prev.governing_ratio:
            by_member[member_id] = check

    return list(by_member.values())


def _resolve_concrete_strengths_mpa(material: Material) -> tuple[float, float, float]:
    """Return ``(fc_mpa, ft_mpa, beta_c)`` per GB 50010-2010."""
    grade = material.grade.strip().upper()
    table_vals = _GB_CONCRETE_STRENGTHS_MPA.get(grade)

    if material.fc is not None and material.fc > 0.0:
        fc_mpa = float(material.fc) / 1000.0
    elif table_vals is not None:
        fc_mpa = table_vals[0]
    else:
        fc_mpa = 14.3

    if table_vals is not None:
        ft_mpa = table_vals[1]
    else:
        # Interpolate ft from closest GB concrete grade based on fc_mpa
        closest = min(_GB_CONCRETE_STRENGTHS_MPA.values(), key=lambda pair: abs(pair[0] - fc_mpa))
        ft_mpa = closest[1]

    if fc_mpa <= 23.1:
        beta_c = 1.0
    elif fc_mpa >= 35.9:
        beta_c = 0.8
    else:
        beta_c = 1.0 - 0.2 * (fc_mpa - 23.1) / (35.9 - 23.1)

    return fc_mpa, ft_mpa, beta_c


def _resolve_section(member: Member, section_map: dict[str, Section]) -> Section | None:
    sec = section_map.get(member.section_id)
    if sec is not None:
        return sec
    try:
        return parse_section(member.section_id, "C30")
    except ValueError:
        return None


def _section_dims_mm(sec: Section | None) -> tuple[float, float, float]:
    """Return ``(b_mm, h_mm, area_mm2)`` for an RC section."""
    if sec is None:
        return 300.0, 500.0, 150000.0

    shape = sec.shape.strip().lower()
    dims = sec.dims
    if shape == "rect":
        b_mm = float(dims.get("b", dims.get("t2", 0.3))) * 1000.0
        h_mm = float(dims.get("h", dims.get("t3", 0.5))) * 1000.0
        return b_mm, h_mm, b_mm * h_mm
    if shape == "box":
        b_mm = float(dims.get("b", 0.4)) * 1000.0
        h_mm = float(dims.get("h", 0.4)) * 1000.0
        area_mm2 = section_area_m2(sec) * 1e6
        return b_mm, h_mm, area_mm2 if area_mm2 > 0.0 else b_mm * h_mm
    if shape == "pipe":
        od_mm = float(dims.get("od", dims.get("d", 0.5))) * 1000.0
        area_mm2 = section_area_m2(sec) * 1e6
        return od_mm, od_mm, area_mm2 if area_mm2 > 0.0 else (0.785398 * od_mm * od_mm)

    b_mm = float(dims.get("b", 0.3)) * 1000.0
    h_mm = float(dims.get("h", 0.5)) * 1000.0
    return b_mm, h_mm, b_mm * h_mm


def _evaluate_rc_case(
    member: Member,
    material: Material,
    b_mm: float,
    h_mm: float,
    area_mm2: float,
    system: StructureSystem,
    seismic_grade: int,
    case_name: str,
    n_comp_kn: float,
    peak_n_kn: float,
    peak_v2_kn: float,
    peak_m3_knm: float,
    pure_tension: bool,
) -> RcMemberCheck:
    fc_mpa, ft_mpa, beta_c = _resolve_concrete_strengths_mpa(material)
    a_s_mm = min(_COVER_CENTROID_MM, 0.15 * h_mm)
    h0_mm = max(h_mm - a_s_mm, 0.5 * h_mm)

    if member.role == "beam":
        as_flex_mm2 = (peak_m3_knm * 1e6) / max(0.9 * _FY_REBAR_MPA * h0_mm, 1e-6)
        rho_min = max(0.002, 0.45 * ft_mpa / _FY_REBAR_MPA)
        as_min_mm2 = rho_min * b_mm * h_mm
        as_req_mm2 = max(as_flex_mm2, as_min_mm2)
        denom_area_mm2 = max(b_mm * h0_mm, 1e-6)
        as_ratio_pct = 100.0 * as_req_mm2 / denom_area_mm2
        flex_ratio = (100.0 * as_flex_mm2 / denom_area_mm2) / _MAX_BEAM_REBAR_PCT

        v_limit_kn = 0.25 * beta_c * fc_mpa * b_mm * h0_mm / 1000.0
        shear_ratio = peak_v2_kn / max(v_limit_kn, 1e-6)

        axial_comp_ratio = 0.0
        axial_limit = 1.0
        governing_ratio = max(flex_ratio, shear_ratio)
        notes = f"h0={h0_mm:.0f}mm; V_lim={v_limit_kn:.1f}kN"
        if as_flex_mm2 < as_min_mm2:
            notes += "; min rebar governs"
    else:
        nu = (n_comp_kn * 1000.0) / max(fc_mpa * area_mm2, 1e-6)
        axial_limit = _get_axial_limit(system, seismic_grade)
        axial_util = nu / max(axial_limit, 1e-6)

        as_flex_mm2 = (peak_m3_knm * 1e6) / max(0.9 * _FY_REBAR_MPA * h0_mm, 1e-6)
        as_min_mm2 = 0.006 * area_mm2
        as_req_mm2 = max(as_flex_mm2, as_min_mm2)
        as_ratio_pct = 100.0 * as_req_mm2 / max(area_mm2, 1e-6)
        flex_ratio = (100.0 * as_flex_mm2 / max(area_mm2, 1e-6)) / _MAX_COL_REBAR_PCT

        v_cap_kn = 0.7 * ft_mpa * b_mm * h0_mm / 1000.0
        shear_ratio = peak_v2_kn / max(v_cap_kn, 1e-6)

        axial_comp_ratio = nu
        governing_ratio = max(axial_util, shear_ratio, flex_ratio)
        notes = f"Grade={seismic_grade}; Vc={v_cap_kn:.1f}kN"
        if pure_tension:
            notes += "; tension"

    return RcMemberCheck(
        member_id=member.id,
        role=member.role,
        section_id=member.section_id,
        material_grade=material.grade,
        governing_case=case_name,
        source="usm_analytical",
        axial_force_kn=peak_n_kn,
        shear_force_kn=peak_v2_kn,
        moment_knm=peak_m3_knm,
        axial_compression_ratio=axial_comp_ratio,
        axial_limit=axial_limit,
        as_req_mm2=as_req_mm2,
        as_ratio_pct=as_ratio_pct,
        shear_ratio=shear_ratio,
        governing_ratio=governing_ratio,
        status=_status_from_ratio(governing_ratio),
        notes=notes,
    )


def check_rc_members_from_usm(
    model: UsmModel,
    system: StructureSystem,
    seismic_grade: int = 3,
    cases: list[str] | None = None,
) -> list[RcMemberCheck]:
    """Perform analytical GB 50010 / GB 50011 checks for every concrete member in ``model``."""
    sec_map = {s.id: s for s in model.sections}
    mat_map = {m.id: m for m in model.materials}
    forces_by_case = model.results.member_forces if model.results is not None else {}

    if cases is not None:
        selected_cases = [c for c in cases if c in forces_by_case]
    else:
        selected_cases = list(forces_by_case.keys())

    checks: list[RcMemberCheck] = []
    for member in model.members:
        sec = _resolve_section(member, sec_map)
        mat = mat_map.get(sec.material_id) if sec is not None else None
        if mat is None or mat.type != "concrete":
            continue

        b_mm, h_mm, area_mm2 = _section_dims_mm(sec)
        best_check: RcMemberCheck | None = None

        for case_name in selected_cases:
            res = forces_by_case[case_name].get(member.id)
            if res is None or not res.stations:
                continue

            peak_n = max((abs(float(x)) for x in res.p), default=0.0)
            min_p = min((float(x) for x in res.p), default=0.0)
            n_comp = max(0.0, -min_p)
            pure_tension = min_p > 0.0 and peak_n > 0.0
            peak_v2 = max((abs(float(x)) for x in res.v2), default=0.0)
            peak_m3 = max((abs(float(x)) for x in res.m3), default=0.0)

            candidate = _evaluate_rc_case(
                member=member,
                material=mat,
                b_mm=b_mm,
                h_mm=h_mm,
                area_mm2=area_mm2,
                system=system,
                seismic_grade=seismic_grade,
                case_name=case_name,
                n_comp_kn=n_comp,
                peak_n_kn=peak_n,
                peak_v2_kn=peak_v2,
                peak_m3_knm=peak_m3,
                pure_tension=pure_tension,
            )
            if best_check is None or candidate.governing_ratio > best_check.governing_ratio:
                best_check = candidate

        if best_check is None:
            best_check = _evaluate_rc_case(
                member=member,
                material=mat,
                b_mm=b_mm,
                h_mm=h_mm,
                area_mm2=area_mm2,
                system=system,
                seismic_grade=seismic_grade,
                case_name="",
                n_comp_kn=0.0,
                peak_n_kn=0.0,
                peak_v2_kn=0.0,
                peak_m3_knm=0.0,
                pure_tension=False,
            )

        native_rc = (
            model.results.concrete_design.get(member.id)
            if model.results is not None
            else None
        )
        if native_rc is not None and (
            native_rc.as_col_cm2 > 0.0
            or native_rc.as_top_cm2 > 0.0
            or native_rc.as_bot_cm2 > 0.0
        ):
            a_s_mm = min(_COVER_CENTROID_MM, 0.15 * h_mm)
            h0_mm = max(h_mm - a_s_mm, 0.5 * h_mm)
            if member.role == "beam":
                as_solver_mm2 = max(native_rc.as_top_cm2, native_rc.as_bot_cm2) * 100.0
                denom_mm2 = max(b_mm * h0_mm, 1e-6)
                max_pct = _MAX_BEAM_REBAR_PCT
                solver_note = f"Solver As=T:{native_rc.as_top_cm2:.1f}/B:{native_rc.as_bot_cm2:.1f}cm2"
            else:
                as_solver_mm2 = native_rc.as_col_cm2 * 100.0
                denom_mm2 = max(area_mm2, 1e-6)
                max_pct = _MAX_COL_REBAR_PCT
                solver_note = f"Solver As={native_rc.as_col_cm2:.2f}cm2"

            as_ratio_pct = 100.0 * as_solver_mm2 / denom_mm2
            gov = max(
                best_check.governing_ratio,
                float(native_rc.pmm_ratio),
                as_ratio_pct / max_pct,
            )
            status = _status_from_ratio(gov)
            if native_rc.warning_summary and any(
                tok in native_rc.warning_summary for tok in ("超限", "FAIL", "ERROR")
            ):
                status = CheckStatus.FAIL
            note_parts = [best_check.notes, solver_note]
            if native_rc.warning_summary:
                note_parts.append(native_rc.warning_summary)
            best_check = best_check.model_copy(
                update={
                    "source": "solver_concrete_design",
                    "governing_case": native_rc.governing_combo or best_check.governing_case,
                    "as_req_mm2": as_solver_mm2 if as_solver_mm2 > 0.0 else best_check.as_req_mm2,
                    "as_ratio_pct": as_ratio_pct if as_solver_mm2 > 0.0 else best_check.as_ratio_pct,
                    "governing_ratio": gov,
                    "status": status,
                    "notes": "; ".join(p for p in note_parts if p),
                }
            )

        checks.append(best_check)

    return checks


__all__ = [
    "AXIAL_COMPRESSION_LIMITS",
    "check_rc_members_from_usm",
    "parse_etabs_rc_design_table",
]
