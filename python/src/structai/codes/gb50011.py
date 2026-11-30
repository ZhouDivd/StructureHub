"""Chinese GB 50011-2010 / JGJ 3-2010 / JGJ 7-2010 global seismic and serviceability checks."""

from __future__ import annotations

import re

from structai.codes.models import (
    CheckStatus,
    DisplacementRatioCheck,
    GlobalCheckSummary,
    PeriodRatioCheck,
    StoryDriftCheck,
    StructureSystem,
)
from structai.usm import UsmModel
from structai.viewer.state import extract_story_elevations, has_story_concept

# GB 50011-2010 Table 5.5.1 elastic inter-story drift angle limit denominators [theta_e] = 1 / denom
DRIFT_LIMIT_DENOMINATORS: dict[StructureSystem, float] = {
    StructureSystem.RC_FRAME: 550.0,
    StructureSystem.RC_WALL_FRAME: 800.0,
    StructureSystem.RC_SHEAR_WALL: 1000.0,
    StructureSystem.STEEL_FRAME: 250.0,
    StructureSystem.SPACE_GRID: 250.0,
}

_LATERAL_CASE_RE = re.compile(
    r"(?:WIND|SEISMIC|EARTHQUAKE|SPEC|RS|WX|WY|EX|EY|EQX|EQY|[_\-]W\b|[_\-]E\b|\dW\b|\dE\b)",
    re.IGNORECASE,
)
_GRAVITY_ONLY_NAME_RE = re.compile(
    r"^(?:DEAD|LIVE|DL|LL|SW|SELF[_ ]?WEIGHT|GRAVITY)$",
    re.IGNORECASE,
)


def _worst_status(statuses: list[CheckStatus]) -> CheckStatus:
    if CheckStatus.FAIL in statuses:
        return CheckStatus.FAIL
    if CheckStatus.WARN in statuses:
        return CheckStatus.WARN
    return CheckStatus.PASS


def _is_gravity_only_case(case_name: str, model: UsmModel) -> bool:
    """Return True when ``case_name`` represents pure gravity (dead/live) without lateral loads."""
    if _LATERAL_CASE_RE.search(case_name):
        return False

    pattern_types = {lp.id: lp.type for lp in model.load_patterns}
    if case_name in pattern_types:
        return pattern_types[case_name] in ("dead", "live")

    combo_map = {c.id: c for c in model.combinations}
    if case_name in combo_map:
        factors = combo_map[case_name].factors
        if factors and all(pattern_types.get(pid) in ("dead", "live") for pid in factors):
            return True
        if any(pattern_types.get(pid) in ("wind", "seismic") for pid in factors):
            return False

    if _GRAVITY_ONLY_NAME_RE.match(case_name.strip()):
        return True

    upper = case_name.strip().upper()
    if (upper.startswith("ULS_") or upper.startswith("SLS_")) and "D" in upper and "W" not in upper:
        if not any(tok in upper for tok in ("EX", "EY", "EQ", "SEIS", "RS")):
            return True

    return False


def _select_lateral_cases(
    available: list[str],
    cases: list[str] | None,
    model: UsmModel,
) -> list[str]:
    if cases is not None:
        avail_set = set(available)
        return [c for c in cases if c in avail_set]

    lateral = [c for c in available if not _is_gravity_only_case(c, model)]
    return lateral if lateral else list(available)


