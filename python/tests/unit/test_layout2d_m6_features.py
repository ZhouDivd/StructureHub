"""Unit and Qt integration tests for the 5 new Layout2D capabilities."""

from __future__ import annotations

import math
from pathlib import Path

import ezdxf
import pytest

from structai.usm import assert_valid_usm
from structai.viewer.copilot.tools import build_default_registry
from structai.viewer.editor import ModelEditSession
from structai.viewer.layout2d import (
    AddSectionDialog,
    CustomGridStore,
    DrawToolKind,
    SnapMode,
    SpatialSnapIndex,
    WorkingPlane,
    add_custom_section,
    align_beams_cardinal_point,
    auto_generate_slabs_on_plane,
    auto_infill_secondary_beams_in_bay,
    batch_infill_secondary_beams,
    build_working_planes,
    circumcircle_3pt,
    draw_arc_beam,
    draw_arc_beam_by_center,
    draw_arc_shear_wall,
    draw_beam,
    export_layout_dxf,
    extract_plane_projection,
    generate_orthogonal_frame_grid,
    infill_secondary_beams_between_members,
    make_blank_usm_model,
    parse_span_expression,
)
from structai.viewer.layout2d.panel import (
    Layout2DPanel,
    _BatchSecondaryBeamDialog,
    _QuickGridDialog,
)


def test_1_manual_add_custom_section_core_and_dialog() -> None:
    model = make_blank_usm_model("custom_sec_test")
    sess = ModelEditSession(model)

    sec_rect = add_custom_section(
        sess,
        section_id="BEAM450x800",
        shape="rect",
        dims_m={"b": 0.45, "h": 0.80},
        material_id="C40",
    )
    assert sec_rect.id == "BEAM450x800"
    assert sec_rect.shape == "rect"
    assert any(m.id == "C40" for m in sess.model.materials)

    sec_box = add_custom_section(
        sess,
        section_id="BOX500x500x16x16",
        shape="box",
        dims_m={"b": 0.50, "h": 0.50, "tw": 0.016, "tf": 0.016},
        material_id="Q355",
    )
    assert sec_box.id == "BOX500x500x16x16"
    assert_valid_usm(sess.model)

    assert sess.undo()
    assert all(s.id != "BOX500x500x16x16" for s in sess.model.sections)
    assert sess.redo()
    assert any(s.id == "BOX500x500x16x16" for s in sess.model.sections)

    # Verify Qt AddSectionDialog mm -> m conversion
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    dlg = AddSectionDialog(existing_materials=["C30", "Q355"])
    idx_i = dlg.shape_combo.findData("i_section")
    assert idx_i >= 0
    dlg.shape_combo.setCurrentIndex(idx_i)
    dlg._dim_spins["h"].setValue(600.0)
    dlg._dim_spins["bf"].setValue(300.0)
    dlg._dim_spins["tw"].setValue(12.0)
    dlg._dim_spins["tf"].setValue(20.0)
    sec_id_auto, shape, dims_m, mat_id = dlg.values()
    assert sec_id_auto == "H600x300x12x20"
    assert shape == "i_section"
    assert dims_m["h"] == pytest.approx(0.60)
    assert dims_m["bf"] == pytest.approx(0.30)
    assert dims_m["tw"] == pytest.approx(0.012)
    assert dims_m["tf"] == pytest.approx(0.020)
    assert mat_id == "Q355"
    dlg.auto_name_check.setChecked(False)
    dlg.section_id_edit.setText("MY_H_COL")
    assert dlg.values()[0] == "MY_H_COL"


