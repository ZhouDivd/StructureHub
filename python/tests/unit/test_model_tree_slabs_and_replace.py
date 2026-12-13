"""Tests for slab/wall visibility in ModelTreePanel and in-tree section replacement."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from structai.usm import (
    Area,
    Member,
    Meta,
    Node,
    UsmModel,
    assert_valid_usm,
    compute_csi_axes,
    gb_concrete,
    gb_steel,
    parse_section,
)
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.editor import ModelEditSession
from structai.viewer.layout2d import AddSectionDialog, add_custom_section
from structai.viewer.panels_p2 import ModelTreePanel


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _make_two_story_model() -> UsmModel:
    mat_c = gb_concrete("C35")
    mat_s = gb_steel("Q355")
    sec_col = parse_section("COL500x500", mat_c.id).model_copy(update={"id": "COL500x500"})
    sec_bm = parse_section("HN700x300x13x24", mat_s.id).model_copy(
        update={"id": "HN700x300x13x24"}
    )
    sec_slab = parse_section("SLAB_120", mat_c.id).model_copy(update={"id": "SLAB_120"})
    sec_wall = parse_section("WALL_250", mat_c.id).model_copy(update={"id": "WALL_250"})

    grid_xy = [
        ("00", 0.0, 0.0),
        ("10", 6.0, 0.0),
        ("11", 6.0, 6.0),
        ("01", 0.0, 6.0),
    ]
    nodes: list[Node] = []
    for lvl, z in ((0, 0.0), (1, 4.0), (2, 8.0)):
        restraint = (True, True, True, True, True, True) if lvl == 0 else (False,) * 6
        for tag, x, y in grid_xy:
            nodes.append(Node(id=f"N{lvl}_{tag}", xyz=(x, y, z), restraint=restraint))
    node_map = {n.id: n for n in nodes}

    members: list[Member] = []
    for tag, _, _ in grid_xy:
        for lvl_i, lvl_j in ((0, 1), (1, 2)):
            ni = f"N{lvl_i}_{tag}"
            nj = f"N{lvl_j}_{tag}"
            axes = compute_csi_axes(node_map[ni].xyz, node_map[nj].xyz)
            members.append(
                Member(
                    id=f"C{lvl_j}_{tag}",
                    i_node=ni,
                    j_node=nj,
                    section_id="COL500x500",
                    role="column",
                    local_axes=axes,
                )
            )

    edge_pairs = [("00", "10"), ("10", "11"), ("11", "01"), ("01", "00")]
    for lvl in (1, 2):
        for idx, (a_tag, b_tag) in enumerate(edge_pairs, start=1):
            ni = f"N{lvl}_{a_tag}"
            nj = f"N{lvl}_{b_tag}"
            axes = compute_csi_axes(node_map[ni].xyz, node_map[nj].xyz)
            members.append(
                Member(
                    id=f"B{lvl}_{idx}",
                    i_node=ni,
                    j_node=nj,
                    section_id="HN700x300x13x24",
                    role="beam",
                    local_axes=axes,
                )
            )

    areas = [
        Area(
            id="SLAB_F1",
            node_ids=["N1_00", "N1_10", "N1_11", "N1_01"],
            type="slab",
            thickness=0.12,
            material_id=mat_c.id,
            section_id="SLAB_120",
        ),
        Area(
            id="SLAB_F2",
            node_ids=["N2_00", "N2_10", "N2_11", "N2_01"],
            type="slab",
            thickness=0.12,
            material_id=mat_c.id,
            section_id="SLAB_120",
        ),
        Area(
            id="WALL_F1",
            node_ids=["N0_00", "N0_10", "N1_10", "N1_00"],
            type="wall",
            thickness=0.25,
            material_id=mat_c.id,
            section_id="WALL_250",
        ),
    ]

    return UsmModel(
        meta=Meta(project="TwoStoryTreeTest", units="kN_m_C"),
        materials=[mat_c, mat_s],
        sections=[sec_col, sec_bm, sec_slab, sec_wall],
        nodes=nodes,
        members=members,
        areas=areas,
    )


def _find_leaf(panel: ModelTreePanel, story_prefix: str, role_text: str, sec_text: str):
    tree = panel.tree
    for i in range(tree.topLevelItemCount()):
        story_item = tree.topLevelItem(i)
        if not story_item.text(0).startswith(story_prefix):
            continue
        for j in range(story_item.childCount()):
            role_item = story_item.child(j)
            if role_item.text(0) != role_text:
                continue
            for k in range(role_item.childCount()):
                sec_item = role_item.child(k)
                if sec_item.text(0) == sec_text:
                    return sec_item
    return None


def test_model_tree_displays_slabs_and_walls_and_tracks_hidden_areas(qapp: QApplication) -> None:
    model = _make_two_story_model()
    panel = ModelTreePanel()
    emitted_areas: list[list[str]] = []
    panel.hiddenAreasChanged.connect(emitted_areas.append)

    panel.sync_from_model(model)

    slab1_leaf = _find_leaf(panel, "Story1", "楼板 Slab", "SLAB_120")
    wall1_leaf = _find_leaf(panel, "Story1", "剪力墙 Wall", "WALL_250")
    beam1_leaf = _find_leaf(panel, "Story1", "梁 Beam", "HN700x300x13x24")
    col1_leaf = _find_leaf(panel, "Story1", "柱 Column", "COL500x500")
    slab2_leaf = _find_leaf(panel, "Story2", "楼板 Slab", "SLAB_120")

    assert slab1_leaf is not None
    assert wall1_leaf is not None
    assert beam1_leaf is not None
    assert col1_leaf is not None
    assert slab2_leaf is not None

    assert slab1_leaf.data(0, Qt.ItemDataRole.UserRole) == []
    assert slab1_leaf.data(0, Qt.ItemDataRole.UserRole + 2) == ["SLAB_F1"]
    assert beam1_leaf.data(0, Qt.ItemDataRole.UserRole) == ["B1_1", "B1_2", "B1_3", "B1_4"]
    assert beam1_leaf.data(0, Qt.ItemDataRole.UserRole + 2) == []

    slab1_leaf.setCheckState(0, Qt.CheckState.Unchecked)
    qapp.processEvents()

    assert panel.collect_hidden_area_ids() == ["SLAB_F1"]
    assert panel.collect_hidden_member_ids() == []
    assert emitted_areas and emitted_areas[-1] == ["SLAB_F1"]
    assert sorted(panel.collect_global_section_ids("area", "SLAB_120")) == ["SLAB_F1", "SLAB_F2"]


def test_edit_session_assign_area_section_and_undo() -> None:
    model = _make_two_story_model()
    node_count_before = len(model.nodes)
    session = ModelEditSession(model)

    changed = session.assign_area_section(["SLAB_F1"], "150mm")
    assert changed == 1
    slab1 = next(a for a in session.model.areas if a.id == "SLAB_F1")
    assert slab1.section_id == "SLAB_150"
    assert slab1.thickness == pytest.approx(0.15)
    assert any(s.id == "SLAB_150" for s in session.model.sections)
    assert len(session.model.nodes) == node_count_before

    assert session.undo() is True
    slab1 = next(a for a in session.model.areas if a.id == "SLAB_F1")
    assert slab1.section_id == "SLAB_120"
    assert slab1.thickness == pytest.approx(0.12)
    assert len(session.model.nodes) == node_count_before

    assert session.redo() is True
    slab1 = next(a for a in session.model.areas if a.id == "SLAB_F1")
    assert slab1.section_id == "SLAB_150"
    assert slab1.thickness == pytest.approx(0.15)

    assert session.assign_area_section(["WALL_F1"], "WALL_300") == 1
    wall1 = next(a for a in session.model.areas if a.id == "WALL_F1")
    assert wall1.section_id == "WALL_300"
    assert wall1.thickness == pytest.approx(0.30)

    assert session.assign_member_section(["B1_1"], "HN800") == 1
    beam1 = next(m for m in session.model.members if m.id == "B1_1")
    assert beam1.section_id == "HN800x300x14x26"
    assert session.undo() is True
    beam1 = next(m for m in session.model.members if m.id == "B1_1")
    assert beam1.section_id == "HN700x300x13x24"


def test_viewer_tree_replace_member_and_slab_section_and_isolate(qapp: QApplication) -> None:
    model = _make_two_story_model()
    w = StructAIViewerWindow(model=model, headless_test=True)
    try:
        assert _find_leaf(w.model_tree_panel, "Story1", "楼板 Slab", "SLAB_120") is not None
        assert _find_leaf(w.model_tree_panel, "Story1", "剪力墙 Wall", "WALL_250") is not None

        w._on_tree_isolate_objects_requested([], ["SLAB_F1"])
        assert w._filter.member_ids == ["__NONE__"]
        assert w._filter.area_ids == ["SLAB_F1"]
        w._on_reset_filter()
        assert w._filter.member_ids == []
        assert w._filter.area_ids == []

        assert w.replace_section_for_objects("member", ["B1_1"], "HN800") == 1
        assert next(m for m in w._model.members if m.id == "B1_1").section_id == "HN800x300x14x26"
        assert _find_leaf(w.model_tree_panel, "Story1", "梁 Beam", "HN800x300x14x26") is not None

        assert w.replace_section_for_objects("area", ["SLAB_F1"], "SLAB_150") == 1
        assert next(a for a in w._model.areas if a.id == "SLAB_F1").section_id == "SLAB_150"
        assert next(a for a in w._model.areas if a.id == "SLAB_F2").section_id == "SLAB_120"
        assert _find_leaf(w.model_tree_panel, "Story1", "楼板 Slab", "SLAB_150") is not None

        assert w.undo_edit() is True
        slab1 = next(a for a in w._model.areas if a.id == "SLAB_F1")
        assert slab1.section_id == "SLAB_120"
        assert slab1.thickness == pytest.approx(0.12)

        all_slab_ids = w.model_tree_panel.collect_global_section_ids("area", "SLAB_120")
        assert w.replace_section_for_objects("area", all_slab_ids, "SLAB_180") == 2
        for aid in ("SLAB_F1", "SLAB_F2"):
            area = next(a for a in w._model.areas if a.id == aid)
            assert area.section_id == "SLAB_180"
            assert area.thickness == pytest.approx(0.18)

        assert w.undo_edit() is True
        for aid in ("SLAB_F1", "SLAB_F2"):
            area = next(a for a in w._model.areas if a.id == aid)
            assert area.section_id == "SLAB_120"
            assert area.thickness == pytest.approx(0.12)
    finally:
        w.close()


def test_add_section_dialog_supports_slab_and_wall(qapp: QApplication) -> None:
    model = _make_two_story_model()
    session = ModelEditSession(model)

    dlg = AddSectionDialog(existing_materials=["C30", "Q355"], default_shape="slab")
    assert dlg.current_shape() == "slab"
    assert dlg.section_id_edit.text() == "SLAB_120"
    assert dlg.material_combo.currentText() == "C30"

    dlg.thickness_spin.setValue(150.0)
    assert dlg.section_id_edit.text() == "SLAB_150"
    assert dlg.validate() is None
    assert dlg.values() == ("SLAB_150", "slab", {"thickness": 0.15}, "C30")

    sec_id, shape, dims_m, mat_id = dlg.values()
    sec_slab = add_custom_section(
        session,
        section_id=sec_id,
        shape=shape,
        dims_m=dims_m,
        material_id=mat_id,
    )
    assert sec_slab.id == "SLAB_150"
    assert sec_slab.shape == "slab"
    assert_valid_usm(session.model)
    assert session.assign_area_section(["SLAB_F1"], "SLAB_150") == 1
    slab1 = next(a for a in session.model.areas if a.id == "SLAB_F1")
    assert slab1.section_id == "SLAB_150"
    assert slab1.thickness == pytest.approx(0.15)

    idx_wall = dlg.shape_combo.findData("wall")
    assert idx_wall >= 0
    dlg.shape_combo.setCurrentIndex(idx_wall)
    dlg.thickness_spin.setValue(300.0)
    assert dlg.validate() is None
    assert dlg.values() == ("WALL_300", "wall", {"thickness": 0.3}, "C30")

    w_id, w_shape, w_dims, w_mat = dlg.values()
    sec_wall = add_custom_section(
        session,
        section_id=w_id,
        shape=w_shape,
        dims_m=w_dims,
        material_id=w_mat,
    )
    assert sec_wall.id == "WALL_300"
    assert sec_wall.shape == "wall"
    assert_valid_usm(session.model)