def infer_structure_system(model: UsmModel) -> StructureSystem:
    """Infer the Chinese structural system classification from USM sections, materials, and areas."""
    sec_map = {s.id: s for s in model.sections}
    mat_map = {m.id: m for m in model.materials}

    has_walls = any(a.type == "wall" for a in model.areas)
    has_columns = any(m.role == "column" for m in model.members)

    if model.members:
        all_truss = all(m.role == "truss" for m in model.members)
        all_pipes = all(
            (sec := sec_map.get(m.section_id)) is not None and sec.shape == "pipe"
            for m in model.members
        )
        if all_truss or (all_pipes and not has_walls and not has_columns) or not has_story_concept(model):
            return StructureSystem.SPACE_GRID

    if has_walls:
        return StructureSystem.RC_WALL_FRAME if has_columns else StructureSystem.RC_SHEAR_WALL

    steel_count = 0
    concrete_count = 0
    for mem in model.members:
        sec = sec_map.get(mem.section_id)
        mat = mat_map.get(sec.material_id) if sec is not None else None
        if mat is not None:
            if mat.type == "steel":
                steel_count += 1
            elif mat.type == "concrete":
                concrete_count += 1

    if steel_count > 0 and steel_count >= concrete_count:
        return StructureSystem.STEEL_FRAME
    if not model.members and any(m.type == "steel" for m in model.materials):
        if not any(m.type == "concrete" for m in model.materials):
            return StructureSystem.STEEL_FRAME

    return StructureSystem.RC_FRAME


def check_period_ratio(model: UsmModel, limit_ratio: float = 0.9) -> PeriodRatioCheck | None:
    """Check torsional-to-translational period ratio ``T3 / T1`` per JGJ 3 / GB 50011."""
    if model.results is None or len(model.results.modal) < 3:
        return None

    modes = sorted(model.results.modal, key=lambda m: m.mode)
    t1 = float(modes[0].period_s)
    t2 = float(modes[1].period_s)
    t3 = float(modes[2].period_s)
    tt_over_t1 = (t3 / t1) if t1 > 1e-12 else 0.0

    if tt_over_t1 > limit_ratio:
        status = CheckStatus.FAIL
    elif tt_over_t1 > 0.95 * limit_ratio:
        status = CheckStatus.WARN
    else:
        status = CheckStatus.PASS

    return PeriodRatioCheck(
        t1_s=t1,
        t2_s=t2,
        t3_s=t3,
        tt_over_t1=tt_over_t1,
        limit_ratio=limit_ratio,
        status=status,
    )


def check_story_drifts(
    model: UsmModel,
    system: StructureSystem,
    cases: list[str] | None = None,
) -> list[StoryDriftCheck]:
    """Check elastic inter-story drift angles against GB 50011 Table 5.5.1 limits."""
    if not has_story_concept(model):
        return []
    if model.results is None or not model.results.story_drifts:
        return []

    available = list(model.results.story_drifts.keys())
    selected_cases = _select_lateral_cases(available, cases, model)

    # When only gravity cases exist and caller did not specify cases explicitly,
    # filter out all-zero drift rows so pure vertical cases are only reported if non-zero.
    gravity_fallback = cases is None and all(_is_gravity_only_case(c, model) for c in selected_cases)

    limit_denom = DRIFT_LIMIT_DENOMINATORS[system]
    limit_drift = 1.0 / limit_denom

    checks: list[StoryDriftCheck] = []
    for case_name in selected_cases:
        rows = model.results.story_drifts.get(case_name, [])
        if not rows:
            continue

        grouped: dict[tuple[str, str], tuple[float, float]] = {}
        for row in rows:
            key = (row.story, row.direction)
            val = abs(float(row.drift))
            z_val = float(row.z)
            if key not in grouped:
                grouped[key] = (val, z_val)
            else:
                prev_val, prev_z = grouped[key]
                grouped[key] = (max(prev_val, val), prev_z)

        if gravity_fallback and all(val <= 1e-12 for val, _ in grouped.values()):
            continue

        ordered_items = sorted(grouped.items(), key=lambda kv: (kv[1][1], kv[0][0], kv[0][1]))
        for (story, direction), (max_drift, _) in ordered_items:
            if gravity_fallback and max_drift <= 1e-12:
                continue
            drift_denom = (1.0 / max_drift) if max_drift > 1e-12 else 0.0
            utilization = max_drift / limit_drift
            if utilization > 1.0:
                status = CheckStatus.FAIL
            elif utilization > 0.95:
                status = CheckStatus.WARN
            else:
                status = CheckStatus.PASS

            checks.append(
                StoryDriftCheck(
                    story=story,
                    direction=direction,
                    case_name=case_name,
                    max_drift=max_drift,
                    drift_denominator=drift_denom,
                    limit_drift=limit_drift,
                    limit_denominator=limit_denom,
                    utilization=utilization,
                    status=status,
                )
            )

    return checks


