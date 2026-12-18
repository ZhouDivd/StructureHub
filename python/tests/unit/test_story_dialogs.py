"""Offscreen Qt unit tests for story dialogs, Layout2DPanel std-floor badge & auto-sync."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox, QSpinBox

from structai.usm import StoryDef, assert_valid_usm
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.editor import ModelEditSession
from structai.viewer.layout2d import (
    StoryAssemblyRow,
    assemble_stories,
    create_story,
    draw_beam,
    ensure_stories,
    generate_orthogonal_frame_grid,
    make_blank_usm_model,
)
from structai.viewer.layout2d.panel import Layout2DPanel
from structai.viewer.layout2d.story_dialogs import (
    CopyStoryDialog,
    CreateStoryDialog,
    StoryAssemblyDialog,
)


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_base_session() -> ModelEditSession:
    model = make_blank_usm_model("story_dialogs_test")
    sess = ModelEditSession(model)
    generate_orthogonal_frame_grid(
        sess,
        x_spans=[6.0],
        y_spans=[5.0],
        story_heights=[4.2, 3.6],
    )
    sess.model.stories = ensure_stories(sess.model)
    return sess


def test_create_story_dialog_fields_and_execution() -> None:
    _app()
    sess = _make_base_session()
    stories = ensure_stories(sess.model)

    dlg = CreateStoryDialog(stories, active_story_no=2, light_theme=True)
    assert dlg.name_edit.text() == "3F"
    assert dlg.height_spin.value() == pytest.approx(3.6)
    assert dlg.ref_story_combo.isEnabled() is False

    # Switching to basement suggests B1 and keeps reference disabled
    idx_base = dlg.position_combo.findData("basement")
    assert idx_base >= 0
    dlg.position_combo.setCurrentIndex(idx_base)
    assert dlg.name_edit.text() == "B1"
    assert dlg.ref_story_combo.isEnabled() is False

    # Switching to above enables reference story combo and restores 3F
    idx_above = dlg.position_combo.findData("above")
    dlg.position_combo.setCurrentIndex(idx_above)
    assert dlg.ref_story_combo.isEnabled() is True
    assert dlg.name_edit.text() == "3F"

    vals = dlg.values()
    assert vals["position"] == "above"
    assert vals["reference_story_no"] == 2
    assert vals["std_floor_no"] is None
    assert vals["copy_verticals"] is True

    created = create_story(sess, **vals)
    assert created.name == "3F"
    assert len(sess.model.stories) == 3
    assert_valid_usm(sess.model)
    dlg.close()


def test_copy_story_dialog_modes_and_filters() -> None:
    _app()
    sess = _make_base_session()
    stories = ensure_stories(sess.model)

    dlg = CopyStoryDialog(stories, active_story_no=1, light_theme=False)
    assert dlg.source_combo.currentData() == 1
    assert dlg.mode_existing_radio.isChecked() is True
    assert dlg.target_list.count() == 1  # only story 2 (excludes source story 1)

    # Full copy supports standard-floor binding; partial filter forces independent copy
    item = dlg.target_list.item(0)
    assert item is not None
    item.setCheckState(Qt.CheckState.Checked)
    dlg.link_std_radio.setChecked(True)
    assert dlg.values()["link_standard_floor"] is True

    dlg.other_check.setChecked(False)
    dlg.load_check.setChecked(False)

    vals_existing = dlg.values()
    assert vals_existing["source_story_no"] == 1
    assert vals_existing["target_story_nos"] == [2]
    assert vals_existing["create_new_count"] == 0
    assert dlg.link_std_radio.isEnabled() is False
    assert vals_existing["link_standard_floor"] is False
    assert vals_existing["include_roles"] == {"column", "primary_beam", "brace", "truss"}
    assert vals_existing["include_loads"] is False

    # Switch to append-new-stories mode with custom height
    dlg.mode_new_radio.setChecked(True)
    dlg.new_count_spin.setValue(3)
    dlg.keep_height_check.setChecked(False)
    dlg.new_height_spin.setValue(3.3)
    dlg.other_check.setChecked(True)
    dlg.load_check.setChecked(True)

    vals_new = dlg.values()
    assert vals_new["target_story_nos"] is None
    assert vals_new["create_new_count"] == 3
    assert vals_new["new_height"] == pytest.approx(3.3)
    assert vals_new["include_roles"] is None
    assert vals_new["include_loads"] is True

    from structai.viewer.layout2d.story_ops import copy_story

    copied = copy_story(sess, **vals_new)
    assert len(copied) == 3
    assert len(sess.model.stories) == 5
    assert_valid_usm(sess.model)
    dlg.close()


def test_story_assembly_dialog_compression_recalc_and_row_ops() -> None:
    _app()
    # 8-floor building: B1 (std=1, 4.5m), 1F (std=2, 4.2m), 2F~6F (std=3, 3.6m x5), RF (std=4, 3.9m)
    stories = [
        StoryDef(no=1, name="B1", std_floor_no=1, bottom_z=-4.5, height=4.5, is_basement=True),
        StoryDef(no=2, name="1F", std_floor_no=2, bottom_z=0.0, height=4.2, is_basement=False),
        StoryDef(no=3, name="2F", std_floor_no=3, bottom_z=4.2, height=3.6, is_basement=False),
        StoryDef(no=4, name="3F", std_floor_no=3, bottom_z=7.8, height=3.6, is_basement=False),
        StoryDef(no=5, name="4F", std_floor_no=3, bottom_z=11.4, height=3.6, is_basement=False),
        StoryDef(no=6, name="5F", std_floor_no=3, bottom_z=15.0, height=3.6, is_basement=False),
        StoryDef(no=7, name="6F", std_floor_no=3, bottom_z=18.6, height=3.6, is_basement=False),
        StoryDef(no=8, name="RF", std_floor_no=4, bottom_z=22.2, height=3.9, is_basement=False),
    ]

    dlg = StoryAssemblyDialog(stories, light_theme=True)
    assert dlg.table.rowCount() == 4
    assert dlg.base_elevation_spin.value() == pytest.approx(-4.5)
    assert dlg.summary_label.text() == "标准层: 4 | 自然层: 8 | 地下室: 1 | 总高度: 30.60 m"

    # Check compressed row details & cumulative elevations
    assert dlg.table.item(0, 0).text() == "B1"
    assert dlg.table.item(2, 0).text() == "2F"
    assert dlg.table.item(2, 0).data(Qt.ItemDataRole.UserRole) == 3
    rep_spin = dlg.table.cellWidget(2, 3)
    assert isinstance(rep_spin, QSpinBox)
    assert rep_spin.value() == 5
    assert dlg.table.item(2, 4).text() == "4.200"
    assert dlg.table.item(2, 5).text() == "22.200"
    assert dlg.table.item(3, 5).text() == "26.100"

    # Live recalculation on base elevation & cell height change
    dlg.base_elevation_spin.setValue(-5.0)
    h_spin = dlg.table.cellWidget(2, 2)
    assert isinstance(h_spin, QDoubleSpinBox)
    h_spin.setValue(4.0)
    assert dlg.table.item(0, 4).text() == "-5.000"
    assert dlg.table.item(2, 5).text() == "23.700"
    assert "总高度: 32.60 m" in dlg.summary_label.text()

    # Add blank standard floor -> appends a new row referencing std_floor_no=5
    dlg._on_add_blank_std_floor()
    assert dlg.table.rowCount() == 5
    std_combo = dlg.table.cellWidget(4, 1)
    assert isinstance(std_combo, QComboBox)
    assert std_combo.currentData() == 5

    # Move row 4 up to row 3 and back down
    dlg.table.selectRow(4)
    dlg._on_move_up()
    assert dlg.table.currentRow() == 3
    assert dlg.table.item(4, 0).text() == "RF"
    dlg._on_move_down()
    assert dlg.table.currentRow() == 4
    assert dlg.table.item(3, 0).text() == "RF"

    # Delete added row & verify payload
    dlg.table.selectRow(4)
    dlg._on_delete_row()
    assert dlg.table.rowCount() == 4
    base_z, rows, include_loads = dlg.result_payload()
    assert base_z == pytest.approx(-5.0)
    assert include_loads is True
    assert [r.repeat_count for r in rows] == [1, 1, 5, 1]
    assert rows[2].source_story_no == 3
    dlg.close()


def test_layout2d_panel_linked_standard_floor_badge_and_auto_sync() -> None:
    _app()
    sess = _make_base_session()

    # Assemble 1F (std=1) + 2F repeated x4 (2F~5F sharing std=2)
    assembled = assemble_stories(
        sess,
        base_elevation_m=0.0,
        rows=[
            StoryAssemblyRow(
                name="1F", std_floor_no=1, height=4.2, repeat_count=1, source_story_no=1
            ),
            StoryAssemblyRow(
                name="2F", std_floor_no=2, height=3.6, repeat_count=4, source_story_no=2
            ),
        ],
        include_loads=True,
    )
    assert [s.name for s in assembled] == ["1F", "2F", "3F", "4F", "5F"]

    panel = Layout2DPanel(ensure_session=lambda: sess)
    panel.show()
    panel.sync_from_model(sess.model, sess, fit_view=True)

    # Select the linked [标准层 2] 2F~5F plane
    std2_idx = next(
        i
        for i in range(panel.plane_combo.count())
        if "[标准层 2] 2F~5F" in panel.plane_combo.itemText(i)
    )
    panel.plane_combo.setCurrentIndex(std2_idx)
    assert "[标准层 2] 2F~5F" in panel.plane_combo.currentText()
    assert panel.std_floor_badge.isVisible() is True
    assert panel.std_floor_badge.text() == "联动标准层 2 → 2F~5F (4层)"

    # Draw a diagonal beam on 2F -> _finish_edit auto-syncs 3F..5F (+4 members total)
    before_members = len(sess.model.members)
    draw_beam(sess, panel._active_plane, (0.0, 0.0), (6.0, 5.0), section_spec="BEAM300x600")
    panel._finish_edit("已绘制次梁")

    assert len(sess.model.members) == before_members + 4
    assert "已同步至同标准层其余 3 层" in panel.prompt_label.text()
    assert_valid_usm(sess.model)

    # Single undo reverts all 4 synced beams across 2F~5F
    assert sess.undo() is True
    assert len(sess.model.members) == before_members
    assert sess.redo() is True
    assert len(sess.model.members) == before_members + 4

    # Switching to 1F hides the standard-floor linkage badge
    panel.plane_combo.setCurrentIndex(0)
    assert panel.std_floor_badge.isVisible() is False
    panel.close()


def test_mainwindow_delete_and_section_edit_sync_linked_standard_floor() -> None:
    _app()
    sess = _make_base_session()
    assemble_stories(
        sess,
        base_elevation_m=0.0,
        rows=[
            StoryAssemblyRow(
                name="1F", std_floor_no=1, height=4.2, repeat_count=1, source_story_no=1
            ),
            StoryAssemblyRow(
                name="2F", std_floor_no=2, height=3.6, repeat_count=4, source_story_no=2
            ),
        ],
        include_loads=True,
    )

    win = StructAIViewerWindow(model=sess.model, headless_test=True)
    try:
        win.doc_tabs.show_layout2d_tab()
        l2d = win.layout2d_panel
        std2_idx = next(
            i
            for i in range(l2d.plane_combo.count())
            if "[标准层 2] 2F~5F" in l2d.plane_combo.itemText(i)
        )
        l2d.plane_combo.setCurrentIndex(std2_idx)

        # Pick a beam belonging to 2F (Z = 7.8 m)
        node_map = {n.id: n for n in win._model.nodes}
        beam_2f = next(
            m
            for m in win._model.members
            if m.role == "beam"
            and abs(node_map[m.i_node].xyz[2] - 7.8) < 0.05
            and abs(node_map[m.j_node].xyz[2] - 7.8) < 0.05
        )

        # 1. Section edit via workbench property panel syncs across 2F~5F & undoes in 1 step
        win._on_layout2d_selection_committed([("member", beam_2f.id)])
        win.workbench_panel.edit_section_combo.setCurrentText("BEAM400x700")
        win.workbench_panel.apply_section_btn.click()

        updated_400 = [m for m in win._model.members if m.section_id == "BEAM400x700"]
        assert len(updated_400) == 4
        assert win.undo_edit() is True
        assert all(m.section_id != "BEAM400x700" for m in win._model.members)

        # 2. Delete via 2D deleteRequested deletes across 2F~5F (-4 members) & undoes in 1 step
        before_count = len(win._model.members)
        win._on_layout2d_selection_committed([("member", beam_2f.id)])
        l2d.deleteRequested.emit()
        assert len(win._model.members) == before_count - 4
        assert win.undo_edit() is True
        assert len(win._model.members) == before_count
    finally:
        win.close()


def test_copy_story_dialog_single_story_hint_and_indicator_qss() -> None:
    from pathlib import Path

    from structai.viewer.themes import _CHECK_WHITE_SVG_URL, build_indicator_qss

    _app()
    assert Path(_CHECK_WHITE_SVG_URL).is_file()
    for is_light in (True, False):
        qss = build_indicator_qss(light=is_light)
        assert "QRadioButton::indicator:checked" in qss
        assert "QCheckBox::indicator:checked" in qss

    single_story = [StoryDef(no=1, name="Story1", std_floor_no=1, bottom_z=0.0, height=2.5)]
    dlg = CopyStoryDialog(single_story, active_story_no=1, light_theme=True)
    assert dlg.mode_existing_radio.isEnabled() is False
    assert dlg.mode_new_radio.isChecked() is True
    assert dlg.target_list.count() == 1
    assert dlg.target_list.item(0).data(Qt.ItemDataRole.UserRole) is None

    dlg.link_std_radio.click()
    assert dlg.link_std_radio.isChecked() is True
    assert dlg.independent_radio.isChecked() is False
    vals = dlg.values()
    assert vals["target_story_nos"] is None
    assert vals["create_new_count"] == 1
    assert vals["link_standard_floor"] is True
    dlg.close()


def test_copy_story_only_columns_and_primary_beams_excludes_secondary_walls_slabs() -> None:
    from structai.viewer.layout2d import (
        WorkingPlane,
        auto_generate_slabs_on_plane,
        batch_infill_secondary_beams,
        draw_brace,
        draw_shear_wall,
    )
    from structai.viewer.layout2d.story_ops import copy_story

    _app()
    model = make_blank_usm_model("selective_copy")
    sess = ModelEditSession(model)
    generate_orthogonal_frame_grid(
        sess,
        x_spans=[6.0],
        y_spans=[6.0],
        story_heights=[3.6],
    )
    sess.model.stories = ensure_stories(sess.model)
    st1 = sess.model.stories[0]
    plane = WorkingPlane(
        kind="story_plan",
        name=st1.name,
        origin_m=(0.0, 0.0, st1.top_z),
        z_bot_m=st1.bottom_z,
        z_top_m=st1.top_z,
        story_no=st1.no,
        std_floor_no=st1.std_floor_no,
    )

    # Add crossing batch secondary beams (role='beam' with pinned ends + interior crossing)
    batch_res = batch_infill_secondary_beams(sess, plane, x_beam_count=1, y_beam_count=1)
    assert len(batch_res["created_members"]) == 4
    draw_shear_wall(sess, plane, (0.0, 0.0), (6.0, 0.0))
    draw_brace(sess, plane, (0.0, 6.0), (6.0, 6.0))
    auto_generate_slabs_on_plane(sess, plane)
    sess.add_area_load(sess.model.areas[0].id, "DEAD", direction="gravity", value=2.5)

    cols_before = sum(1 for m in sess.model.members if m.role == "column")
    braces_before = sum(1 for m in sess.model.members if m.role == "brace")
    slabs_before = sum(1 for a in sess.model.areas if a.type == "slab")
    walls_before = sum(1 for a in sess.model.areas if a.type == "wall")
    loads_before = len(sess.model.loads.area)
    assert cols_before == 4
    assert braces_before == 1
    assert slabs_before >= 1
    assert walls_before == 1
    assert loads_before == 1

    # In CopyStoryDialog, keep ONLY columns and primary beams checked
    dlg = CopyStoryDialog(sess.model.stories, active_story_no=1, light_theme=True)
    dlg.other_check.setChecked(False)
    dlg.brace_check.setChecked(False)
    dlg.wall_check.setChecked(False)
    dlg.slab_check.setChecked(False)
    dlg.load_check.setChecked(False)
    vals = dlg.values()
    assert vals["include_roles"] == {"column", "primary_beam"}
    assert dlg.link_std_radio.isEnabled() is False

    copied = copy_story(sess, **vals)
    assert len(copied) == 1
    st2 = copied[0]

    # Verify Story 2 has ONLY columns and primary beams (0 secondary beams, 0 braces, 0 slabs, 0 walls)
    node_map = {n.id: n for n in sess.model.nodes}
    st2_cols = [
        m
        for m in sess.model.members
        if m.role == "column"
        and abs(min(node_map[m.i_node].xyz[2], node_map[m.j_node].xyz[2]) - st2.bottom_z) < 0.05
    ]
    st2_beams = [
        m
        for m in sess.model.members
        if m.role == "beam"
        and abs(0.5 * (node_map[m.i_node].xyz[2] + node_map[m.j_node].xyz[2]) - st2.top_z) < 0.05
    ]
    assert len(st2_cols) == 4
    # 4 perimeter spans split by X=3 and Y=3 -> 8 perimeter primary beam segments; 0 interior secondary beams
    assert len(st2_beams) == 8
    assert all(
        abs(node_map[m.i_node].xyz[0] - node_map[m.j_node].xyz[0]) > 0.1
        or abs(node_map[m.i_node].xyz[1] - node_map[m.j_node].xyz[1]) > 0.1
        for m in st2_beams
    )
    assert all(
        float(node_map[m.i_node].xyz[0]) in (0.0, 6.0)
        and float(node_map[m.j_node].xyz[0]) in (0.0, 6.0)
        or float(node_map[m.i_node].xyz[1]) in (0.0, 6.0)
        and float(node_map[m.j_node].xyz[1]) in (0.0, 6.0)
        for m in st2_beams
    )
    assert sum(1 for m in sess.model.members if m.role == "brace") == braces_before
    assert sum(1 for a in sess.model.areas if a.type == "slab") == slabs_before
    assert sum(1 for a in sess.model.areas if a.type == "wall") == walls_before
    assert len(sess.model.loads.area) == loads_before
    assert_valid_usm(sess.model)
    dlg.close()


def test_copy_story_excludes_unhinged_offset_secondary_beams_between_girders() -> None:
    from structai.viewer.layout2d import WorkingPlane, draw_beam
    from structai.viewer.layout2d.story_ops import copy_story

    _app()
    model = make_blank_usm_model("unhinged_sec")
    sess = ModelEditSession(model)
    generate_orthogonal_frame_grid(
        sess,
        x_spans=[6.0, 6.0],
        y_spans=[6.0, 6.0],
        story_heights=[3.6],
    )
    sess.model.stories = ensure_stories(sess.model)
    st1 = sess.model.stories[0]
    plane = WorkingPlane(
        kind="story_plan",
        name=st1.name,
        origin_m=(0.0, 0.0, st1.top_z),
        z_bot_m=st1.bottom_z,
        z_top_m=st1.top_z,
        story_no=st1.no,
        std_floor_no=st1.std_floor_no,
    )

    # Unhinged (pin_ends=False, group=None) slightly offset beam-to-beam secondary beams
    # spanning purely between horizontal primary girders (no columns/walls on X=2.8 or X=3.0)
    draw_beam(sess, plane, (2.8, 0.0), (2.8, 6.0), pin_ends=False)
    draw_beam(sess, plane, (3.0, 6.0), (3.0, 12.0), pin_ends=False)

    copied = copy_story(
        sess,
        source_story_no=1,
        create_new_count=1,
        include_roles={"column", "primary_beam"},
        include_slabs=False,
        include_walls=False,
        include_loads=False,
    )
    st2 = copied[0]
    node_map = {n.id: n for n in sess.model.nodes}
    st2_beams = [
        m
        for m in sess.model.members
        if m.role == "beam"
        and abs(0.5 * (node_map[m.i_node].xyz[2] + node_map[m.j_node].xyz[2]) - st2.top_z) < 0.05
    ]
    # None of the unhinged beam-to-beam beams at X=2.8 or X=3.0 should appear on Story 2
    for m in st2_beams:
        x1 = float(node_map[m.i_node].xyz[0])
        x2 = float(node_map[m.j_node].xyz[0])
        y1 = float(node_map[m.i_node].xyz[1])
        y2 = float(node_map[m.j_node].xyz[1])
        assert not (abs(x1 - x2) < 0.05 and abs(x1 - 2.8) < 0.05)
        assert not (abs(x1 - x2) < 0.05 and abs(x1 - 3.0) < 0.05)
        assert (x1 in (0.0, 2.8, 3.0, 6.0, 12.0)) and (y1 in (0.0, 6.0, 12.0))
        assert (x2 in (0.0, 2.8, 3.0, 6.0, 12.0)) and (y2 in (0.0, 6.0, 12.0))
