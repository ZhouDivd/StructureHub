"""Unit tests for the per-row eye visibility toggle in ``ModelTreePanel``.

These tests exercise the eye button presence, click behavior, check-state
two-way sync, tristate propagation, hidden text styling and re-sync recovery.
No real VTK renderer is started; the Qt platform is forced to ``offscreen``.
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from structai.usm import (
    Area,
    Member,
    Meta,
    Node,
    UsmModel,
    compute_csi_axes,
    gb_concrete,
    parse_section,
)
from structai.viewer.widgets.model_tree_panel import ModelTreePanel


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _make_model() -> UsmModel:
    mat_c = gb_concrete("C35")
    sec_col = parse_section("COL500x500", mat_c.id).model_copy(update={"id": "COL500x500"})

    grid_xy = [
        ("00", 0.0, 0.0),
        ("10", 6.0, 0.0),
        ("11", 6.0, 6.0),
        ("01", 0.0, 6.0),
    ]
    nodes: list[Node] = []
    for lvl, z in ((0, 0.0), (1, 4.0)):
        restraint = (True, True, True, True, True, True) if lvl == 0 else (False,) * 6
        for tag, x, y in grid_xy:
            nodes.append(Node(id=f"N{lvl}_{tag}", xyz=(x, y, z), restraint=restraint))
    node_map = {n.id: n for n in nodes}

    members: list[Member] = []
    for tag, section_id in (
        ("00", "COL500x500"),
        ("10", "COL500x500"),
        ("11", "COL600x600"),
        ("01", "COL600x600"),
    ):
        ni, nj = f"N0_{tag}", f"N1_{tag}"
        axes = compute_csi_axes(node_map[ni].xyz, node_map[nj].xyz)
        members.append(
            Member(
                id=f"C_{tag}",
                i_node=ni,
                j_node=nj,
                section_id=section_id,
                role="column",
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
        )
    ]

    return UsmModel(
        meta=Meta(project="EyeVisibilityTest", units="kN_m_C"),
        materials=[mat_c],
        sections=[sec_col],
        nodes=nodes,
        members=members,
        areas=areas,
    )


def _iter_items(panel: ModelTreePanel):
    for i in range(panel.tree.topLevelItemCount()):
        story = panel.tree.topLevelItem(i)
        yield story
        for j in range(story.childCount()):
            role = story.child(j)
            yield role
            for k in range(role.childCount()):
                yield role.child(k)


def _find_role(panel: ModelTreePanel, role_text: str):
    for story in _iter_items(panel):
        for j in range(story.childCount()):
            role = story.child(j)
            if role.text(0) == role_text:
                return role
    return None


def _find_leaf(panel: ModelTreePanel, role_text: str, sec_text: str):
    role = _find_role(panel, role_text)
    if role is None:
        return None
    for k in range(role.childCount()):
        sec = role.child(k)
        if sec.text(0) == sec_text:
            return sec
    return None


def _eye_button(panel: ModelTreePanel, item) -> QPushButton:
    container = panel.tree.itemWidget(item, 1)
    assert container is not None, "row widget should be attached to the count column"
    buttons = container.findChildren(QPushButton)
    assert len(buttons) == 1
    return buttons[0]


def _count_label(panel: ModelTreePanel, item) -> QLabel:
    container = panel.tree.itemWidget(item, 1)
    labels = container.findChildren(QLabel)
    assert labels, "count label should be present next to the eye button"
    return labels[0]


def test_eye_button_exists_on_each_level(qapp: QApplication) -> None:
    panel = ModelTreePanel()
    panel.sync_from_model(_make_model())

    items = list(_iter_items(panel))
    assert len(items) >= 6  # 1 story + 2 roles + 3 section leaves

    for item in items:
        btn = _eye_button(panel, item)
        assert btn.objectName() == "TreeEyeButton"
        assert not btn.isCheckable()
        _count_label(panel, item)

    col_leaf = _find_leaf(panel, "柱 Column", "COL500x500")
    slab_leaf = _find_leaf(panel, "楼板 Slab", "SLAB_120")
    assert col_leaf is not None and slab_leaf is not None
    assert col_leaf.checkState(0) == Qt.CheckState.Checked
    assert slab_leaf.checkState(0) == Qt.CheckState.Checked


def test_eye_click_toggles_check_state_and_emits_signals(qapp: QApplication) -> None:
    panel = ModelTreePanel()
    emitted_members: list[list[str]] = []
    emitted_areas: list[list[str]] = []
    replace_requests: list[tuple] = []
    panel.hiddenMembersChanged.connect(emitted_members.append)
    panel.hiddenAreasChanged.connect(emitted_areas.append)
    panel.replaceSectionRequested.connect(lambda *args: replace_requests.append(args))

    panel.sync_from_model(_make_model())
    col_leaf = _find_leaf(panel, "柱 Column", "COL500x500")
    slab_leaf = _find_leaf(panel, "楼板 Slab", "SLAB_120")
    assert col_leaf is not None and slab_leaf is not None

    # Selection must stay untouched by the eye button.
    assert panel.tree.currentItem() is None

    _eye_button(panel, col_leaf).click()
    qapp.processEvents()
    assert col_leaf.checkState(0) == Qt.CheckState.Unchecked
    assert sorted(panel.collect_hidden_member_ids()) == ["C_00", "C_10"]
    assert panel.collect_hidden_area_ids() == []
    assert emitted_members and sorted(emitted_members[-1]) == ["C_00", "C_10"]
    assert panel.tree.currentItem() is None
    assert replace_requests == []

    _eye_button(panel, slab_leaf).click()
    qapp.processEvents()
    assert slab_leaf.checkState(0) == Qt.CheckState.Unchecked
    assert panel.collect_hidden_area_ids() == ["SLAB_F1"]
    assert emitted_areas and emitted_areas[-1] == ["SLAB_F1"]
    assert replace_requests == []

    # Toggle back: visibility restored, hidden collections empty.
    _eye_button(panel, col_leaf).click()
    _eye_button(panel, slab_leaf).click()
    qapp.processEvents()
    assert col_leaf.checkState(0) == Qt.CheckState.Checked
    assert slab_leaf.checkState(0) == Qt.CheckState.Checked
    assert panel.collect_hidden_member_ids() == []
    assert panel.collect_hidden_area_ids() == []


def test_hidden_leaf_uses_off_eye_strikethrough_and_stays_visible(qapp: QApplication) -> None:
    panel = ModelTreePanel()
    panel.sync_from_model(
        _make_model(),
        hidden_member_ids={"C_00", "C_10"},
        hidden_area_ids=set(),
    )
    col_leaf = _find_leaf(panel, "柱 Column", "COL500x500")
    assert col_leaf is not None
    assert col_leaf.checkState(0) == Qt.CheckState.Unchecked

    btn = _eye_button(panel, col_leaf)
    # Hidden rows keep the eye visible at the dedicated hidden opacity and off glyph.
    from PySide6.QtWidgets import QGraphicsOpacityEffect

    effect = btn.graphicsEffect()
    assert isinstance(effect, QGraphicsOpacityEffect)
    assert effect.opacity() == pytest.approx(0.85)
    assert btn.icon().cacheKey() == panel._eye_icon(True).cacheKey()

    font = col_leaf.font(0)
    assert font.strikeOut() is True
    assert not col_leaf.isHidden()

    visible_leaf = _find_leaf(panel, "柱 Column", "COL600x600")
    assert visible_leaf is not None
    visible_btn = _eye_button(panel, visible_leaf)
    assert visible_leaf.checkState(0) == Qt.CheckState.Checked
    assert visible_leaf.font(0).strikeOut() is False
    visible_effect = visible_btn.graphicsEffect()
    assert isinstance(visible_effect, QGraphicsOpacityEffect)
    # Idle (non-hovered, visible) rows render the eye at low opacity.
    assert visible_effect.opacity() == pytest.approx(0.25)
    assert visible_btn.icon().cacheKey() == panel._eye_icon(False).cacheKey()


def test_parent_tristate_stays_correct_and_parent_eye_restores_all(qapp: QApplication) -> None:
    panel = ModelTreePanel()
    emitted: list[list[str]] = []
    panel.hiddenMembersChanged.connect(emitted.append)
    panel.sync_from_model(_make_model())

    col_role = _find_role(panel, "柱 Column")
    col_leaf = _find_leaf(panel, "柱 Column", "COL500x500")
    other_leaf = _find_leaf(panel, "柱 Column", "COL600x600")
    assert col_role is not None and col_leaf is not None and other_leaf is not None

    _eye_button(panel, col_leaf).click()
    qapp.processEvents()
    assert col_leaf.checkState(0) == Qt.CheckState.Unchecked
    assert other_leaf.checkState(0) == Qt.CheckState.Checked
    # Auto-tristate parent: mixed children -> partially checked.
    assert col_role.checkState(0) == Qt.CheckState.PartiallyChecked
    assert sorted(panel.collect_hidden_member_ids()) == ["C_00", "C_10"]

    # Parent eye on a mixed group restores every child to visible.
    _eye_button(panel, col_role).click()
    qapp.processEvents()
    assert col_role.checkState(0) == Qt.CheckState.Checked
    assert col_leaf.checkState(0) == Qt.CheckState.Checked
    assert other_leaf.checkState(0) == Qt.CheckState.Checked
    assert panel.collect_hidden_member_ids() == []
    assert emitted and emitted[-1] == []


def test_resync_rebuilds_eye_state_correctly(qapp: QApplication) -> None:
    panel = ModelTreePanel()
    panel.sync_from_model(
        _make_model(),
        hidden_member_ids={"C_00", "C_10"},
        hidden_area_ids=set(),
    )
    first = _find_leaf(panel, "柱 Column", "COL500x500")
    assert first is not None
    assert first.checkState(0) == Qt.CheckState.Unchecked
    assert _eye_button(panel, first) is not None

    # Rebuild from the same model: eye states and widgets must be restored.
    panel.sync_from_model(
        _make_model(),
        hidden_member_ids={"C_00", "C_10"},
        hidden_area_ids=set(),
    )
    second = _find_leaf(panel, "柱 Column", "COL500x500")
    assert second is not None
    assert second.checkState(0) == Qt.CheckState.Unchecked
    rebuilt_btn = _eye_button(panel, second)
    assert rebuilt_btn is not None
    assert second.font(0).strikeOut() is True
    assert panel.collect_hidden_member_ids() == ["C_00", "C_10"]


def test_search_filter_and_expand_collapse_do_not_regress(qapp: QApplication) -> None:
    panel = ModelTreePanel()
    panel.sync_from_model(_make_model())

    panel.search_edit.setText("COL600")
    qapp.processEvents()
    col500 = _find_leaf(panel, "柱 Column", "COL500x500")
    col600 = _find_leaf(panel, "柱 Column", "COL600x600")
    slab = _find_leaf(panel, "楼板 Slab", "SLAB_120")
    assert col500 is not None and col600 is not None and slab is not None
    assert col500.isHidden() is True
    assert slab.isHidden() is True
    assert col600.isHidden() is False
    # Eye widgets remain attached on filtered rows.
    assert _eye_button(panel, col500) is not None
    assert _eye_button(panel, col600) is not None

    panel.tree.collapseAll()
    panel.tree.expandAll()
    qapp.processEvents()
    assert _eye_button(panel, col600) is not None

    panel.search_edit.setText("")
    qapp.processEvents()
    assert col500.isHidden() is False
    assert slab.isHidden() is False
