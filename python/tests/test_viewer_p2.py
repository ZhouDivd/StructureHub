"""Tests for P2 VTK Workbench features: Model Tree, Attribute Coloring, Results Table, Multi-Viewport, Plan/Elevation."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from structai.usm import load_usm
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.state import CameraPreset, ColorBy, PickEvent, extract_grid_axes

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DOME = REPO_ROOT / "output" / "dome_30m_k6" / "dome_30m_k6_results.json"


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _sample_model_path() -> Path:
    if SAMPLE_DOME.is_file():
        return SAMPLE_DOME
    pytest.skip("No sample USM results model available under output/")


def test_p2_attribute_coloring_and_legend(qapp: QApplication) -> None:
    path = _sample_model_path()
    w = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        for cb in (ColorBy.SECTION, ColorBy.MATERIAL, ColorBy.STORY, ColorBy.DC_BAND):
            scene = w.set_color_by(cb)
            assert scene is not None
            assert scene.categorical_entries, f"Expected categorical entries for {cb}"
            spec = w._current_legend_spec()
            assert spec is not None and spec.is_categorical
            assert len(spec.entries) == len(scene.categorical_entries)
    finally:
        w.close()


def test_p2_model_tree_visibility_and_isolation(qapp: QApplication) -> None:
    path = _sample_model_path()
    w = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        tree = w.model_tree_panel.tree
        assert tree.topLevelItemCount() >= 1
        story_item = tree.topLevelItem(0)
        assert story_item.childCount() >= 1
        role_item = story_item.child(0)
        assert role_item.childCount() >= 1
        sec_item = role_item.child(0)
        sec_mids = list(sec_item.data(0, Qt.ItemDataRole.UserRole) or [])
        assert sec_mids

        total_members = len(w._model.members)
        sec_item.setCheckState(0, Qt.CheckState.Unchecked)
        qapp.processEvents()
        assert len(w._scene.member_ids_rendered) == total_members - len(sec_mids)

        w._on_tree_isolate_requested(sec_mids)
        assert set(w._scene.member_ids_rendered) == set(sec_mids)

        w._on_reset_filter()
        assert len(w._scene.member_ids_rendered) == total_members
    finally:
        w.close()


def test_p2_results_table_bidirectional_linkage(qapp: QApplication) -> None:
    path = _sample_model_path()
    w = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        tbl = w.results_table_panel.table
        assert tbl.rowCount() == len(w._model.members)

        target_mid = w._model.members[0].id
        w.handle_pick_event(PickEvent(object_type="member", object_id=target_mid))
        selected_rows = tbl.selectionModel().selectedRows()
        assert selected_rows
        picked_row_id = tbl.item(selected_rows[0].row(), 0).text()
        assert picked_row_id == target_mid

        second_mid = w._model.members[-1].id
        w.results_table_panel.memberSelected.emit(second_mid)
        assert w._selected_object == ("member", second_mid)
    finally:
        w.close()


def test_p2_multi_viewport_split(qapp: QApplication) -> None:
    path = _sample_model_path()
    w = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        w.set_viewport_layout("1x2")
        assert w.viewport_stack.currentIndex() == 1
        assert len(w.multi_viewport.panes) == 2

        w.set_viewport_layout("2x2")
        assert w.viewport_stack.currentIndex() == 1
        assert len(w.multi_viewport.panes) == 4

        w.set_viewport_layout("1x1")
        assert w.viewport_stack.currentIndex() == 0
        assert len(w.multi_viewport.panes) == 0
    finally:
        w.close()


def test_p2_plan_and_elevation_views(qapp: QApplication) -> None:
    path = _sample_model_path()
    model = load_usm(path)
    xs, ys = extract_grid_axes(model)
    assert xs and ys

    w = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        assert w.plan_elev_panel.plan_combo.count() >= 1
        assert w.plan_elev_panel.elev_combo.count() >= 2

        w.set_plan_view("Story1", 8.0, tol=1.0)
        assert w._options.camera_preset == CameraPreset.TOP
        assert w._filter.clip_box is not None

        w.set_elevation_view("X", xs[0], tol=0.5)
        assert w._options.camera_preset == CameraPreset.RIGHT
        assert w._filter.clip_box is not None

        w.set_elevation_view("Y", ys[0], tol=0.5)
        assert w._options.camera_preset == CameraPreset.FRONT
        assert w._filter.clip_box is not None

        w.reset_3d_view()
        assert w._options.camera_preset == CameraPreset.ISO
        assert w._filter.clip_box is None
    finally:
        w.close()


def test_geometry_node_and_member_edits_with_undo_redo(qapp: QApplication) -> None:
    path = _sample_model_path()
    w = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        n_nodes_orig = len(w._model.nodes)
        n_mems_orig = len(w._model.members)

        # 1. Add two nodes and connect them via pick-to-connect mode
        nid1 = w.add_node_at((1000.0, 0.0, 0.0))
        nid2 = w.add_node_at((1000.0, 5.0, 0.0))
        assert nid1 and nid2
        assert len(w._model.nodes) == n_nodes_orig + 2

        w.workbench_panel.pick_connect_btn.setChecked(True)
        w.handle_pick_event(PickEvent(object_type="node", object_id=nid1))
        assert w.workbench_panel.member_i_edit.text() == nid1
        w.handle_pick_event(PickEvent(object_type="node", object_id=nid2))
        assert len(w._model.members) == n_mems_orig + 1
        new_mid = w._model.members[-1].id
        w.workbench_panel.pick_connect_btn.setChecked(False)

        # 2. Move node and verify CSI local axis e1 updates & undo restores
        assert w.move_selected_node((1000.0, 0.0, 5.0), node_id=nid2)
        moved_mem = next(m for m in w._model.members if m.id == new_mid)
        assert abs(moved_mem.local_axes.e1[2] - 1.0) < 1e-6
        assert w.undo_edit()
        reverted_mem = next(m for m in w._model.members if m.id == new_mid)
        assert abs(reverted_mem.local_axes.e1[1] - 1.0) < 1e-6

        # 3. Split member into 3 segments (adds 2 nodes, replaces 1 member with 3)
        sub_ids = w.split_selected_member(segments=3, member_id=new_mid)
        assert len(sub_ids) == 3
        assert len(w._model.nodes) == n_nodes_orig + 4
        assert len(w._model.members) == n_mems_orig + 3
        assert w.undo_edit()
        assert len(w._model.nodes) == n_nodes_orig + 2
        assert len(w._model.members) == n_mems_orig + 1

        # 4. Delete node cascades to connected member, and undo restores both
        deleted = w.delete_selected_nodes(node_ids=[nid2])
        assert deleted == 1
        assert len(w._model.nodes) == n_nodes_orig + 1
        assert len(w._model.members) == n_mems_orig
        assert w.undo_edit()
        assert len(w._model.nodes) == n_nodes_orig + 2
        assert len(w._model.members) == n_mems_orig + 1
        assert w.edit_session.validate() == []
    finally:
        w.close()


def test_3d_viewport_left_click_picking_nodes_and_members(qapp: QApplication) -> None:
    path = _sample_model_path()
    w = StructAIViewerWindow(model_path=path, headless_test=False)
    try:
        w.show()
        qapp.processEvents()
        w.plotter.render()

        renderer = w.plotter.renderer

        def world_to_display(xyz: tuple[float, float, float]) -> tuple[float, float]:
            renderer.SetWorldPoint(xyz[0], xyz[1], xyz[2], 1.0)
            renderer.WorldToDisplay()
            pt = renderer.GetDisplayPoint()
            return float(pt[0]), float(pt[1])

        # 1. Pick a member midpoint directly in 3D (even with slabs visible!)
        node_map = {n.id: n for n in w._model.nodes}
        mem = w._model.members[0]
        p1 = node_map[mem.i_node].xyz
        p2 = node_map[mem.j_node].xyz
        mid = (0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1]), 0.5 * (p1[2] + p2[2]))
        mx, my = world_to_display(mid)
        evt_m = w._pick_at_display_pos(mx, my)
        assert evt_m is not None and evt_m.object_type == "member"
        assert evt_m.object_id

        # 2. Enable show_nodes and pick a node directly in 3D
        w._options.show_nodes = True
        w.refresh_scene(reset_camera=False)
        qapp.processEvents()
        w.plotter.render()

        target_node = w._model.nodes[0]
        nx, ny = world_to_display(target_node.xyz)
        evt_n = w._pick_at_display_pos(nx, ny)
        assert evt_n is not None and evt_n.object_type == "node"
        assert evt_n.object_id
    finally:
        w.close()


def test_toggle_preserves_camera_and_results_table_in_right_tabs(qapp: QApplication) -> None:
    path = _sample_model_path()
    w = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        # Results table lives in right_tabs, not bottom dock
        assert w.right_tabs.indexOf(w.results_table_panel) >= 0
        assert w.log_dock.widget() is w.log_view

        # Move camera to a custom zoomed-in position, then toggle extruded sections
        custom_cam = [(12.0, 14.0, 10.0), (8.0, 7.0, 4.0), (0.0, 0.0, 1.0)]
        w.plotter.camera_position = custom_cam
        before = tuple(tuple(round(c, 3) for c in v) for v in w.plotter.camera_position)
        w._on_toggle_option("show_extruded_sections", False)
        after = tuple(tuple(round(c, 3) for c in v) for v in w.plotter.camera_position)
        assert after == before, f"Camera reset unexpectedly: {before} -> {after}"
    finally:
        w.close()


def test_extruded_highlight_and_recent_files(qapp: QApplication) -> None:
    path = _sample_model_path()
    w = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        # Recent files recorded automatically on load
        recent = w._recent_files_list()
        assert str(path.resolve()) in recent
        assert len(w.recent_menu.actions()) >= 2  # at least 1 entry + clear action

        # Extruded mode member highlight creates a 3D sleeve actor (non-empty cells > 1)
        assert w._scene.member_solids is not None
        mid = w._model.members[0].id
        w._render_focus_highlight("member", mid, move_camera=False)
        assert "focus_highlight" in w.plotter.renderer.actors

        # Extruded mode node highlight creates a sphere actor
        nid = w._model.nodes[0].id
        w._render_focus_highlight("node", nid, move_camera=False)
        assert "focus_highlight" in w.plotter.renderer.actors
    finally:
        w.close()
