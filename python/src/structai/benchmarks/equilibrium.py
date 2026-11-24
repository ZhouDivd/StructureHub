"""Solver-independent load-resultant recomputation for global equilibrium audits.

Given only a USM model (geometry, unit weights, loads), recompute the total load
resultant of every load pattern *and combination* and compare it with the
solver's base reactions.  This is a *known-answer* check: ``sum(reactions) +
sum(applied loads) = 0`` must hold regardless of the structural system, so it
catches unit, sign and load-transfer errors that pure self-consistency tests
cannot see.  Combination rows additionally verify that the solver applied the
declared factors, because a combination's reaction is a linear superposition of
the pattern reactions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Sequence

from pydantic import BaseModel, Field

from structai.usm.schema import UsmModel
from structai.usm.sections import section_area_m2

Vec3 = tuple[float, float, float]


def polygon_area_m2(points: Sequence[Sequence[float]]) -> float:
    """Planar polygon area in 3D via Newell's method (m^2)."""
    n = len(points)
    if n < 3:
        return 0.0
    nx = ny = nz = 0.0
    for i in range(n):
        x1, y1, z1 = (float(v) for v in points[i])
        x2, y2, z2 = (float(v) for v in points[(i + 1) % n])
        nx += y1 * z2 - z1 * y2
        ny += z1 * x2 - x1 * z2
        nz += x1 * y2 - y1 * x2
    return 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz)


class PatternAudit(BaseModel):
    """Independent resultant vs. solver base reaction for one pattern/combination."""

    pattern_id: str
    kind: str = "pattern"
    self_weight_factor: float = 0.0
    factors: dict[str, float] = Field(default_factory=dict)
    point_load_kN: Vec3 = (0.0, 0.0, 0.0)
    line_load_kN: Vec3 = (0.0, 0.0, 0.0)
    area_load_kN: Vec3 = (0.0, 0.0, 0.0)
    member_self_weight_kN: Vec3 = (0.0, 0.0, 0.0)
    area_self_weight_kN: Vec3 = (0.0, 0.0, 0.0)
    total_applied_kN: Vec3 = (0.0, 0.0, 0.0)
    expected_reaction_kN: Vec3 = (0.0, 0.0, 0.0)
    solver_reaction_kN: Vec3 | None = None
    residual_kN: Vec3 | None = None
    relative_error: float | None = None
    tolerance: float = 0.005
    passed: bool | None = None
    notes: list[str] = Field(default_factory=list)


def _add(*vectors: Vec3) -> Vec3:
    return (
        sum(v[0] for v in vectors),
        sum(v[1] for v in vectors),
        sum(v[2] for v in vectors),
    )


def _neg(v: Vec3) -> Vec3:
    return (-v[0], -v[1], -v[2])


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _scale(v: Vec3, k: float) -> Vec3:
    return (v[0] * k, v[1] * k, v[2] * k)


def _gravity(value: float) -> Vec3:
    return (0.0, 0.0, -abs(value))


@dataclass
class _Resultant:
    """Recomputed load resultant of a single base pattern."""

    point: Vec3 = (0.0, 0.0, 0.0)
    line: Vec3 = (0.0, 0.0, 0.0)
    area_load: Vec3 = (0.0, 0.0, 0.0)
    member_sw: Vec3 = (0.0, 0.0, 0.0)
    area_sw: Vec3 = (0.0, 0.0, 0.0)
    self_weight_factor: float = 0.0
    notes: list[str] = field(default_factory=list)

    @property
    def total(self) -> Vec3:
        return _add(self.point, self.line, self.area_load, self.member_sw, self.area_sw)


def _pattern_resultant(model: UsmModel, pattern_id: str) -> _Resultant:
    """Recompute one base pattern's resultant from geometry, densities and loads."""
    materials = {m.id: m for m in model.materials}
    sections = {s.id: s for s in model.sections}
    nodes = {n.id: n.xyz for n in model.nodes}
    areas = {a.id: a for a in model.areas}
    pattern = next((p for p in model.load_patterns if p.id == pattern_id), None)
    out = _Resultant(self_weight_factor=pattern.self_weight_factor if pattern else 0.0)

    for load in model.loads.point:
        if load.pattern == pattern_id:
            out.point = _add(out.point, (load.forces[0], load.forces[1], load.forces[2]))

    for load in model.loads.line:
        if load.pattern != pattern_id:
            continue
        member = next((m for m in model.members if m.id == load.member_id), None)
        if member is None:
            out.notes.append(f"线荷载引用缺失杆件 {load.member_id}，未计入")
            continue
        if load.direction.strip().lower() != "gravity":
            out.notes.append(f"杆件 {load.member_id} 线荷载方向 {load.direction} 暂按 gravity 以外跳过")
            continue
        length = math.dist(nodes[member.i_node], nodes[member.j_node])
        w_avg = 0.5 * (load.val_i + load.val_j)
        out.line = _add(out.line, _gravity(w_avg * length * (load.dist_j - load.dist_i)))

    for load in model.loads.area:
        if load.pattern != pattern_id:
            continue
        area = areas.get(load.area_id)
        if area is None:
            out.notes.append(f"面荷载引用缺失面单元 {load.area_id}，未计入")
            continue
        if load.direction.strip().lower() != "gravity":
            out.notes.append(f"面单元 {load.area_id} 荷载方向 {load.direction} 非 gravity，跳过")
            continue
        surface = polygon_area_m2([nodes[nid] for nid in area.node_ids])
        out.area_load = _add(out.area_load, _gravity(load.value * surface))

    sw = out.self_weight_factor
    if sw > 0.0:
        member_sw = 0.0
        for member in model.members:
            section = sections[member.section_id]
            length = math.dist(nodes[member.i_node], nodes[member.j_node])
            member_sw += materials[section.material_id].density * section_area_m2(section) * length
        out.member_sw = (0.0, 0.0, -member_sw * sw)

        area_sw = 0.0
        for area in model.areas:
            surface = polygon_area_m2([nodes[nid] for nid in area.node_ids])
            area_sw += materials[area.material_id].density * area.thickness * surface
        out.area_sw = (0.0, 0.0, -area_sw * sw)
    return out