def test_2_secondary_beam_infill_3_and_4_divisions_and_copilot() -> None:
    model = make_blank_usm_model("div_infill_test")
    sess = ModelEditSession(model)
    plane = WorkingPlane(
        kind="story_plan",
        name="1F (Z=3.60m)",
        origin_m=(0.0, 0.0, 3.60),
        z_bot_m=0.0,
        z_top_m=3.60,
    )
    draw_beam(sess, plane, (0.0, 0.0), (9.0, 0.0), section_spec="BEAM300x600")
    draw_beam(sess, plane, (9.0, 0.0), (9.0, 6.0), section_spec="BEAM300x600")
    draw_beam(sess, plane, (9.0, 6.0), (0.0, 6.0), section_spec="BEAM300x600")
    draw_beam(sess, plane, (0.0, 6.0), (0.0, 0.0), section_spec="BEAM300x600")

    # 3 equal divisions -> 2 interior beams at u=3.0 and u=6.0
    sec3 = auto_infill_secondary_beams_in_bay(
        sess,
        plane,
        [(0.0, 0.0), (9.0, 0.0), (9.0, 6.0), (0.0, 6.0)],
        n_divisions=3,
        section_spec="H350x175x7x11",
    )
    assert len(sec3) == 2
    node_map = {n.id: n for n in sess.model.nodes}
    xs3 = sorted({round(node_map[m.i_node].xyz[0], 3) for m in sess.model.members if m.id in sec3})
    assert xs3 == pytest.approx([3.0, 6.0], abs=1e-3)
    assert_valid_usm(sess.model)

    # 4 equal divisions between two explicit girders on an adjacent bay
    b_top = draw_beam(sess, plane, (12.0, 6.0), (20.0, 6.0), section_spec="BEAM300x600")[0]
    b_bot = draw_beam(sess, plane, (12.0, 0.0), (20.0, 0.0), section_spec="BEAM300x600")[0]
    sec4 = infill_secondary_beams_between_members(
        sess,
        plane,
        b_bot,
        b_top,
        n_divisions=4,
        section_spec="H350x175x7x11",
    )
    assert len(sec4) == 3  # 4 equal spaces -> 3 interior secondary beams
    node_map = {n.id: n for n in sess.model.nodes}
    xs4 = sorted({round(node_map[m.i_node].xyz[0], 3) for m in sess.model.members if m.id in sec4})
    assert xs4 == pytest.approx([14.0, 16.0, 18.0], abs=1e-3)
    assert_valid_usm(sess.model)

    # Also verify BAY_INFILL tool & infill_div_combo defaults on Layout2DPanel
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    lp = Layout2DPanel()
    lp.sync_from_model(sess.model, sess, fit_view=True)
    assert lp.infill_div_combo.currentData() == 3
    idx4 = lp.infill_div_combo.findData(4)
    assert idx4 >= 0
    lp.infill_div_combo.setCurrentIndex(idx4)
    lp.set_tool(DrawToolKind.BAY_INFILL)
    before_members = len(sess.model.members)
    lp._on_canvas_point_committed(22.0, 0.0)
    lp._on_canvas_point_committed(30.0, 5.0)
    assert len(sess.model.members) == before_members + 3  # 4 equal spaces -> 3 interior beams
    assert_valid_usm(sess.model)

    # Copilot schema supports n_divisions
    reg = build_default_registry()
    spec = next(s for s in reg.list_specs() if s.name == "layout2d_infill_secondary_beams")
    assert "n_divisions" in spec.parameters["properties"]


