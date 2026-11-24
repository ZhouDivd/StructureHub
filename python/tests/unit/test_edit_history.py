"""Tests for the incremental (command-based) edit history of ModelEditSession."""

from __future__ import annotations

import pytest

from structai.usm import (
    LineLoad,
    Material,
    Member,
    Meta,
    Node,
    Section,
    UsmModel,
    compute_csi_axes,
)
from structai.viewer.editor import ModelEditSession


def _make_chain_model(member_count: int = 200) -> UsmModel:
    nodes = [Node(id=f"N{i}", xyz=(float(i), 0.0, 0.0)) for i in range(member_count + 1)]
    members = [
        Member(
            id=f"M{i}",
            i_node=f"N{i}",
            j_node=f"N{i + 1}",
            section_id="SEC_A",
            role="beam",
            local_axes=compute_csi_axes((float(i), 0.0, 0.0), (float(i + 1), 0.0, 0.0)),
        )
        for i in range(member_count)
    ]
    return UsmModel(
        meta=Meta(project="history-test"),
        materials=[
            Material(id="Q355", type="steel", grade="Q355", e=2.06e8, nu=0.3, density=78.5)
        ],
        sections=[Section(id="SEC_A", shape="rect", dims={"b": 0.3, "h": 0.6}, material_id="Q355")],
        nodes=nodes,
        members=members,
        load_patterns=[],
        loads={"line": [LineLoad(member_id="M0", pattern="DEAD", val_i=-10.0, val_j=-10.0)]},
    )


def test_history_stores_patches_not_model_copies() -> None:
    model = _make_chain_model()
    session = ModelEditSession(model)
    session.assign_member_role([f"M{i}" for i in range(10)], "column")
    session.assign_node_restraint(["N0"], (True, True, True, True, True, True))
    session.add_point_load("N5", "LIVE", (0.0, 0.0, -5.0))

    stats = session.history_stats()
    assert stats["undo_entries"] == 3
    # 10 members + 1 node + 1 load + 1 pattern = 13 touched objects,
    # versus 201 nodes + 200 members if every step had snapshotted the model.
    assert stats["touched_objects"] <= 14
    assert stats["touched_objects"] < len(model.members) / 10


def test_section_assignment_undo_removes_created_section() -> None:
    model = _make_chain_model(20)
    session = ModelEditSession(model)
    before = len(session.model.sections)

    changed = session.assign_member_section(["M0", "M1"], "H500x250x10x16")
    assert changed == 2
    assert len(session.model.sections) == before + 1
    new_id = session.model.sections[-1].id
    assert all(m.section_id == new_id for m in session.model.members if m.id in {"M0", "M1"})

    assert session.undo() is True
    assert len(session.model.sections) == before
    assert all(m.section_id == "SEC_A" for m in session.model.members if m.id in {"M0", "M1"})

    assert session.redo() is True
    assert len(session.model.sections) == before + 1


def test_role_and_release_edits_round_trip() -> None:
    session = ModelEditSession(_make_chain_model(10))
    session.assign_member_role(["M1"], "brace")
    session.assign_member_releases(
        ["M1"],
        (False, False, False, False, True, True),
        (False, False, False, False, True, True),
    )

    member = next(m for m in session.model.members if m.id == "M1")
    assert member.role == "brace"
    assert member.releases_i[4] is True

    session.undo()
    member = next(m for m in session.model.members if m.id == "M1")
    assert member.releases_i == (False, False, False, False, False, False)
    assert member.role == "brace"

    session.undo()
    member = next(m for m in session.model.members if m.id == "M1")
    assert member.role == "beam"

    session.redo()
    session.redo()
    member = next(m for m in session.model.members if m.id == "M1")
    assert member.role == "brace"
    assert member.releases_i[4] is True


def test_load_edit_creates_and_rolls_back_pattern() -> None:
    session = ModelEditSession(_make_chain_model(4))
    session.add_point_load("N2", "EQ_X", (10.0, 0.0, 0.0))
    assert any(lp.id == "EQ_X" for lp in session.model.load_patterns)
    assert any(pl.pattern == "EQ_X" for pl in session.model.loads.point)

    session.undo()
    assert not any(lp.id == "EQ_X" for lp in session.model.load_patterns)
    assert not any(pl.pattern == "EQ_X" for pl in session.model.loads.point)


def test_replace_existing_and_clear_loads_restore_order() -> None:
    session = ModelEditSession(_make_chain_model(4))
    session.add_point_load("N2", "DEAD", (0.0, 0.0, -1.0))
    session.add_point_load("N2", "DEAD", (0.0, 0.0, -9.0), replace_existing=True)
    assert len(session.model.loads.point) == 1
    assert session.model.loads.point[0].forces[2] == pytest.approx(-9.0)

    session.undo()
    assert len(session.model.loads.point) == 1
    assert session.model.loads.point[0].forces[2] == pytest.approx(-1.0)

    session.add_point_load("N3", "LIVE", (0.0, 0.0, -2.0))
    removed = session.clear_node_loads("N3", "LIVE")
    assert removed == 1
    session.undo()
    assert any(pl.node_id == "N3" for pl in session.model.loads.point)


def test_member_deletion_restores_members_and_line_loads() -> None:
    session = ModelEditSession(_make_chain_model(6))
    before_members = len(session.model.members)
    before_lines = len(session.model.loads.line)

    assert session.delete_members(["M0"]) == 1
    assert len(session.model.members) == before_members - 1
    assert len(session.model.loads.line) == before_lines - 1

    assert session.undo() is True
    assert len(session.model.members) == before_members
    assert len(session.model.loads.line) == before_lines
    assert session.model.members[0].id == "M0"

    assert session.redo() is True
    assert len(session.model.members) == before_members - 1


def test_history_trimmed_to_max_history() -> None:
    session = ModelEditSession(_make_chain_model(20), max_history=3)
    for i in range(5):
        session.assign_member_role([f"M{i}"], "column")

    assert len(session.undo_stack) == 3
    assert session.history_stats()["max_history"] == 3
    assert session.undo() and session.undo() and session.undo()
    assert session.can_undo is False
    # The two oldest entries were dropped from history but their effect remains.
    roles = {m.id: m.role for m in session.model.members if m.id in {f"M{i}" for i in range(5)}}
    assert roles["M0"] == "column"
    assert roles["M1"] == "column"
    assert roles["M2"] == "beam"
    assert roles["M4"] == "beam"


def test_edit_labels_exposed_for_ui() -> None:
    session = ModelEditSession(_make_chain_model(4))
    session.assign_member_role(["M0"], "column")
    assert session.undo_label == "Assign role column"
    assert session.redo_label is None
    session.undo()
    assert session.redo_label == "Assign role column"
    assert session.history_labels == []