def _group_nonbase_nodes_by_story(model: UsmModel) -> list[tuple[str, list[str]]]:
    """Group unrestrained non-base node IDs by story elevation ascending."""
    if not model.nodes:
        return []

    zs = [float(n.xyz[2]) for n in model.nodes]
    z_min = min(zs)
    z_max = max(zs)
    multi_level = (z_max - z_min) > 0.1

    raw_elevations = extract_story_elevations(model)
    story_elevations = [
        (name, elev)
        for name, elev in raw_elevations
        if not (multi_level and elev <= z_min + 0.05)
    ]

    grouped: dict[str, tuple[float, list[str]]] = {}
    for node in model.nodes:
        if node.restraint[0] and node.restraint[1]:
            continue
        z = float(node.xyz[2])
        if multi_level and z <= z_min + 0.05:
            continue

        matched_name = ""
        matched_elev = z
        best_dist = 0.2
        for name, elev in story_elevations:
            dist = abs(z - elev)
            if dist <= best_dist:
                best_dist = dist
                matched_name = name
                matched_elev = elev

        if not matched_name:
            z_round = round(z, 2)
            matched_name = f"Z={z_round:.2f}m"
            matched_elev = z_round

        if matched_name not in grouped:
            grouped[matched_name] = (matched_elev, [node.id])
        else:
            grouped[matched_name][1].append(node.id)

    ordered = sorted(grouped.items(), key=lambda kv: (kv[1][0], kv[0]))
    return [(story, node_ids) for story, (_, node_ids) in ordered]


def check_displacement_ratios(
    model: UsmModel,
    cases: list[str] | None = None,
    limit_ratio: float = 1.5,
) -> list[DisplacementRatioCheck]:
    """Check GB 50011 Section 3.4.3 torsional displacement irregularity ratios across stories."""
    if not has_story_concept(model):
        return []
    if model.results is None or not model.results.node_displacements or not model.nodes:
        return []

    story_nodes = _group_nonbase_nodes_by_story(model)
    if not story_nodes:
        return []

    available = list(model.results.node_displacements.keys())
    selected_cases = _select_lateral_cases(available, cases, model)
    warn_threshold = min(1.2, 0.95 * limit_ratio)

    checks: list[DisplacementRatioCheck] = []
    for case_name in selected_cases:
        case_disp = model.results.node_displacements.get(case_name, {})
        if not case_disp:
            continue

        for story, node_ids in story_nodes:
            u1_mm = [abs(case_disp[nid].u1) * 1000.0 for nid in node_ids if nid in case_disp]
            u2_mm = [abs(case_disp[nid].u2) * 1000.0 for nid in node_ids if nid in case_disp]
            avg_x = (sum(u1_mm) / len(u1_mm)) if u1_mm else 0.0
            avg_y = (sum(u2_mm) / len(u2_mm)) if u2_mm else 0.0
            dom_avg = max(avg_x, avg_y)

            for direction, vals in (("X", u1_mm), ("Y", u2_mm)):
                if not vals:
                    continue
                avg_mm = sum(vals) / len(vals)
                if avg_mm <= max(1e-3, 0.05 * dom_avg):
                    continue
                max_mm = max(vals)
                disp_ratio = max_mm / avg_mm

                if disp_ratio > limit_ratio:
                    status = CheckStatus.FAIL
                elif disp_ratio > warn_threshold:
                    status = CheckStatus.WARN
                else:
                    status = CheckStatus.PASS

                checks.append(
                    DisplacementRatioCheck(
                        story=story,
                        direction=direction,
                        case_name=case_name,
                        max_disp_mm=max_mm,
                        avg_disp_mm=avg_mm,
                        disp_ratio=disp_ratio,
                        limit_ratio=limit_ratio,
                        status=status,
                    )
                )

    return checks