def test_3_and_4_manual_straight_and_arc_grids_plus_arc_members_and_dxf(tmp_path: Path) -> None:
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])

    # Verify 3-point arc math helper
    arc_parsed = circumcircle_3pt((10.0, 0.0), (0.0, 10.0), (-10.0, 0.0))
    assert arc_parsed is not None
    center, radius, start_deg, sweep_deg = arc_parsed
    assert center == pytest.approx((0.0, 0.0), abs=1e-4)
    assert radius == pytest.approx(10.0, abs=1e-4)
    assert start_deg == pytest.approx(0.0, abs=1e-3)
    assert sweep_deg == pytest.approx(180.0, abs=1e-3)

    # Panel interactive drawing: straight grid, 3pt arc grid, arc beam, arc shear wall
    model = make_blank_usm_model("arc_test")
    sess = ModelEditSession(model)
    lp = Layout2DPanel()
    lp.sync_from_model(model, sess, fit_view=True)

    # Draw straight grid line y=0 from (-2,0) to (12,0) and vertical grid line x=0 from (0,-2) to (0,12)
    lp.set_tool(DrawToolKind.GRID_LINE)
    lp._on_canvas_point_committed(-2.0, 0.0)
    lp._on_canvas_point_committed(12.0, 0.0)
    lp._on_canvas_point_committed(0.0, -2.0)
    lp._on_canvas_point_committed(0.0, 12.0)
    assert len(lp.custom_grids.lines) == 2

    # Draw 3-point arc grid centered at (0,0) with R=8m from 0 -> 90 deg
    lp.set_tool(DrawToolKind.GRID_ARC)
    mid_pt = (8.0 * math.cos(math.radians(45.0)), 8.0 * math.sin(math.radians(45.0)))
    lp._on_canvas_point_committed(8.0, 0.0)
    # After 2 points, preview must include arc & radius
    lp.canvas.state_machine.points = [(8.0, 0.0), mid_pt]
    lp.canvas.state_machine.cursor_uv = (0.0, 8.0)
    prev = lp.canvas.state_machine.build_preview()
    assert len(prev.arcs) == 1
    assert prev.arcs[0][1] == pytest.approx(8.0, abs=1e-3)
    lp.canvas.state_machine.points = [(8.0, 0.0), mid_pt]
    lp._on_canvas_point_committed(0.0, 8.0)
    assert len(lp.custom_grids.arcs) == 1
    assert lp.custom_grids.arcs[0].radius_m == pytest.approx(8.0, abs=1e-3)

    # Snap index must detect both line-line (0,0) and line-arc (8,0)/(0,8) grid intersections!
    proj = extract_plane_projection(sess.model, lp._active_plane, custom_grids=lp.custom_grids)
    idx = SpatialSnapIndex()
    idx.rebuild(projection=proj)
    snap_arc_x = idx.query((7.95, 0.04), radius_m=0.25, modes=SnapMode.GRID_INTERSECTION)
    assert snap_arc_x is not None
    assert snap_arc_x.point == pytest.approx((8.0, 0.0), abs=1e-3)

    # Save & reload custom grid sidecar
    usm_file = tmp_path / "arc_model.usm"
    lp.save_custom_grids_for_usm(usm_file)
    reloaded = CustomGridStore.load_sidecar(usm_file)
    assert reloaded is not None
    assert len(reloaded.lines) == 2 and len(reloaded.arcs) == 1

    # Draw 3-point arc beam and verify nodes lie strictly on R=8m circle & atomic undo
    lp.set_tool(DrawToolKind.ARC_BEAM)
    lp._on_canvas_point_committed(8.0, 0.0)
    lp._on_canvas_point_committed(mid_pt[0], mid_pt[1])
    lp._on_canvas_point_committed(0.0, 8.0)
    arc_beams = [m for m in sess.model.members if (m.group or "").startswith("ARC_BEAM_")]
    assert len(arc_beams) >= 4
    node_map = {n.id: n for n in sess.model.nodes}
    for m in arc_beams:
        pi = node_map[m.i_node].xyz
        pj = node_map[m.j_node].xyz
        assert math.hypot(pi[0], pi[1]) == pytest.approx(8.0, abs=1e-3)
        assert math.hypot(pj[0], pj[1]) == pytest.approx(8.0, abs=1e-3)
    assert_valid_usm(sess.model)

    # Draw 3-point arc shear wall on inner R=4m arc
    lp.set_tool(DrawToolKind.ARC_WALL)
    r4_mid = (4.0 * math.cos(math.radians(45.0)), 4.0 * math.sin(math.radians(45.0)))
    lp._on_canvas_point_committed(4.0, 0.0)
    lp._on_canvas_point_committed(r4_mid[0], r4_mid[1])
    lp._on_canvas_point_committed(0.0, 4.0)
    walls = [a for a in sess.model.areas if a.type == "wall"]
    assert len(walls) >= 4
    assert_valid_usm(sess.model)

    # Export DXF with custom line + arc grids
    out_dxf = tmp_path / "with_arc_grids.dxf"
    export_layout_dxf(sess.model, out_dxf, plane=lp._active_plane, custom_grids=lp.custom_grids)
    doc = ezdxf.readfile(out_dxf)
    msp = doc.modelspace()
    assert any(e.dxf.layer == "AXIS" for e in msp.query("ARC"))


