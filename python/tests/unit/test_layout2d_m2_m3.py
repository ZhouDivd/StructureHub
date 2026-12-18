"""Unit and UI integration tests for M2 (2D Canvas & 2D/3D Split) and M3 (Semantic Draw & Topology Ops)."""

from __future__ import annotations

import math

import pytest

from structai.usm import assert_valid_usm
from structai.viewer.editor import ModelEditSession
from structai.viewer.layout2d import (
    DrawToolKind,
    DrawToolStateMachine,
    apply_ortho_constraint,
    build_working_planes,
    copy_or_array_members,
    cut_rectangular_slab_opening,
    draw_beam,
    draw_brace,
    draw_column,
    draw_shear_wall,
    draw_slab,
    extract_plane_projection,
    generate_orthogonal_frame_grid,
    make_blank_usm_model,
    match_member_properties,
    mirror_members,
    move_2d_selection,
    offset_member_2d,
    parse_cad_coordinate,
    trim_or_extend_member_2d,
)


def test_cad_coordinate_parser_ortho_and_state_machine() -> None:
    assert parse_cad_coordinate("12.5, -3.0") == pytest.approx((12.5, -3.0))
    assert parse_cad_coordinate("@6.0, 2.5", (4.0, 1.0)) == pytest.approx((10.0, 3.5))
    px, py = parse_cad_coordinate("10.0<60", (0.0, 0.0))
    assert px == pytest.approx(5.0)
    assert py == pytest.approx(5.0 * math.sqrt(3.0))

    assert apply_ortho_constraint((2.0, 3.0), (9.5, 4.1)) == pytest.approx((9.5, 3.0))
    assert apply_ortho_constraint((2.0, 3.0), (2.4, 8.9)) == pytest.approx((2.0, 8.9))

    sm = DrawToolStateMachine()
    sm.set_tool(DrawToolKind.BEAM)
    sm.points.append((0.0, 0.0))
    sm.ortho_enabled = True
    sm.cursor_uv = (6.0, 0.4)
    prev = sm.build_preview()
    assert len(prev.segments) == 1
    assert prev.segments[0][1] == pytest.approx((6.0, 0.0))
    sm.cancel()
    assert sm.tool == DrawToolKind.SELECT
    assert sm.repeat_last() == DrawToolKind.BEAM


def test_semantic_draw_autosplit_opening_and_undo_redo() -> None:
    model = make_blank_usm_model("irregular_test")
    sess = ModelEditSession(model)
    planes = build_working_planes(model)
    plan_1f = planes[0]

    # 1. Generate 2x1 bay, 2-story orthogonal frame
    stats = generate_orthogonal_frame_grid(
        sess,
        x_spans=[6.0, 6.0],
        y_spans=[5.0],
        story_heights=[3.6, 3.6],
    )
    assert stats["nodes"] == 18  # 3x2x3
    assert stats["members"] == 26  # 12 cols + 14 beams

    planes = build_working_planes(sess.model)
    plan_1f = next(p for p in planes if p.kind == "story_plan" and abs(p.z_top_m - 3.6) < 0.05)

    # 2. Place extra irregular corner column (within 2mm of exact target to test tolerance merge later)
    col_id = draw_column(sess, plan_1f, (15.0, 2.5), section_spec="COL450x450")
    assert col_id.startswith("C")
    n_members_before_sec = len(sess.model.members)

    # 3. Draw a secondary beam from (3.0, -1.0) to (3.0, 6.0) crossing Y=0 and Y=5 beams -> Auto-Split!
    sec_mids = draw_beam(
        sess,
        plan_1f,
        (3.0, -1.0),
        (3.0, 6.0),
        section_spec="H350x175x7x11",
        pin_ends=True,
        auto_split=True,
    )
    # Crossed 2 existing main beams => new secondary beam split into 3 segments; each crossed beam +1 segment
    assert len(sec_mids) == 3
    assert len(sess.model.members) == n_members_before_sec + 3 + 2
    assert_valid_usm(sess.model)

    # 4. Draw shear wall, slab, and cut rectangular opening
    wall_id = draw_shear_wall(sess, plan_1f, (6.0, 0.0), (6.0, 5.0), thickness_m=0.25)
    slab_id = draw_slab(
        sess,
        plan_1f,
        [(0.0, 0.0), (6.0, 0.0), (6.0, 5.0), (0.0, 5.0)],
        thickness_m=0.14,
    )
    assert any(a.id == wall_id and a.type == "wall" for a in sess.model.areas)
    assert any(a.id == slab_id and a.type == "slab" for a in sess.model.areas)

    panels = cut_rectangular_slab_opening(sess, plan_1f, (2.0, 1.5), (4.0, 3.5))
    assert len(panels) == 4
    assert not any(a.id == slab_id for a in sess.model.areas)
    assert_valid_usm(sess.model)

    # 5. Draw elevation brace on Y=0 plane
    elev_y0 = next(
        p for p in build_working_planes(sess.model) if p.kind == "elevation_y" and abs(p.origin_m[1]) < 0.05
    )
    brace_ids = draw_brace(sess, elev_y0, (6.0, 0.0), (12.0, 3.6))
    assert len(brace_ids) == 1
    assert_valid_usm(sess.model)

    # 6. Full Undo/Redo rollback back to 0 members
    while sess.can_undo:
        assert sess.undo()
    assert len(sess.model.nodes) == 0
    assert len(sess.model.members) == 0
    assert len(sess.model.areas) == 0
    while sess.can_redo:
        assert sess.redo()
    assert len(sess.model.areas) == 5  # 1 wall + 4 post-opening slab panels
    assert_valid_usm(sess.model)