def check_grid_deflection(
    model: UsmModel,
    cases: list[str] | None = None,
) -> dict[str, float | str] | None:
    """Check SPACE_GRID peak vertical deflection ``max(|u3|)`` against JGJ 7-2010 ``L_short / 250``."""
    if model.results is None or not model.results.node_displacements or not model.nodes:
        return None

    xs = [float(n.xyz[0]) for n in model.nodes]
    ys = [float(n.xyz[1]) for n in model.nodes]
    x_span = max(xs) - min(xs)
    y_span = max(ys) - min(ys)

    if x_span <= 1e-6 and y_span <= 1e-6:
        return None
    l_short = min(x_span, y_span) if (x_span > 1e-6 and y_span > 1e-6) else max(x_span, y_span)
    limit_mm = (l_short * 1000.0) / 250.0

    available = list(model.results.node_displacements.keys())
    selected_cases = [c for c in cases if c in available] if cases is not None else available

    max_disp_mm = -1.0
    governing_case = ""
    governing_node = ""
    for case_name in selected_cases:
        for node_id, disp in model.results.node_displacements[case_name].items():
            val_mm = abs(float(disp.u3)) * 1000.0
            if val_mm > max_disp_mm:
                max_disp_mm = val_mm
                governing_case = case_name
                governing_node = node_id

    if max_disp_mm < 0.0:
        return None

    utilization = max_disp_mm / max(limit_mm, 1e-9)
    if utilization > 1.0:
        status = CheckStatus.FAIL
    elif utilization > 0.95:
        status = CheckStatus.WARN
    else:
        status = CheckStatus.PASS

    return {
        "max_deflection_mm": round(max_disp_mm, 3),
        "limit_mm": round(limit_mm, 3),
        "l_short_m": round(l_short, 3),
        "utilization": round(utilization, 4),
        "governing_case": governing_case,
        "governing_node": governing_node,
        "status": status.value,
    }


def run_global_checks(
    model: UsmModel,
    system: StructureSystem | None = None,
    cases: list[str] | None = None,
) -> GlobalCheckSummary:
    """Aggregate GB 50011 period, story drift, torsional ratio, grid deflection, and base reactions."""
    resolved_system = system if system is not None else infer_structure_system(model)
    is_space_grid = resolved_system == StructureSystem.SPACE_GRID
    period_check = None if is_space_grid else check_period_ratio(model)
    drift_checks = [] if is_space_grid else check_story_drifts(model, resolved_system, cases=cases)
    disp_ratio_checks = [] if is_space_grid else check_displacement_ratios(model, cases=cases)
    deflection_check = (
        check_grid_deflection(model, cases=cases)
        if is_space_grid
        else None
    )

    base_reactions_summary: dict[str, dict[str, float]] = {}
    if model.results is not None:
        for case_name, rxn in model.results.base_reactions.items():
            base_reactions_summary[case_name] = {
                "fx": float(rxn.fx),
                "fy": float(rxn.fy),
                "fz": float(rxn.fz),
                "mx": float(rxn.mx),
                "my": float(rxn.my),
                "mz": float(rxn.mz),
            }

    statuses: list[CheckStatus] = []
    if period_check is not None:
        statuses.append(period_check.status)
    statuses.extend(c.status for c in drift_checks)
    statuses.extend(c.status for c in disp_ratio_checks)
    if deflection_check is not None:
        statuses.append(CheckStatus(str(deflection_check["status"])))

    return GlobalCheckSummary(
        structure_system=resolved_system,
        period_check=period_check,
        drift_checks=drift_checks,
        disp_ratio_checks=disp_ratio_checks,
        max_drift_utilization=max((c.utilization for c in drift_checks), default=0.0),
        max_disp_ratio=max((c.disp_ratio for c in disp_ratio_checks), default=1.0),
        base_reactions_summary=base_reactions_summary,
        deflection_check_mm=deflection_check,
        overall_status=_worst_status(statuses),
    )


__all__ = [
    "DRIFT_LIMIT_DENOMINATORS",
    "check_displacement_ratios",
    "check_grid_deflection",
    "check_period_ratio",
    "check_story_drifts",
    "infer_structure_system",
    "run_global_checks",
]
