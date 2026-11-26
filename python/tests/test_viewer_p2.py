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
SAMPLE_SINGLE_BAY = REPO_ROOT / "output" / "single_bay_solid_test" / "single_bay_frame_results.json"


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


def test_multi_select_batch_operations(qapp: QApplication) -> None:
    path = _sample_model_path()
    w = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        mids = [m.id for m in w._model.members[:3]]
        for mid in mids:
            w.handle_pick_event(PickEvent(object_type="member", object_id=mid), multi=True)
        w.set_selection(w._selected_objects, append=False)

        assert len(w._selected_objects) == 3
        assert w.workbench_panel.selection_count_label.text() == "已选: 3"
        assert "focus_highlight" in w.plotter.renderer.actors
        assert len(w.results_table_panel.table.selectionModel().selectedRows()) == 3

        # Toggle off one item, then toggle it back on
        w.handle_pick_event(PickEvent(object_type="member", object_id=mids[1]), multi=True)
        assert len(w._selected_objects) == 2
        w.handle_pick_event(PickEvent(object_type="member", object_id=mids[1]), multi=True)
        assert len(w._selected_objects) == 3

        # Batch section assignment to all 3 selected members
        assert w.apply_section_to_selected("H500x250x10x16")
        for mid in mids:
            mem = next(m for m in w._model.members if m.id == mid)
            assert mem.section_id == "H500x250x10x16"
        assert w.undo_edit()

        # Batch isolate selected members
        w.isolate_selected()
        assert set(w._scene.member_ids_rendered) == set(mids)
        w.show_all_objects()

        # Batch node selection + support restraint + point load
        nids = [n.id for n in w._model.nodes[:3]]
        w.set_selection([("node", nid) for nid in nids], append=False)
        assert w.apply_restraint_to_selected((True, True, True, True, True, True))
        assert w.apply_point_load_to_selected("LIVE", (0.0, 0.0, -25.0))

        # Clear selection
        w.clear_selection()
        assert len(w._selected_objects) == 0
        assert w.workbench_panel.selection_count_label.text() == "已选: 0"
    finally:
        w.close()


def test_modal_period_and_translation_factors_display(qapp: QApplication) -> None:
    path = SAMPLE_DOME if SAMPLE_DOME.is_file() else _sample_model_path()
    w = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        w.set_mode("modal")
        qapp.processEvents()
        txt1 = w.modal_info_label.text()
        assert "平动=" in txt1 and "扭转=" in txt1, txt1
        assert "X=" in txt1 and "Y=" in txt1 and "Z=" in txt1, txt1

        w.mode_spin.setValue(2)
        qapp.processEvents()
        txt2 = w.modal_info_label.text()
        assert "平动=" in txt2 and ("T2=" in txt2 or "Mode 2" in txt2), txt2

        w.set_mode("model")
        assert w.modal_info_label.text() == ""
    finally:
        w.close()


def test_window_and_crossing_box_selection(qapp: QApplication) -> None:
    path = _sample_model_path()
    w = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        w.plotter.render()
        sz = w.plotter.window_size
        # Full-viewport Window select (Left->Right) selects all rendered members
        selected_all = w._box_select_display_rect(0, 0, sz[0], sz[1], crossing=False, multi=False)
        member_hits = [oid for t, oid in selected_all if t == "member"]
        assert len(member_hits) == len(w._scene.member_ids_rendered)

        # Tiny rect around a single member's midpoint: Window misses (endpoints outside), Crossing hits!
        node_map = {n.id: n for n in w._model.nodes}
        mem = w._model.members[0]
        p1, p2 = node_map[mem.i_node].xyz, node_map[mem.j_node].xyz
        mid = (0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1]), 0.5 * (p1[2] + p2[2]))
        w.plotter.renderer.SetWorldPoint(mid[0], mid[1], mid[2], 1.0)
        w.plotter.renderer.WorldToDisplay()
        mx, my, _ = w.plotter.renderer.GetDisplayPoint()

        win_hits = w._box_select_display_rect(mx - 2, my - 2, mx + 2, my + 2, crossing=False, multi=False)
        cross_hits = w._box_select_display_rect(mx + 2, my + 2, mx - 2, my - 2, crossing=True, multi=False)
        assert ("member", mem.id) not in win_hits
        assert ("member", mem.id) in cross_hits
    finally:
        w.close()