def test_5_auto_generate_slabs_orthogonal_and_curved_arc_bays() -> None:
    # 1. Orthogonal 2x2 bays -> 4 slabs automatically, idempotent on re-run
    model = make_blank_usm_model("auto_slab_test")
    sess = ModelEditSession(model)
    generate_orthogonal_frame_grid(
        sess,
        x_spans=[6.0, 6.0],
        y_spans=[5.0, 5.0],
        story_heights=[3.6],
    )
    plane_1f = build_working_planes(sess.model)[0]
    slabs = auto_generate_slabs_on_plane(sess, plane_1f, thickness_m=0.12)
    assert len(slabs) == 4
    assert len([a for a in sess.model.areas if a.type == "slab"]) == 4
    assert_valid_usm(sess.model)

    # Re-running adds 0 duplicate slabs
    slabs_again = auto_generate_slabs_on_plane(sess, plane_1f, thickness_m=0.12)
    assert slabs_again == []

    # 2. Sector bay bounded by curved arc beam + two radial beams -> 1 curved slab
    arc_model = make_blank_usm_model("arc_slab_test")
    arc_sess = ModelEditSession(arc_model)
    arc_plane = WorkingPlane(
        kind="story_plan",
        name="1F (Z=3.60m)",
        origin_m=(0.0, 0.0, 3.60),
        z_bot_m=0.0,
        z_top_m=3.60,
    )
    draw_beam(arc_sess, arc_plane, (0.0, 0.0), (8.0, 0.0))
    draw_beam(arc_sess, arc_plane, (0.0, 0.0), (0.0, 8.0))
    draw_arc_beam_by_center(arc_sess, arc_plane, (0.0, 0.0), 8.0, 0.0, 90.0, segments=8)
    arc_slabs = auto_generate_slabs_on_plane(arc_sess, arc_plane, thickness_m=0.15)
    assert len(arc_slabs) == 1
    slab_area = next(a for a in arc_sess.model.areas if a.id == arc_slabs[0])
    assert len(slab_area.node_ids) == 10  # center + 9 arc boundary nodes
    assert_valid_usm(arc_sess.model)

    # Also test draw_arc_beam + draw_arc_shear_wall atomic undo directly
    assert draw_arc_beam(arc_sess, arc_plane, (10.0, 0.0), (14.0, 3.0), (18.0, 0.0))
    assert arc_sess.undo()
    assert draw_arc_shear_wall(arc_sess, arc_plane, (10.0, 5.0), (14.0, 8.0), (18.0, 5.0))
    assert_valid_usm(arc_sess.model)


def test_6_span_shorthand_and_quick_grid_dialog_presets() -> None:
    # Repeat expressions: PKPM/YJK "10.5*20", "20@10.5", "20*10.5", and mixed lists
    assert parse_span_expression("10.5*20") == [10.5] * 20
    assert parse_span_expression("10.5×20") == [10.5] * 20
    assert parse_span_expression("20@10.5") == [10.5] * 20
    assert parse_span_expression("20*10.5") == [10.5] * 20
    assert parse_span_expression("6.0*3, 8.4, 2*6.0") == [6.0, 6.0, 6.0, 8.4, 6.0, 6.0]
    assert parse_span_expression("4.5, 3.6*4") == [4.5, 3.6, 3.6, 3.6, 3.6]

    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    dlg = _QuickGridDialog()
    dlg.x_span_spin.setValue(10.5)
    dlg.x_count_spin.setValue(20)
    assert dlg.x_spans_edit.text() == "10.5*20"
    dlg.y_spans_edit.setText("20")
    dlg.stories_edit.setText("8.0")
    xs, ys, zs, _, _ = dlg.values()
    assert len(xs) == 20 and all(v == pytest.approx(10.5) for v in xs)
    assert ys == pytest.approx([20.0])
    assert zs == pytest.approx([8.0])
    assert "X = 20 跨 (总长 210.0 m)" in dlg.preview_label.text()

    # Auxiliary grid-only orthogonal generation (10.5*20 -> 21 X lines)
    store = CustomGridStore()
    gx, gy = store.generate_orthogonal_grids(xs, ys)
    assert len(gx) == 21
    assert len(gy) == 2

    # Full 10.5*20 frame generation builds cleanly
    model = make_blank_usm_model("hall_10_5_x_20")
    sess = ModelEditSession(model)
    stats = generate_orthogonal_frame_grid(sess, x_spans=xs, y_spans=ys, story_heights=zs)
    assert stats["nodes"] == 21 * 2 * 2
    assert_valid_usm(sess.model)