def test_cad_modify_commands_and_vertical_column_sync() -> None:
    model = make_blank_usm_model("modify_test")
    sess = ModelEditSession(model)
    generate_orthogonal_frame_grid(
        sess,
        x_spans=[6.0],
        y_spans=[6.0],
        story_heights=[3.6, 3.6],
    )
    planes = build_working_planes(sess.model)
    plan_1f = next(p for p in planes if p.kind == "story_plan" and abs(p.z_top_m - 3.6) < 0.05)

    # Find top node of column at (6, 6, 3.6) and move by (+1.0, 0.0) with vertical column sync
    node_at_6_6 = next(
        n
        for n in sess.model.nodes
        if abs(n.xyz[0] - 6.0) < 1e-4 and abs(n.xyz[1] - 6.0) < 1e-4 and abs(n.xyz[2] - 3.6) < 1e-4
    )
    moved_cnt = move_2d_selection(sess, plan_1f, [node_at_6_6.id], [], 1.0, 0.0, sync_vertical_columns=True)
    assert moved_cnt == 3  # 0.0, 3.6, 7.2 nodes all stay plumb at X=7.0!
    xs_at_y6 = [n.xyz[0] for n in sess.model.nodes if abs(n.xyz[1] - 6.0) < 1e-4 and n.xyz[0] > 6.5]
    assert len(xs_at_y6) == 3 and all(abs(x - 7.0) < 1e-6 for x in xs_at_y6)

    # Copy, mirror, offset, trim/extend, and format-painter
    y0_beam = next(
        m
        for m in sess.model.members
        if m.role == "beam"
        and abs(next(n.xyz[1] for n in sess.model.nodes if n.id == m.i_node) - 0.0) < 1e-4
        and abs(next(n.xyz[1] for n in sess.model.nodes if n.id == m.j_node) - 0.0) < 1e-4
        and abs(next(n.xyz[2] for n in sess.model.nodes if n.id == m.i_node) - 3.6) < 1e-4
    )
    copied = copy_or_array_members(sess, plan_1f, [y0_beam.id], 0.0, 2.0, repeat=2)
    assert len(copied) == 2

    offset_ids = offset_member_2d(sess, plan_1f, y0_beam.id, 1.5, (3.0, 1.0))
    assert len(offset_ids) == 1

    mirrored = mirror_members(sess, plan_1f, [y0_beam.id], (0.0, -2.0), (6.0, -2.0))
    assert len(mirrored) == 1

    # Extend the i-end of stub beam (2, 1.0)->(4, 1.0) leftward to X=0 boundary beam
    stub = draw_beam(sess, plan_1f, (2.0, 1.0), (4.0, 1.0), section_spec="H300x150x6x9", auto_split=False)[0]
    boundary = next(
        m
        for m in sess.model.members
        if m.role == "beam"
        and abs(next(n.xyz[0] for n in sess.model.nodes if n.id == m.i_node) - 0.0) < 1e-4
        and abs(next(n.xyz[0] for n in sess.model.nodes if n.id == m.j_node) - 0.0) < 1e-4
        and abs(next(n.xyz[2] for n in sess.model.nodes if n.id == m.i_node) - 3.6) < 1e-4
    )
    assert trim_or_extend_member_2d(sess, plan_1f, stub, boundary.id, (2.0, 1.0), mode="extend")
    ext_mem = next(m for m in sess.model.members if m.id == stub)
    i_xyz = next(n.xyz for n in sess.model.nodes if n.id == ext_mem.i_node)
    assert i_xyz[0] == pytest.approx(0.0, abs=1e-4)

    # Match properties (format painter)
    changed = match_member_properties(sess, stub, [copied[0]])
    assert changed == 1
    assert next(m for m in sess.model.members if m.id == copied[0]).section_id == "H300x150x6x9"
    assert_valid_usm(sess.model)