def test_draggable_legend_dc_labels_and_member_force_dialog(qapp: QApplication) -> None:
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QWidget

    from structai.viewer.legend import build_continuous_spec
    from structai.viewer.legend_overlay import create_legend_overlay

    # 1. Draggable legend overlay
    host = QWidget()
    host.resize(1000, 700)
    host.show()
    overlay = create_legend_overlay(host)
    spec = build_continuous_spec(title="应力比", unit="", vmin=0.0, vmax=1.0)
    overlay.set_legend(spec, theme="light")
    qapp.processEvents()
    orig_x, orig_y = overlay.x(), overlay.y()
    assert orig_x > 500

    p_start = QPointF(20, 20)
    p_move = QPointF(-180, 120)
    QApplication.sendEvent(
        overlay,
        QMouseEvent(QEvent.Type.MouseButtonPress, p_start, p_start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier),
    )
    QApplication.sendEvent(
        overlay,
        QMouseEvent(QEvent.Type.MouseMove, p_move, p_move, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier),
    )
    QApplication.sendEvent(
        overlay,
        QMouseEvent(QEvent.Type.MouseButtonRelease, p_move, p_move, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier),
    )
    assert overlay.x() < orig_x and overlay.y() > orig_y

    # Double-click resets back to top-right
    QApplication.sendEvent(
        overlay,
        QMouseEvent(QEvent.Type.MouseButtonDblClick, p_start, p_start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier),
    )
    assert overlay.x() == orig_x and overlay.y() == orig_y
    host.close()

    # 2. 3D midpoint D/C labels + Force diagram labels + MemberForceDialog
    path = SAMPLE_DOME if SAMPLE_DOME.is_file() else _sample_model_path()
    w = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        w.set_mode("utilization")
        assert w._options.show_value_labels is True
        assert "value_labels-labels" in w.plotter.renderer.actors

        w.set_mode("force_diagram")
        assert "value_labels-labels" in w.plotter.renderer.actors

        w._on_toggle_option("show_value_labels", False)
        assert "value_labels-labels" not in w.plotter.renderer.actors

        mid = w._model.members[0].id
        dlg = w.show_member_force_dialog(mid)
        assert dlg is not None
        assert dlg.table.rowCount() > 0
        dlg.close()
    finally:
        w.close()


def test_bending_moment_tension_side_and_rc_rebar_labels() -> None:
    from structai.usm import (
        LocalAxes,
        Material,
        Member,
        MemberForceResult,
        Meta,
        Node,
        Section,
        UsmModel,
        UsmResults,
        compute_csi_axes,
    )
    from structai.viewer.diagrams import build_force_diagrams, compute_rc_member_rebar_cm2
    from structai.viewer.state import ForceComponent

    p_i = (0.0, 0.0, 3.0)
    p_j = (6.0, 0.0, 3.0)
    axes = compute_csi_axes(p_i, p_j, 0.0)
    model = UsmModel(
        meta=Meta(project="RC_Beam_Sign_Test"),
        materials=[Material(id="C30", type="concrete", grade="C30", e=3.0e7, nu=0.2, density=25.0, fc=14.3e3)],
        sections=[Section(id="B300x600", material_id="C30", shape="rect", dims={"h": 0.6, "b": 0.3})],
        nodes=[Node(id="N1", xyz=p_i), Node(id="N2", xyz=p_j)],
        members=[
            Member(
                id="B1",
                i_node="N1",
                j_node="N2",
                section_id="B300x600",
                role="beam",
                local_axes=axes if isinstance(axes, LocalAxes) else LocalAxes(**axes),
            )
        ],
        results=UsmResults(
            member_forces={
                "ULS": {
                    "B1": MemberForceResult(
                        stations=[0.0, 3.0, 6.0],
                        p=[0.0, 0.0, 0.0],
                        v2=[60.0, 0.0, -60.0],
                        v3=[0.0, 0.0, 0.0],
                        t=[0.0, 0.0, 0.0],
                        m2=[0.0, 0.0, 0.0],
                        m3=[-80.0, 40.0, -80.0],
                    )
                }
            }
        ),
    )

    diag, _outline, _rng, _scale = build_force_diagrams(
        model, model.members, {"B1": 0}, "ULS", ForceComponent.M3, scale=0.01, span=6.0
    )
    assert diag is not None
    pts = diag.points
    # Station 0 (M3 = -80, hogging support) -> tip Z > 3.0 (above beam)
    assert pts[1, 2] > 3.0
    # Station 1 (M3 = +40, sagging midspan) -> tip Z < 3.0 (below beam)
    assert pts[3, 2] < 3.0

    rc = compute_rc_member_rebar_cm2(model, model.members[0], "ULS")
    assert rc is not None and rc["kind"] == "beam"
    assert float(rc["as_top_cm2"]) > float(rc["as_bot_cm2"]) > 0.0
    assert str(rc["label"]).startswith("T:")