def test_7_batch_infill_xy_selected_and_all_bays() -> None:
    model = make_blank_usm_model("batch_infill_test")
    sess = ModelEditSession(model)
    generate_orthogonal_frame_grid(
        sess,
        x_spans=[9.0, 9.0],
        y_spans=[9.0, 9.0],
        story_heights=[3.6],
    )
    plane = build_working_planes(sess.model)[0]
    slabs = auto_generate_slabs_on_plane(sess, plane, thickness_m=0.12)
    assert len(slabs) == 4

    # 1. Apply X=2, Y=2 ONLY to selected first slab bay -> 2*3 + 2*3 = 12 segments
    res_sel = batch_infill_secondary_beams(
        sess,
        plane,
        area_ids=[slabs[0]],
        x_beam_count=2,
        y_beam_count=2,
        section_spec="H350x175x7x11",
        pin_ends=True,
    )
    assert res_sel["bay_count"] == 1
    assert len(res_sel["created_members"]) == 12
    assert_valid_usm(sess.model)

    # Atomic 1-step Undo rolls back entire batch cleanly
    assert sess.undo()

    # 2. With nothing selected, defaults to ALL 4 closed bays -> 4 * 12 = 48 segments
    res_all = batch_infill_secondary_beams(
        sess,
        plane,
        x_beam_count=2,
        y_beam_count=2,
        section_spec="H350x175x7x11",
        pin_ends=True,
    )
    assert res_all["bay_count"] == 4
    assert len(res_all["created_members"]) == 48
    assert_valid_usm(sess.model)

    # 3. Verify Batch Dialog defaults & hint text
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    dlg = _BatchSecondaryBeamDialog(
        selected_bay_count=0,
        total_bay_count=4,
        section_items=["BEAM300x600"],
    )
    nx, ny, sec, pin, all_bays = dlg.values()
    assert (nx, ny, sec, pin, all_bays) == (2, 2, "H350x175x7x11", True, True)
    assert "4 个柱跨" in dlg.hint_label.text()


def test_8_main_and_secondary_beams_flush_top_elevation() -> None:
    import numpy as np

    from structai.viewer.mesh_builders import build_extruded_members_mesh

    model = make_blank_usm_model("flush_top_test")
    sess = ModelEditSession(model)
    generate_orthogonal_frame_grid(
        sess,
        x_spans=[8.0, 8.0],
        y_spans=[6.0],
        story_heights=[3.6],
        col_section="COL500x500",
        beam_section="BEAM300x600",
    )

    cols = [m for m in sess.model.members if m.role == "column"]
    main_beams = [m for m in sess.model.members if m.role == "beam"]
    assert cols and all(m.cardinal_point == 10 for m in cols)
    assert main_beams and all(m.cardinal_point == 8 for m in main_beams)

    plane = build_working_planes(sess.model)[0]
    batch_infill_secondary_beams(
        sess,
        plane,
        x_beam_count=1,
        y_beam_count=2,
        section_spec="BEAM200x400",
        pin_ends=True,
    )

    # All main (300x600) and secondary (200x400) beams must have top surface at Z = 3.60 m,
    # and secondary beam bottoms (3.20 m) must NOT hang below main beam bottoms (3.00 m).
    n_map = {n.id: n for n in sess.model.nodes}
    s_map = {s.id: s for s in sess.model.sections}
    all_beams = [m for m in sess.model.members if m.role == "beam"]
    mesh = build_extruded_members_mesh(all_beams, n_map, s_map)
    assert mesh is not None
    pts = np.asarray(mesh.points, dtype=np.float64)
    for k, mem in enumerate(all_beams):
        z_vals = pts[k * 8 : (k + 1) * 8, 2]
        assert float(z_vals.max()) == pytest.approx(3.60, abs=1e-4)
        expected_bot = 3.00 if "300x600" in mem.section_id else 3.20
        assert float(z_vals.min()) == pytest.approx(expected_bot, abs=1e-4)

    # Verify retroactive alignment tool fixes legacy beams created with cp=10
    n0 = sess.add_node((0.0, -4.0, 3.6))
    n1 = sess.add_node((8.0, -4.0, 3.6))
    m_legacy = sess.add_member(n0, n1, section_spec="BEAM300x600", role="beam", cardinal_point=10)
    assert next(m for m in sess.model.members if m.id == m_legacy).cardinal_point == 10
    changed = align_beams_cardinal_point(sess, cardinal_point=8)
    assert changed == 1
    assert next(m for m in sess.model.members if m.id == m_legacy).cardinal_point == 8
    assert sess.undo()
    assert next(m for m in sess.model.members if m.id == m_legacy).cardinal_point == 10
    assert sess.redo()
    assert next(m for m in sess.model.members if m.id == m_legacy).cardinal_point == 8

    # Verify default editor.add_member sets cp=8 for beam and cp=10 for column
    n_bot = sess.add_node((0.0, -4.0, 0.0))
    n2 = sess.add_node((8.0, 2.0, 3.6))
    m_beam_default = sess.add_member(n1, n2, section_spec="BEAM250x500", role="beam")
    m_col_default = sess.add_member(n_bot, n0, section_spec="COL500x500", role="column")
    assert next(m for m in sess.model.members if m.id == m_beam_default).cardinal_point == 8
    assert next(m for m in sess.model.members if m.id == m_col_default).cardinal_point == 10

    # Verify Layout2DPanel button aligns legacy beam cleanly
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    m_legacy2 = sess.add_member(n0, n1, section_spec="BEAM300x600", role="beam", cardinal_point=10)
    panel = Layout2DPanel(ensure_session=lambda: sess)
    panel.sync_from_model(sess.model, sess)
    panel.align_beam_top_btn.click()
    assert next(m for m in sess.model.members if m.id == m_legacy2).cardinal_point == 8
    panel.close()


