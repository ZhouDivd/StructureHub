"""Reference benchmark models whose correct answers are known in closed form.

All cases use ``density = 0`` and ``self_weight_factor = 0`` so the analytical solution
is exact (no self-weight, no rigid-zone correction), isolating bending/axial behaviour.
Units follow USM ``kN-m-C`` throughout.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from structai.benchmarks import analytic
from structai.usm.schema import (
    LineLoad,
    LoadPattern,
    LocalAxes,
    Material,
    Member,
    Meta,
    Node,
    PointLoad,
    Section,
    UsmModel,
)

_STEEL = Material(
    id="Q355B", type="steel", grade="Q355B", e=2.06e8, nu=0.3, density=0.0, fy=355000.0
)
_SECTION = Section(id="BENCH_200x400", shape="rect", dims={"b": 0.2, "h": 0.4}, material_id="Q355B")
_I3 = 0.2 * 0.4**3 / 12.0  # 1.0666667e-3 m^4
_E = 2.06e8  # kPa


class BenchmarkExpectation(BaseModel):
    """One closed-form target value to be compared against solver output."""

    kind: Literal["node_displacement", "member_force_abs", "base_reaction"]
    target_id: str
    case_name: str = "BENCH"
    component: str
    expected: float
    tolerance_rel: float = 0.02
    reference: str


class BenchmarkCase(BaseModel):
    """A USM model plus the analytical answers it must reproduce."""

    case_id: str
    title: str
    description: str
    model: UsmModel
    expectations: list[BenchmarkExpectation] = Field(default_factory=list)


def make_cantilever_case() -> BenchmarkCase:
    """Tip-loaded cantilever column: delta=P*L^3/(3EI), |M_base|=P*L."""
    length, load = 3.0, 10.0
    model = UsmModel(
        meta=Meta(project="BENCH_Cantilever"),
        materials=[_STEEL],
        sections=[_SECTION],
        nodes=[
            Node(id="NB", xyz=(0.0, 0.0, 0.0), restraint=(True,) * 6),
            Node(id="NT", xyz=(0.0, 0.0, length)),
        ],
        members=[
            Member(
                id="C1",
                i_node="NB",
                j_node="NT",
                section_id=_SECTION.id,
                role="column",
                local_axes=LocalAxes(e1=(0.0, 0.0, 1.0), e2=(1.0, 0.0, 0.0), e3=(0.0, 1.0, 0.0)),
            )
        ],
        load_patterns=[LoadPattern(id="BENCH", type="other", self_weight_factor=0.0)],
        loads={"point": [PointLoad(node_id="NT", pattern="BENCH", forces=(load, 0.0, 0.0, 0.0, 0.0, 0.0))]},
    )
    delta = analytic.cantilever_tip_deflection(load, length, _E, _I3)
    return BenchmarkCase(
        case_id="cantilever_tip_load",
        title="悬臂柱端部集中力",
        description=f"L={length}m，P={load}kN（局部 2 轴），b=0.2m h=0.4m，I3={_I3:.6e}m^4，无自重",
        model=model,
        expectations=[
            BenchmarkExpectation(
                kind="node_displacement",
                target_id="NT",
                component="u1",
                expected=delta,
                reference="δ = P·L³/(3·E·I3)",
            ),
            BenchmarkExpectation(
                kind="member_force_abs",
                target_id="C1",
                component="m3_i",
                expected=analytic.cantilever_base_moment(load, length),
                tolerance_rel=0.005,
                reference="|M3(i)| = P·L",
            ),
            BenchmarkExpectation(
                kind="base_reaction",
                target_id="BENCH",
                component="fx",
                expected=-load,
                tolerance_rel=0.001,
                reference="ΣFx = 0 → R = −P",
            ),
        ],
    )


def make_simply_supported_case() -> BenchmarkCase:
    """Simply supported beam under UDL: delta=5wL^4/(384EI), M_mid=w*L^2/8."""
    length, w = 6.0, 5.0
    section = _SECTION
    nodes = [
        Node(id="NA", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, False, False, False)),
        Node(id="NM", xyz=(length / 2.0, 0.0, 0.0)),
        Node(id="NB", xyz=(length, 0.0, 0.0), restraint=(False, True, True, False, False, False)),
    ]
    axes = LocalAxes(e1=(1.0, 0.0, 0.0), e2=(0.0, 0.0, 1.0), e3=(0.0, -1.0, 0.0))
    members = [
        Member(
            id=mid,
            i_node=i,
            j_node=j,
            section_id=section.id,
            role="beam",
            local_axes=axes,
        )
        for mid, i, j in (("B1", "NA", "NM"), ("B2", "NM", "NB"))
    ]
    model = UsmModel(
        meta=Meta(project="BENCH_SimplySupported"),
        materials=[_STEEL],
        sections=[section],
        nodes=nodes,
        members=members,
        load_patterns=[LoadPattern(id="BENCH", type="other", self_weight_factor=0.0)],
        loads={
            "line": [
                LineLoad(member_id=mid, pattern="BENCH", direction="gravity", val_i=w, val_j=w)
                for mid in ("B1", "B2")
            ]
        },
    )
    return BenchmarkCase(
        case_id="simply_supported_udl",
        title="简支梁均布荷载",
        description=f"L={length}m，w={w}kN/m（gravity），跨中设节点 NM，无自重",
        model=model,
        expectations=[
            BenchmarkExpectation(
                kind="node_displacement",
                target_id="NM",
                component="u3",
                expected=-analytic.simply_supported_udl_midspan_deflection(w, length, _E, _I3),
                reference="δ = −5·w·L⁴/(384·E·I3)",
            ),
            BenchmarkExpectation(
                kind="member_force_abs",
                target_id="B1",
                component="m3_j",
                expected=analytic.simply_supported_udl_midspan_moment(w, length),
                reference="|M3|跨中 = w·L²/8",
            ),
            BenchmarkExpectation(
                kind="base_reaction",
                target_id="BENCH",
                component="fz",
                expected=2.0 * analytic.simply_supported_udl_reaction(w, length),
                tolerance_rel=0.001,
                reference="ΣFz = 0 → R = w·L",
            ),
        ],
    )


def make_axial_case() -> BenchmarkCase:
    """Axially compressed prismatic bar: delta=P*L/(E*A)."""
    length, load = 2.0, 100.0
    section = Section(id="BENCH_100x100", shape="rect", dims={"b": 0.1, "h": 0.1}, material_id="Q355B")
    model = UsmModel(
        meta=Meta(project="BENCH_AxialBar"),
        materials=[_STEEL],
        sections=[section],
        nodes=[
            Node(id="NBO", xyz=(0.0, 0.0, 0.0), restraint=(True,) * 6),
            Node(id="NTO", xyz=(0.0, 0.0, length)),
        ],
        members=[
            Member(
                id="BAR",
                i_node="NBO",
                j_node="NTO",
                section_id=section.id,
                role="column",
                local_axes=LocalAxes(e1=(0.0, 0.0, 1.0), e2=(1.0, 0.0, 0.0), e3=(0.0, 1.0, 0.0)),
            )
        ],
        load_patterns=[LoadPattern(id="BENCH", type="other", self_weight_factor=0.0)],
        loads={"point": [PointLoad(node_id="NTO", pattern="BENCH", forces=(0.0, 0.0, -load, 0.0, 0.0, 0.0))]},
    )
    return BenchmarkCase(
        case_id="axial_bar_compression",
        title="轴心受压杆",
        description=f"L={length}m，P={load}kN（−Z），A=0.01m²，无自重",
        model=model,
        expectations=[
            BenchmarkExpectation(
                kind="node_displacement",
                target_id="NTO",
                component="u3",
                expected=-analytic.axial_bar_shortening(load, length, _E, 0.01),
                tolerance_rel=0.005,
                reference="δ = −P·L/(E·A)",
            ),
            BenchmarkExpectation(
                kind="member_force_abs",
                target_id="BAR",
                component="p_i",
                expected=load,
                tolerance_rel=0.005,
                reference="|P| = 100 kN（压）",
            ),
            BenchmarkExpectation(
                kind="base_reaction",
                target_id="BENCH",
                component="fz",
                expected=load,
                tolerance_rel=0.001,
                reference="ΣFz = 0 → R = +P",
            ),
        ],
    )


def all_cases() -> list[BenchmarkCase]:
    """All built-in reference cases."""
    return [make_cantilever_case(), make_simply_supported_case(), make_axial_case()]


__all__ = [
    "BenchmarkCase",
    "BenchmarkExpectation",
    "all_cases",
    "make_axial_case",
    "make_cantilever_case",
    "make_simply_supported_case",
]