def test_rc_column_bh_rebar_and_pmm_curves(qapp: QApplication) -> None:
    import numpy as np
    from structai.usm import (
        LocalAxes,
        Material,
        Member,
        MemberForceResult,
        Meta,
        Node,
        Section,
        UsmModel,
        UsmResults,
        compute_csi_axes,
    )
    from structai.viewer.diagrams import compute_rc_member_rebar_cm2
    from structai.viewer.pmm import compute_column_pmm_surface

    p_i = (0.0, 0.0, 0.0)
    p_j = (0.0, 0.0, 4.0)
    axes = compute_csi_axes(p_i, p_j, 0.0)
    model = UsmModel(
        meta=Meta(project="RC_Col_PMM_Test"),
        materials=[Material(id="C30", type="concrete", grade="C30", e=3.0e7, nu=0.2, density=25.0, fc=14.3e3)],
        sections=[Section(id="C500x600", material_id="C30", shape="rect", dims={"h": 0.6, "b": 0.5})],
        nodes=[Node(id="N1", xyz=p_i), Node(id="N2", xyz=p_j)],
        members=[
            Member(
                id="C1",
                i_node="N1",
                j_node="N2",
                section_id="C500x600",
                role="column",
                local_axes=axes if isinstance(axes, LocalAxes) else LocalAxes(**axes),
            )
        ],
        results=UsmResults(
            member_forces={
                "ULS_1": {
                    "C1": MemberForceResult(
                        stations=[0.0, 2.0, 4.0],
                        p=[-1800.0, -1800.0, -1800.0],
                        v2=[45.0, 45.0, 45.0],
                        v3=[20.0, 20.0, 20.0],
                        t=[0.0, 0.0, 0.0],
                        m2=[90.0, 0.0, -90.0],
                        m3=[260.0, 0.0, -260.0],
                    )
                }
            }
        ),
    )

    rc = compute_rc_member_rebar_cm2(model, model.members[0], "ULS_1")
    assert rc is not None and rc["kind"] == "column"
    assert float(rc["as_b_cm2"]) > float(rc["as_h_cm2"]) > 0.0
    assert "B:" in str(rc["label"]) and "H:" in str(rc["label"])

    pmm1 = compute_column_pmm_surface(model, "C1", as_b_cm2=12.0, as_h_cm2=10.0)
    pmm2 = compute_column_pmm_surface(model, "C1", as_b_cm2=25.0, as_h_cm2=10.0)
    assert pmm1.p_max_comp_kn > 4000.0 and pmm1.p_max_tens_kn < -500.0
    assert float(np.max(np.abs(pmm2.pm3_m))) > float(np.max(np.abs(pmm1.pm3_m)))
    assert len(pmm1.demands) == 1 and pmm1.max_dc_ratio > 0.0

    # Also test dialog construction on real workbench window (steel column + RC column)
    w = StructAIViewerWindow(model=model, headless_test=True)
    try:
        dlg = w.show_column_pmm_dialog("C1")
        assert dlg is not None
        assert dlg.result.member_id == "C1"
        dlg.close()
    finally:
        w.close()


def test_persistent_session_save_and_restore(qapp: QApplication, tmp_path: Path) -> None:
    path = _sample_model_path()
    session_file = tmp_path / "project.session.json"

    w1 = StructAIViewerWindow(model_path=path, headless_test=True)
    try:
        w1.set_color_by("section")
        w1.set_background_color("white")
        w1._options.cmap_override = "viridis"
        w1._options.clim_locked = True
        w1._options.clim_min = 0.0
        w1._options.clim_max = 0.85
        w1._options.n_colors = 12
        w1._filter.hidden_member_ids = [w1._model.members[0].id]
        custom_cam = [(22.0, 18.0, 15.0), (5.0, 6.0, 3.0), (0.0, 0.0, 1.0)]
        w1.plotter.camera_position = custom_cam
        w1.save_session(session_file)
    finally:
        w1.close()

    assert session_file.is_file()

    # Open an empty workbench and restore everything from session_file
    w2 = StructAIViewerWindow(headless_test=True)
    try:
        restored = w2.load_session(session_file)
        assert restored.model_path == str(path.resolve())
        assert w2._model is not None
        assert w2._options.color_by == ColorBy.SECTION
        assert w2._options.background_color == "#ffffff"
        assert w2._options.cmap_override == "viridis"
        assert w2._options.clim_locked is True
        assert abs(w2._options.clim_max - 0.85) < 1e-9
        assert w2._options.n_colors == 12
        assert w2._filter.hidden_member_ids == [w2._model.members[0].id]
        cam2 = w2.plotter.camera_position
        assert abs(cam2[0][0] - 22.0) < 1e-3 and abs(cam2[1][1] - 6.0) < 1e-3
    finally:
        w2.close()