def test_9_wall_delete_no_inferred_grids_and_modify_tools() -> None:
    from PySide6.QtWidgets import QApplication

    from structai.viewer.app import StructAIViewerWindow
    from structai.viewer.layout2d import draw_column, draw_shear_wall

    _app = QApplication.instance() or QApplication([])

    model = make_blank_usm_model("layout2d_bugs_test")
    sess = ModelEditSession(model)
    panel = Layout2DPanel(ensure_session=lambda: sess)
    panel.sync_from_model(sess.model, sess)
    plane = panel._active_plane

    # 1. Drawing beam/column/wall must NOT enable inferred grid lines on canvas or snap index
    c1 = draw_column(sess, plane, (0.0, 0.0), section_spec="COL400x400")
    b1 = draw_beam(sess, plane, (0.0, 0.0), (6.0, 0.0), section_spec="BEAM300x600")[0]
    w1 = draw_shear_wall(sess, plane, (0.0, 4.0), (6.0, 4.0), thickness_m=0.25)
    panel.sync_from_model(sess.model, sess, fit_view=True)

    assert panel.canvas.show_inferred_grids is False
    assert panel.canvas._snap_index._grid_xs == []
    assert panel.canvas._snap_index._grid_ys == []

    # 2. _pick_at_world prioritizes member over endpoint node & supports wall picking
    assert panel.canvas._pick_at_world(0.0, 0.0) == ("member", c1)
    assert panel.canvas._pick_at_world(0.0, 0.0, allowed_types={"member"}) == ("member", c1)
    assert panel.canvas._pick_at_world(3.0, 4.0) == ("area", w1)

    # Box select also selects shear walls
    p_a = panel.canvas.world_to_screen(-1.0, 3.0)
    p_b = panel.canvas.world_to_screen(7.0, 5.0)
    hits = panel.canvas._box_select(p_a, p_b)
    assert ("area", w1) in hits

    # 3. Verb-first MOVE, COPY, MIRROR work on beams AND shear walls
    panel.set_tool(DrawToolKind.MOVE)
    panel._on_canvas_point_committed(3.0, 4.0)  # Pick wall w1 automatically
    assert panel._selected_items == [("area", w1)]
    panel._on_canvas_point_committed(0.0, 4.0)  # Base point
    panel._on_canvas_point_committed(0.0, 5.0)  # Move +1m in Y
    w1_obj = next(a for a in sess.model.areas if a.id == w1)
    n_map = {n.id: n for n in sess.model.nodes}
    assert {round(n_map[nid].xyz[1], 3) for nid in w1_obj.node_ids} == {5.0}

    panel.set_tool(DrawToolKind.COPY)
    panel.set_selected_items([("area", w1)])
    panel._on_canvas_point_committed(0.0, 5.0)
    panel._on_canvas_point_committed(0.0, 7.0)
    assert len(sess.model.areas) == 2

    panel.set_tool(DrawToolKind.MIRROR)
    panel.set_selected_items([("area", w1)])
    panel._on_canvas_point_committed(0.0, 0.0)
    panel._on_canvas_point_committed(6.0, 0.0)
    assert len(sess.model.areas) == 3

    # 4. 2-click OFFSET offsets beam AND shear wall cleanly toward clicked side
    panel.offset_spin.setValue(2.0)
    panel.set_tool(DrawToolKind.OFFSET)
    panel._on_canvas_member_action("offset", f"member:{b1}", 3.0, 0.0)  # Click 1: select beam
    assert panel._pending_offset_target == ("member", b1)
    panel._on_canvas_member_action("offset", "", 3.0, -2.0)  # Click 2: choose -Y side
    assert panel._pending_offset_target is None
    assert any(
        m.id != b1 and abs(n_map_xy(sess, m)[0][1] - (-2.0)) < 0.05
        for m in sess.model.members
        if m.role == "beam"
    )

    panel.set_tool(DrawToolKind.OFFSET)
    panel._on_canvas_member_action("offset", f"area:{w1}", 3.0, 5.0)  # Click 1: select wall
    assert panel._pending_offset_target == ("area", w1)
    panel._on_canvas_member_action("offset", "", 3.0, 9.0)  # Click 2: choose +Y side
    assert len(sess.model.areas) == 4

    # 5. EXTEND, TRIM & MATCH_PROP work through _on_canvas_member_action
    b_vert = draw_beam(sess, plane, (3.0, 0.5), (3.0, 3.0), section_spec="BEAM250x500")[0]
    panel.set_tool(DrawToolKind.EXTEND)
    panel._on_canvas_member_action("extend", b_vert, 3.0, 0.6)
    panel._on_canvas_member_action("extend", b1, 3.0, 0.0)
    ext_mem = next(m for m in sess.model.members if m.id == b_vert)
    n_map = {n.id: n for n in sess.model.nodes}
    assert min(n_map[ext_mem.i_node].xyz[1], n_map[ext_mem.j_node].xyz[1]) == pytest.approx(0.0, abs=1e-4)

    panel.set_tool(DrawToolKind.MATCH_PROP)
    panel._on_canvas_member_action("match_prop", b1, 3.0, 0.0)
    panel._on_canvas_member_action("match_prop", b_vert, 3.0, 1.5)
    assert next(m for m in sess.model.members if m.id == b_vert).section_id == "BEAM300x600"

    # 6. Deleting selected shear wall via workbench delete action removes wall & orphan nodes
    panel.close()
    win = StructAIViewerWindow(model=sess.model, headless_test=True)
    try:
        before_areas = len(win._model.areas)
        win._on_layout2d_selection_committed([("area", w1)])
        win._on_layout2d_delete_requested()
        assert len(win._model.areas) == before_areas - 1
        assert all(a.id != w1 for a in win._model.areas)
        assert win.undo_edit()
        assert len(win._model.areas) == before_areas
    finally:
        win.close()


