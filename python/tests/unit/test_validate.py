import pytest

from structai.usm import (
    Area,
    AreaLoad,
    Combination,
    LoadPattern,
    Loads,
    LocalAxes,
    Material,
    Member,
    Meta,
    Node,
    PointLoad,
    Section,
    UsmModel,
    assert_valid_usm,
    compute_csi_axes,
    validate_usm,
)


def _valid_model() -> UsmModel:
    return UsmModel(
        meta=Meta(project="ValTest"),
        materials=[Material(id="C30", type="concrete", grade="C30", e=3.0e7, nu=0.2, density=25.0)],
        sections=[Section(id="COL", shape="rect", dims={"b": 0.5, "h": 0.5}, material_id="C30")],
        nodes=[
            Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
            Node(id="N2", xyz=(0.0, 0.0, 3.6)),
            Node(id="N3", xyz=(6.0, 0.0, 3.6)),
            Node(id="N4", xyz=(6.0, 6.0, 3.6)),
        ],
        members=[
            Member(
                id="M1",
                i_node="N1",
                j_node="N2",
                section_id="COL",
                role="column",
                local_axes=compute_csi_axes((0.0, 0.0, 0.0), (0.0, 0.0, 3.6)),
            )
        ],
        areas=[Area(id="A1", node_ids=["N2", "N3", "N4"], type="slab", thickness=0.12, material_id="C30")],
        load_patterns=[LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)],
        loads=Loads(
            point=[PointLoad(node_id="N2", pattern="DEAD", forces=(1.0, 0.0, 0.0, 0.0, 0.0, 0.0))],
            area=[AreaLoad(area_id="A1", pattern="DEAD", direction="gravity", value=1.5)],
        ),
        combinations=[Combination(id="ULS", factors={"DEAD": 1.3})],
    )


def test_valid_model_passes() -> None:
    m = _valid_model()
    assert validate_usm(m) == []
    assert_valid_usm(m)


def test_duplicate_node_id_caught() -> None:
    m = _valid_model()
    m.nodes.append(Node(id="N1", xyz=(1.0, 1.0, 0.0)))
    errs = validate_usm(m)
    assert any("Duplicate node id: N1" in e for e in errs)


def test_duplicate_member_id_caught() -> None:
    m = _valid_model()
    m.members.append(m.members[0].model_copy())
    errs = validate_usm(m)
    assert any("Duplicate member id: M1" in e for e in errs)


def test_dangling_section_material_caught() -> None:
    m = _valid_model()
    m.sections[0].material_id = "UNKNOWN_MAT"
    errs = validate_usm(m)
    assert any("unknown material UNKNOWN_MAT" in e for e in errs)


def test_dangling_member_node_caught() -> None:
    m = _valid_model()
    m.members[0].j_node = "MISSING"
    errs = validate_usm(m)
    assert any("unknown j_node MISSING" in e for e in errs)


def test_zero_length_member_caught() -> None:
    m = _valid_model()
    m.nodes.append(Node(id="N1_DUP", xyz=(0.0, 0.0, 0.0)))
    m.members[0].j_node = "N1_DUP"
    errs = validate_usm(m)
    assert any("zero length" in e for e in errs)


def test_left_handed_local_axes_caught() -> None:
    m = _valid_model()
    m.members[0].local_axes = LocalAxes(e1=(0.0, 0.0, 1.0), e2=(1.0, 0.0, 0.0), e3=(0.0, -1.0, 0.0))
    with pytest.raises(ValueError, match="right-handed"):
        assert_valid_usm(m)