def _combination_resultant(model: UsmModel, combination_id: str) -> _Resultant:
    """Linearly superpose the base-pattern resultants declared in a combination."""
    combo = next(c for c in model.combinations if c.id == combination_id)
    total = _Resultant()
    for pattern_id, factor in combo.factors.items():
        part = _pattern_resultant(model, pattern_id)
        total.point = _add(total.point, _scale(part.point, factor))
        total.line = _add(total.line, _scale(part.line, factor))
        total.area_load = _add(total.area_load, _scale(part.area_load, factor))
        total.member_sw = _add(total.member_sw, _scale(part.member_sw, factor))
        total.area_sw = _add(total.area_sw, _scale(part.area_sw, factor))
        total.self_weight_factor += part.self_weight_factor * factor
    return total


def audit_load_pattern(
    model: UsmModel,
    pattern_id: str,
    *,
    tolerance: float = 0.005,
) -> PatternAudit:
    """Recompute one pattern (or combination) resultant and audit the solver reaction."""
    combination = next((c for c in model.combinations if c.id == pattern_id), None)
    if combination is not None:
        resultant = _combination_resultant(model, pattern_id)
        audit = PatternAudit(
            pattern_id=pattern_id,
            kind="combination",
            self_weight_factor=resultant.self_weight_factor,
            factors=dict(combination.factors),
            tolerance=tolerance,
        )
    else:
        resultant = _pattern_resultant(model, pattern_id)
        audit = PatternAudit(
            pattern_id=pattern_id,
            kind="pattern",
            self_weight_factor=resultant.self_weight_factor,
            tolerance=tolerance,
        )
    audit.notes.extend(resultant.notes)

    audit.point_load_kN = resultant.point
    audit.line_load_kN = resultant.line
    audit.area_load_kN = resultant.area_load
    audit.member_self_weight_kN = resultant.member_sw
    audit.area_self_weight_kN = resultant.area_sw
    audit.total_applied_kN = resultant.total
    audit.expected_reaction_kN = _neg(resultant.total)

    results = model.results
    if results is None or not results.base_reactions:
        return audit
    reaction = results.base_reactions.get(pattern_id)
    if reaction is None:
        audit.notes.append(f"结果中缺少工况 {pattern_id} 的基底反力")
        return audit

    solver_vec: Vec3 = (reaction.fx, reaction.fy, reaction.fz)
    audit.solver_reaction_kN = solver_vec
    residual = _sub(solver_vec, audit.expected_reaction_kN)
    audit.residual_kN = residual
    denom = max(math.sqrt(sum(c * c for c in audit.expected_reaction_kN)), 1.0)
    audit.relative_error = math.sqrt(sum(c * c for c in residual)) / denom
    audit.passed = audit.relative_error <= tolerance
    if not audit.passed and resultant.self_weight_factor > 0.0:
        audit.notes.append(
            "含自重项存在差异：可能来自求解器端杆件净长/端部刚域或面单元自重的建模差异，"
            "需人工确认；该差异不代表平衡恒等式本身失效。"
        )
    return audit


def audit_model(
    model: UsmModel,
    *,
    pattern_ids: Sequence[str] | None = None,
    tolerance: float = 0.005,
) -> list[PatternAudit]:
    """Audit every requested case (default: all cases present in results)."""
    if pattern_ids is None:
        if model.results is not None and model.results.base_reactions:
            pattern_ids = list(model.results.base_reactions)
        else:
            pattern_ids = [p.id for p in model.load_patterns]
    return [audit_load_pattern(model, pid, tolerance=tolerance) for pid in pattern_ids]


__all__ = [
    "PatternAudit",
    "audit_load_pattern",
    "audit_model",
    "polygon_area_m2",
]
