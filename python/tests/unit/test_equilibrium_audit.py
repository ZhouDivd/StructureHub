"""Tests for the solver-independent equilibrium audit, including combinations."""

from __future__ import annotations

import pytest

from structai.benchmarks.equilibrium import audit_load_pattern, audit_model
from structai.usm import (
    Combination,
    LoadPattern,
    Material,
    Member,
    Meta,
    Node,
    PointLoad,
    ReactionResult,
    Section,
    UsmModel,
    UsmResults,
    compute_csi_axes,
)


def _single_member_model(*, density: float = 0.0) -> UsmModel:
    return UsmModel(
        meta=Meta(project="audit-test"),
        materials=[
            Material(id="Q355", type="steel", grade="Q355", e=2.06e8, nu=0.3, density=density)
        ],
        sections=[Section(id="SEC", shape="rect", dims={"b": 0.3, "h": 0.6}, material_id="Q355")],
        nodes=[
            Node(id="N0", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
            Node(id="N1", xyz=(3.0, 0.0, 0.0)),
        ],
        members=[
            Member(
                id="M0",
                i_node="N0",
                j_node="N1",
                section_id="SEC",
                role="beam",
                local_axes=compute_csi_axes((0.0, 0.0, 0.0), (3.0, 0.0, 0.0)),
            )
        ],
        load_patterns=[
            LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0),
            LoadPattern(id="LIVE", type="live", self_weight_factor=0.0),
        ],
        loads={"point": [PointLoad(node_id="N1", pattern="LIVE", forces=(0.0, 0.0, -100.0, 0.0, 0.0, 0.0))]},
    )


def test_pattern_without_self_weight_matches_exactly() -> None:
    model = _single_member_model()
    model.load_patterns[0] = LoadPattern(id="DEAD", type="dead", self_weight_factor=0.0)
    model.results = UsmResults(
        base_reactions={"LIVE": ReactionResult(fx=0.0, fy=0.0, fz=100.0, mx=0.0, my=0.0, mz=0.0)}
    )
    audit = audit_load_pattern(model, "LIVE")
    assert audit.kind == "pattern"
    assert audit.total_applied_kN[2] == pytest.approx(-100.0)
    assert audit.expected_reaction_kN[2] == pytest.approx(100.0)
    assert audit.relative_error == pytest.approx(0.0, abs=1e-12)
    assert audit.passed is True


def test_self_weight_resultant_uses_density_and_section_area() -> None:
    model = _single_member_model(density=25.0)
    # rect 0.3 x 0.6 => A = 0.18 m^2, L = 3 m, gamma = 25 kN/m^3 => 13.5 kN
    model.results = UsmResults(
        base_reactions={"DEAD": ReactionResult(fx=0.0, fy=0.0, fz=13.5, mx=0.0, my=0.0, mz=0.0)}
    )
    audit = audit_load_pattern(model, "DEAD")
    assert audit.member_self_weight_kN[2] == pytest.approx(-13.5)
    assert audit.expected_reaction_kN[2] == pytest.approx(13.5)
    assert audit.passed is True


def test_combination_is_superposition_of_patterns() -> None:
    model = _single_member_model(density=25.0)
    model.combinations = [Combination(id="ULS", factors={"DEAD": 1.3, "LIVE": 1.5})]
    # DEAD 13.5 kN, LIVE 100 kN => 1.3*13.5 + 1.5*100 = 167.55 kN
    model.results = UsmResults(
        base_reactions={
            "DEAD": ReactionResult(fx=0.0, fy=0.0, fz=13.5, mx=0.0, my=0.0, mz=0.0),
            "LIVE": ReactionResult(fx=0.0, fy=0.0, fz=100.0, mx=0.0, my=0.0, mz=0.0),
            "ULS": ReactionResult(fx=0.0, fy=0.0, fz=167.55, mx=0.0, my=0.0, mz=0.0),
        }
    )
    audit = audit_load_pattern(model, "ULS")
    assert audit.kind == "combination"
    assert audit.factors == {"DEAD": 1.3, "LIVE": 1.5}
    assert audit.total_applied_kN[2] == pytest.approx(-167.55)
    assert audit.passed is True
    assert audit.relative_error == pytest.approx(0.0, abs=1e-12)


def test_wrong_combination_factor_is_flagged() -> None:
    model = _single_member_model(density=25.0)
    model.combinations = [Combination(id="ULS", factors={"DEAD": 1.3, "LIVE": 1.5})]
    model.results = UsmResults(
        base_reactions={
            "DEAD": ReactionResult(fx=0.0, fy=0.0, fz=13.5, mx=0.0, my=0.0, mz=0.0),
            "LIVE": ReactionResult(fx=0.0, fy=0.0, fz=100.0, mx=0.0, my=0.0, mz=0.0),
            # solver used 1.2 instead of 1.5 for LIVE
            "ULS": ReactionResult(fx=0.0, fy=0.0, fz=137.55, mx=0.0, my=0.0, mz=0.0),
        }
    )
    audit = audit_load_pattern(model, "ULS")
    assert audit.passed is False
    assert audit.relative_error == pytest.approx((167.55 - 137.55) / 167.55, rel=1e-6)


def test_audit_model_covers_all_result_cases() -> None:
    model = _single_member_model()
    model.load_patterns[0] = LoadPattern(id="DEAD", type="dead", self_weight_factor=0.0)
    model.combinations = [Combination(id="SLS", factors={"LIVE": 1.0})]
    model.results = UsmResults(
        base_reactions={
            "LIVE": ReactionResult(fx=0.0, fy=0.0, fz=100.0, mx=0.0, my=0.0, mz=0.0),
            "SLS": ReactionResult(fx=0.0, fy=0.0, fz=100.0, mx=0.0, my=0.0, mz=0.0),
            "UNKNOWN": ReactionResult(fx=0.0, fy=0.0, fz=0.0, mx=0.0, my=0.0, mz=0.0),
        }
    )
    audits = audit_model(model)
    kinds = {a.pattern_id: a.kind for a in audits}
    assert kinds["LIVE"] == "pattern"
    assert kinds["SLS"] == "combination"
    # Unknown case ids are still audited against an empty resultant (0 vs 0 here).
    assert kinds["UNKNOWN"] == "pattern"