def test_viewer_2d_tab_split_and_blank_model_drawing() -> None:
    from PySide6.QtWidgets import QApplication

    from structai.viewer.app import StructAIViewerWindow

    app = QApplication.instance() or QApplication([])
    assert app is not None

    viewer = StructAIViewerWindow(headless_test=True)
    try:
        viewer.resize(1600, 900)
        viewer.show()
        l2d_idx = viewer.doc_tabs._layout2d_tab_index
        assert viewer.doc_tabs.tab_widget.tabText(l2d_idx) == "2D 布置"
        viewer.doc_tabs.show_layout2d_tab()
        assert viewer.doc_tabs.is_layout2d_tab_active() is True

        # Draw directly on a blank model from Layout2DPanel
        lp = viewer.layout2d_panel
        assert lp.minimumSizeHint().width() < 400

        lp.set_tool(DrawToolKind.COLUMN)
        lp._on_canvas_point_committed(0.0, 0.0)
        lp._on_canvas_point_committed(6.0, 0.0)
        assert viewer.edit_session is not None
        assert len(viewer._model.members) == 2

        lp.set_tool(DrawToolKind.BEAM)
        lp._on_canvas_point_committed(0.0, 0.0)
        lp._on_canvas_point_committed(6.0, 0.0)
        assert len(viewer._model.members) == 3

        # Toggle 2D-3D side-by-side split view and verify smooth bi-directional splitter resizing
        lp.split_2d3d_btn.setChecked(True)
        app.processEvents()
        assert viewer.doc_tabs.is_layout2d_split_active() is True
        assert viewer.doc_tabs.current_index() == 0
        assert viewer.doc_tabs.global_splitter.indexOf(lp) == 0

        total_w = sum(viewer.doc_tabs.global_splitter.sizes())
        target_narrow = max(320, int(total_w * 0.30))
        viewer.doc_tabs.global_splitter.setSizes([target_narrow, total_w - target_narrow])
        app.processEvents()
        left_w, right_w = viewer.doc_tabs.global_splitter.sizes()
        assert left_w <= total_w * 0.42 and right_w >= total_w * 0.55

        target_wide = min(total_w - 270, int(total_w * 0.72))
        viewer.doc_tabs.global_splitter.setSizes([target_wide, total_w - target_wide])
        app.processEvents()
        left_w2, right_w2 = viewer.doc_tabs.global_splitter.sizes()
        assert left_w2 >= total_w * 0.65 and right_w2 >= 250

        # Bidirectional selection sync from 2D -> Viewer
        beam_id = viewer._model.members[-1].id
        lp.canvas.selectionChanged.emit([("member", beam_id)])
        assert ("member", beam_id) in viewer._selected_objects

        # Projection snapshot check
        proj = extract_plane_projection(viewer._model, lp._active_plane)
        assert len(proj.members) >= 3

        # Turn split off cleanly back to 2D tab, then back on and verify remembered sizes
        lp.split_2d3d_btn.setChecked(False)
        app.processEvents()
        assert viewer.doc_tabs.is_layout2d_split_active() is False
        assert viewer.doc_tabs.is_layout2d_tab_active() is True

        lp.split_2d3d_btn.setChecked(True)
        app.processEvents()
        assert abs(viewer.doc_tabs.global_splitter.sizes()[0] - left_w2) <= 20
        lp.split_2d3d_btn.setChecked(False)
    finally:
        viewer.close()


