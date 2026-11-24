"""Known-answer tests: closed-form solutions, independent load arithmetic, extraction."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from structai.benchmarks import analytic
from structai.benchmarks.cases import all_cases, make_cantilever_case
from structai.benchmarks.equilibrium import audit_load_pattern, audit_model, polygon_area_m2
from structai.benchmarks.runner import evaluate_case
from structai.usm.schema import (
    Area,
    AreaLoad,
    DisplacementResult,
    LineLoad,
    LoadPattern,
    LocalAxes,
    Material,
    Member,
    MemberForceResult,
    Meta,
    Node,
    PointLoad,
    ReactionResult,
    Section,
    UsmModel,
    UsmResults,
    load_usm,
)
from structai.usm.validate import validate_usm

REPO = Path(__file__).resolve().parents[3]


def test_closed_form_values():
    """δ=PL^3/3EI and δ=PL/EA reproduce hand-computed values."""
    assert analytic.cantilever_tip_deflection(10.0, 3.0, 2.06e8, 0.2 * 0.4**3 / 12.0) == pytest.approx(
        4.095873786e-4, rel=1e-6
    )
    assert analytic.cantilever_base_moment(10.0, 3.0) == pytest.approx(30.0)
    assert analytic.axial_bar_shortening(100.0, 2.0, 2.06e8, 0.01) == pytest.approx(
        9.708737864e-5, rel=1e-6
    )
    assert analytic.simply_supported_udl_midspan_moment(5.0, 6.0) == pytest.approx(22.5)
    assert analytic.simply_supported_udl_reaction(5.0, 6.0) == pytest.approx(15.0)


def test_closed_form_scaling_laws():
    """Doubling load doubles response; doubling cantilever length multiplies δ by 8."""
    e, i = 2.06e8, 1.0e-3
    d1 = analytic.cantilever_tip_deflection(10.0, 3.0, e, i)
    assert analytic.cantilever_tip_deflection(20.0, 3.0, e, i) == pytest.approx(2.0 * d1)
    assert analytic.cantilever_tip_deflection(10.0, 6.0, e, i) == pytest.approx(8.0 * d1)


def test_benchmark_models_are_valid_usm():
    for case in all_cases():
        errors = validate_usm(case.model)
        assert not errors, f"{case.case_id}: {errors}"
        assert case.expectations, case.case_id


def test_evaluate_case_with_known_answer_results():
    """Feeding the closed-form answers back must pass; a 5% error must fail."""
    case = make_cantilever_case()
    delta = case.expectations[0].expected
    solved = case.model.model_copy(deep=True)
    solved.results = UsmResults(
        node_displacements={
            "BENCH": {
                "NT": DisplacementResult(u1=delta, u2=0.0, u3=0.0, r1=0.0, r2=0.0, r3=0.0)
            }
        },
        member_forces={
            "BENCH": {
                "C1": MemberForceResult(
                    stations=[0.0, 3.0],
                    p=[0.0, 0.0],
                    v2=[0.0, 0.0],
                    v3=[0.0, 0.0],
                    t=[0.0, 0.0],
                    m2=[0.0, 0.0],
                    m3=[-30.0, 0.0],
                )
            }
        },
        base_reactions={"BENCH": ReactionResult(fx=-10.0, fy=0.0, fz=0.0, mx=0.0, my=0.0, mz=0.0)},
    )
    outcomes = evaluate_case(case, solved)
    assert len(outcomes) == 3
    assert all(r.passed for r in outcomes)
    assert outcomes[1].actual == pytest.approx(30.0)  # absolute value of base moment

    solved.results.node_displacements["BENCH"]["NT"].u1 = delta * 1.05
    failed = evaluate_case(case, solved)
    assert not failed[0].passed
    assert failed[0].rel_error == pytest.approx(0.05, rel=1e-6)


def test_polygon_area_on_inclined_plane():
    assert polygon_area_m2([(0, 0, 0), (3, 0, 0), (3, 4, 0), (0, 4, 0)]) == pytest.approx(12.0)
    inclined = [(0, 0, 0), (3, 0, 3), (3, 4, 3), (0, 4, 0)]
    assert polygon_area_m2(inclined) == pytest.approx(12.0 * math.sqrt(2.0))


def _synthetic_model() -> UsmModel:
    """Small model with hand-computable resultants for every load type."""
    return UsmModel(
        meta=Meta(project="AUDIT_Synthetic"),
        materials=[Material(id="C", type="concrete", grade="C30", e=3e7, nu=0.2, density=25.0)],
        sections=[Section(id="S20", shape="rect", dims={"b": 0.2, "h": 0.2}, material_id="C")],
        nodes=[
            Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True,) * 6),
            Node(id="N2", xyz=(0.0, 0.0, 2.0)),
            Node(id="N3", xyz=(3.0, 0.0, 2.0)),
            Node(id="N4", xyz=(3.0, 3.0, 2.0)),
            Node(id="N5", xyz=(0.0, 3.0, 2.0)),
        ],
        members=[
            Member(
                id="C1",
                i_node="N1",
                j_node="N2",
                section_id="S20",
                role="column",
                local_axes=LocalAxes(e1=(0.0, 0.0, 1.0), e2=(1.0, 0.0, 0.0), e3=(0.0, 1.0, 0.0)),
            )
        ],
        areas=[
            Area(id="SLAB", node_ids=["N2", "N3", "N4", "N5"], type="slab", thickness=0.15, material_id="C")
        ],
        load_patterns=[
            LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0),
            LoadPattern(id="LIVE", type="live", self_weight_factor=0.0),
            LoadPattern(id="WIND_X", type="wind", self_weight_factor=0.0),
        ],
        loads={
            "point": [
                PointLoad(node_id="N2", pattern="DEAD", forces=(0.0, 0.0, -3.0, 0.0, 0.0, 0.0)),
                PointLoad(node_id="N2", pattern="WIND_X", forces=(10.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
            ],
            "line": [
                LineLoad(member_id="C1", pattern="DEAD", direction="gravity", val_i=4.0, val_j=4.0)
            ],
            "area": [
                AreaLoad(area_id="SLAB", pattern="DEAD", value=1.5),
                AreaLoad(area_id="SLAB", pattern="LIVE", value=2.0),
            ],
        },
    )


def test_independent_resultants_close_on_synthetic_model():
    """Hand arithmetic: column self weight 2, slab self weight 33.75, etc."""
    model = _synthetic_model()
    audit = audit_load_pattern(model, "DEAD")
    assert audit.member_self_weight_kN[2] == pytest.approx(-2.0)  # 25*0.04*2
    assert audit.area_self_weight_kN[2] == pytest.approx(-33.75)  # 25*0.15*9
    assert audit.area_load_kN[2] == pytest.approx(-13.5)  # 1.5*9
    assert audit.line_load_kN[2] == pytest.approx(-8.0)  # 4*2
    assert audit.point_load_kN[2] == pytest.approx(-3.0)
    assert audit.expected_reaction_kN[2] == pytest.approx(60.25)

    # A solver that reports exactly the independent resultant passes the audit.
    model.results = UsmResults(
        base_reactions={
            "DEAD": ReactionResult(fx=0.0, fy=0.0, fz=60.25, mx=0.0, my=0.0, mz=0.0),
            "LIVE": ReactionResult(fx=0.0, fy=0.0, fz=18.0, mx=0.0, my=0.0, mz=0.0),
            "WIND_X": ReactionResult(fx=-10.0, fy=0.0, fz=0.0, mx=0.0, my=0.0, mz=0.0),
        },
    )
    audits = {a.pattern_id: a for a in audit_model(model)}
    assert all(a.passed for a in audits.values())
    assert audits["WIND_X"].expected_reaction_kN[0] == pytest.approx(-10.0)


def test_shipped_frame_model_matches_hand_arithmetic_and_flags_dead_difference():
    """Real shipped artifact: hand-computed load components, strict LIVE/WIND closure.

    DEAD shows a documented 81 kN difference; the test pins the *independent* arithmetic
    and requires the difference to be surfaced for review instead of silently accepted.
    """
    path = REPO / "output" / "rhino_frame_3story_results.json"
    model = load_usm(path)
    audits = {a.pattern_id: a for a in audit_model(model)}
    dead = audits["DEAD"]
    assert dead.member_self_weight_kN[2] == pytest.approx(-1579.5, abs=1e-6)
    assert dead.area_self_weight_kN[2] == pytest.approx(-1296.0, abs=1e-6)
    assert dead.area_load_kN[2] == pytest.approx(-648.0, abs=1e-6)
    assert dead.expected_reaction_kN[2] == pytest.approx(3523.5, abs=1e-6)
    assert dead.solver_reaction_kN[2] == pytest.approx(3442.5, abs=1e-6)
    assert dead.passed is False
    assert dead.notes  # the difference must be explained/flagged, never hidden

    assert audits["LIVE"].passed is True
    assert audits["LIVE"].relative_error < 1e-9
    assert audits["WIND_X"].passed is True


def test_shipped_wall_frame_model_wind_and_live_close_exactly():
    path = REPO / "output" / "rhino_wall_frame_6story_results.json"
    model = load_usm(path)
    audits = {a.pattern_id: a for a in audit_model(model)}
    for pattern_id in ("WIND_X", "LIVE"):
        assert audits[pattern_id].passed is True, audits[pattern_id].model_dump()
        assert audits[pattern_id].relative_error < 1e-9
