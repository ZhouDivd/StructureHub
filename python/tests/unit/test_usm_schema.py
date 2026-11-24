from pathlib import Path

import pytest
from pydantic import ValidationError

from structai.usm import (
    Combination,
    DisplacementResult,
    LoadPattern,
    Loads,
    Material,
    Member,
    MemberForceResult,
    Meta,
    ModalResult,
    Node,
    ReactionResult,
    Section,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    load_usm,
    save_usm,
)


def _sample_model() -> UsmModel:
    axes = compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 3.6))
    return UsmModel(
        meta=Meta(project="UnitSample", source="test"),
        materials=[Material(id="C30", type="concrete", grade="C30", e=3.0e7, nu=0.2, density=25.0)],
        sections=[Section(id="COL", shape="rect", dims={"b": 0.5, "h": 0.5}, material_id="C30")],
        nodes=[
            Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
            Node(id="N2", xyz=(0.0, 0.0, 3.6)),
        ],
        members=[
            Member(id="M1", i_node="N1", j_node="N2", section_id="COL", role="column", local_axes=axes)
        ],
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
        loads=Loads(),
        combinations=[Combination(id="COMB1", factors={"DEAD": 1.3})],
    )


def test_meta_defaults() -> None:
    meta = Meta(project="Demo")
    assert meta.usm_version == "0.1"
    assert meta.units == "kN_m_C"


def test_save_and_load_roundtrip(tmp_path: Path) -> None:
    model = _sample_model()
    out = tmp_path / "sample.json"
    save_usm(model, out)
    loaded = load_usm(out)
    assert loaded == model


def test_extra_fields_forbidden() -> None:
    with pytest.raises(ValidationError):
        Meta(project="Demo", unexpected_field=123)  # type: ignore[call-arg]


def test_node_restraint_tuple() -> None:
    n = Node(id="N0", xyz=(1.0, 2.0, 3.0), restraint=(True, False, True, False, False, False), tags=["base"])
    assert n.restraint[0] is True
    assert n.restraint[1] is False
    assert n.tags == ["base"]


def test_results_roundtrip(tmp_path: Path) -> None:
    model = _sample_model()
    model.results = UsmResults(
        modal=[ModalResult(mode=1, period_s=0.35, frequency_hz=2.857)],
        base_reactions={"DEAD": ReactionResult(fx=0.0, fy=0.0, fz=100.0, mx=0.0, my=0.0, mz=0.0)},
        node_displacements={
            "DEAD": {
                "N2": DisplacementResult(
                    u1=0.0, u2=0.0, u3=-0.001, r1=0.0, r2=0.0, r3=0.0
                )
            }
        },
        member_forces={
            "DEAD": {
                "M1": MemberForceResult(
                    stations=[0.0, 3.6], p=[-100.0, -90.0], v2=[0.0, 0.0], v3=[0.0, 0.0],
                    t=[0.0, 0.0], m2=[0.0, 0.0], m3=[0.0, 0.0],
                )
            }
        },
    )
    out = tmp_path / "with_results.json"
    save_usm(model, out)
    loaded = load_usm(out)
    assert loaded.results is not None
    assert loaded.results.base_reactions["DEAD"].fz == pytest.approx(100.0)
    assert loaded.results.member_forces["DEAD"]["M1"].p[0] == pytest.approx(-100.0)