def n_map_xy(sess: ModelEditSession, mem: object) -> tuple[tuple[float, float], tuple[float, float]]:
    nm = {n.id: n for n in sess.model.nodes}
    return ((nm[mem.i_node].xyz[0], nm[mem.i_node].xyz[1]), (nm[mem.j_node].xyz[0], nm[mem.j_node].xyz[1]))


def test_member_label_angle_aligns_y_and_diagonal_members() -> None:
    from structai.viewer.layout2d.canvas_widget import _member_label_angle_deg

    # Horizontal X beams (+X / -X) always read left-to-right (0 deg)
    assert _member_label_angle_deg(100.0, 0.0) == pytest.approx(0.0)
    assert _member_label_angle_deg(-100.0, 0.0) == pytest.approx(0.0)

    # Vertical Y beams (up or down in screen coords) always read bottom-to-top (-90 deg)
    assert _member_label_angle_deg(0.0, -100.0) == pytest.approx(-90.0)
    assert _member_label_angle_deg(0.0, 100.0) == pytest.approx(-90.0)

    # Diagonal beams stay in [-90, 90) so text is never upside down
    assert _member_label_angle_deg(100.0, -100.0) == pytest.approx(-45.0)
    assert _member_label_angle_deg(-100.0, 100.0) == pytest.approx(-45.0)
    assert _member_label_angle_deg(100.0, 100.0) == pytest.approx(45.0)
    assert _member_label_angle_deg(-100.0, -100.0) == pytest.approx(45.0)