def test_layout2d_large_span_fit_zoom_and_grid_off_by_default() -> None:
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    from structai.usm import (
        Material,
        Member,
        Meta,
        Node,
        Section,
        UsmModel,
        compute_csi_axes,
    )
    from structai.viewer.app import _load_app_icon
    from structai.viewer.layout2d import Layout2DPanel
    from structai.viewer.svg_icons import brand_logo_pixmap

    app = QApplication.instance() or QApplication([])
    assert app is not None

    lp = Layout2DPanel()
    lp.resize(1000, 680)
    lp.show()
    try:
        assert lp.canvas.show_grid is False

        # Large 260 m x 120 m plan spanning far beyond old 3.0 px/m limit
        n1 = Node(id="N1", xyz=(0.0, 0.0, 4.0))
        n2 = Node(id="N2", xyz=(260.0, 0.0, 4.0))
        n3 = Node(id="N3", xyz=(260.0, 120.0, 4.0))
        n4 = Node(id="N4", xyz=(0.0, 120.0, 4.0))
        model = UsmModel(
            meta=Meta(project="LargeSpan2D"),
            materials=[
                Material(
                    id="M1", type="steel", grade="Q355", e=2.06e8, nu=0.3, density=78.5
                )
            ],
            sections=[Section(id="S1", shape="rect", dims={"b": 0.3, "h": 0.6}, material_id="M1")],
            nodes=[n1, n2, n3, n4],
            members=[
                Member(
                    id="B1",
                    i_node="N1",
                    j_node="N2",
                    section_id="S1",
                    role="beam",
                    local_axes=compute_csi_axes(n1.xyz, n2.xyz),
                ),
                Member(
                    id="B2",
                    i_node="N2",
                    j_node="N3",
                    section_id="S1",
                    role="beam",
                    local_axes=compute_csi_axes(n2.xyz, n3.xyz),
                ),
            ],
        )
        lp.sync_from_model(model, None, fit_view=True)
        app.processEvents()

        # Fit leaves breathing margin around all four sides for box-selection
        assert lp.canvas._px_per_m < 3.0
        for u, v in ((0.0, 0.0), (260.0, 120.0)):
            sp = lp.canvas.world_to_screen(u, v)
            assert 20.0 <= sp.x() <= lp.canvas.width() - 20.0
            assert 20.0 <= sp.y() <= lp.canvas.height() - 20.0

        # Mouse wheel can zoom out further down below 0.5 px/m
        center = QPointF(lp.canvas.width() * 0.5, lp.canvas.height() * 0.5)
        global_pos = QPointF(lp.canvas.mapToGlobal(center.toPoint()))
        for _ in range(15):
            wheel = QWheelEvent(
                center,
                global_pos,
                QPoint(0, 0),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            lp.canvas.wheelEvent(wheel)
        assert lp.canvas._px_per_m <= 0.5

        app_icon = _load_app_icon()
        assert app_icon is not None and not app_icon.isNull()
        assert not brand_logo_pixmap(24).isNull()
    finally:
        lp.close()