def test_2d_default_hide_supports_and_projection_cache_perf() -> None:
    """2D layout defaults show_supports=False and reuses QPixmap projection cache on hover/pan."""
    import time

    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    from structai.usm import Material, Member, Meta, Node, Section, UsmModel, compute_csi_axes
    from structai.viewer.layout2d import Layout2DPanel

    _app = QApplication.instance() or QApplication([])
    mat = Material(id="C30", type="concrete", grade="C30", e=3.0e7, nu=0.2, density=25.0, fc=14300.0)
    sec = Section(id="BM300x600", shape="rect", dims={"b": 0.3, "h": 0.6}, material_id="C30")
    nodes: list[Node] = []
    members: list[Member] = []
    # 35 x 30 grid -> ~2000 beams + 1085 nodes with restraints
    nx, ny = 35, 30
    for iy in range(ny):
        for ix in range(nx):
            nodes.append(
                Node(
                    id=f"N_{ix}_{iy}",
                    xyz=(ix * 6.0, iy * 6.0, 3.6),
                    restraint=(True,) * 6,
                )
            )
    ax_x = compute_csi_axes((0.0, 0.0, 3.6), (6.0, 0.0, 3.6))
    ax_y = compute_csi_axes((0.0, 0.0, 3.6), (0.0, 6.0, 3.6))
    for iy in range(ny):
        for ix in range(nx):
            if ix + 1 < nx:
                members.append(
                    Member(
                        id=f"BX_{ix}_{iy}",
                        i_node=f"N_{ix}_{iy}",
                        j_node=f"N_{ix + 1}_{iy}",
                        section_id="BM300x600",
                        role="beam",
                        local_axes=ax_x,
                    )
                )
            if iy + 1 < ny:
                members.append(
                    Member(
                        id=f"BY_{ix}_{iy}",
                        i_node=f"N_{ix}_{iy}",
                        j_node=f"N_{ix}_{iy + 1}",
                        section_id="BM300x600",
                        role="beam",
                        local_axes=ax_y,
                    )
                )

    model = UsmModel(
        meta=Meta(project="Perf2D"),
        materials=[mat],
        sections=[sec],
        nodes=nodes,
        members=members,
    )
    sess = ModelEditSession(model)
    lp = Layout2DPanel()
    try:
        lp.resize(900, 640)
        lp.show()
        assert lp.show_supports_check.isChecked() is False
        assert lp.canvas.show_supports is False

        lp.sync_from_model(model, sess, fit_view=True)
        _app.processEvents()
        lp.canvas.repaint()
        first_pm = lp.canvas._projection_cache
        assert first_pm is not None

        # Hover move in SELECT mode and selection change reuse exact same projection cache
        ev = QMouseEvent(
            QMouseEvent.Type.MouseMove,
            QPointF(200.0, 200.0),
            QPointF(200.0, 200.0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        lp.canvas.mouseMoveEvent(ev)
        lp.canvas.set_selected_items([("member", "BX_0_0")])
        t0 = time.perf_counter()
        lp.canvas.repaint()
        dt = time.perf_counter() - t0
        assert lp.canvas._projection_cache is first_pm
        assert dt < 0.25

        # Toggling support checkbox invalidates & updates canvas state
        lp.show_supports_check.setChecked(True)
        assert lp.canvas.show_supports is True
        lp.canvas.repaint()
        assert lp.canvas._projection_cache is not first_pm
    finally:
        lp.close()
