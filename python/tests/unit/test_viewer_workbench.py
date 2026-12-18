"""Unit tests for the interactive VTK Workbench manual operations and ModelEditSession."""

from __future__ import annotations

from pathlib import Path

import pyvista as pv
from PySide6.QtWidgets import QApplication

from structai.usm import (
    Area,
    DisplacementResult,
    LoadPattern,
    Material,
    Member,
    MemberForceResult,
    Meta,
    ModalResult,
    Node,
    Section,
    UsmModel,
    UsmResults,
    compute_csi_axes,
    load_usm,
)
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.editor import RELEASE_PRESETS, RESTRAINT_PRESETS, ModelEditSession
from structai.viewer.state import ViewerFilter, filter_areas, filter_members


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_workbench_model() -> UsmModel:
    mat_c = Material(
        id="C40",
        type="concrete",
        grade="C40",
        e=3.25e7,
        nu=0.2,
        density=25.0,
        fc=19.1,
    )
    mat_s = Material(
        id="Q355",
        type="steel",
        grade="Q355",
        e=2.06e8,
        nu=0.3,
        density=78.5,
        fy=355000.0,
    )
    sec_col = Section(
        id="C500x500",
        shape="rect",
        dims={"b": 0.5, "h": 0.5},
        material_id="C40",
    )
    sec_beam = Section(
        id="B300x600",
        shape="rect",
        dims={"b": 0.3, "h": 0.6},
        material_id="C40",
    )
    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N2", xyz=(6.0, 0.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N3", xyz=(6.0, 6.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N4", xyz=(0.0, 6.0, 0.0), restraint=(True, True, True, True, True, True)),
        Node(id="N5", xyz=(0.0, 0.0, 4.0)),
        Node(id="N6", xyz=(6.0, 0.0, 4.0)),
        Node(id="N7", xyz=(6.0, 6.0, 4.0)),
        Node(id="N8", xyz=(0.0, 6.0, 4.0)),
    ]
    node_xyz = {n.id: n.xyz for n in nodes}

    def _member(mid: str, i_id: str, j_id: str, sec_id: str, role: str) -> Member:
        return Member(
            id=mid,
            i_node=i_id,
            j_node=j_id,
            section_id=sec_id,
            role=role,  # type: ignore[arg-type]
            local_axes=compute_csi_axes(node_xyz[i_id], node_xyz[j_id]),
            group="Story1",
        )

    members = [
        _member("C1", "N1", "N5", "C500x500", "column"),
        _member("C2", "N2", "N6", "C500x500", "column"),
        _member("C3", "N3", "N7", "C500x500", "column"),
        _member("C4", "N4", "N8", "C500x500", "column"),
        _member("B1", "N5", "N6", "B300x600", "beam"),
        _member("B2", "N6", "N7", "B300x600", "beam"),
        _member("B3", "N7", "N8", "B300x600", "beam"),
        _member("B4", "N8", "N5", "B300x600", "beam"),
    ]
    areas = [
        Area(
            id="S1",
            node_ids=["N5", "N6", "N7", "N8"],
            type="slab",
            thickness=0.15,
            material_id="C40",
        )
    ]
    disp_dead = {
        nid: DisplacementResult(u1=0.001, u2=0.0, u3=-0.003, r1=0.0, r2=0.0, r3=0.0)
        for nid in node_xyz
    }
    force_dead = {
        m.id: MemberForceResult(
            stations=[0.0, 0.5, 1.0],
            p=[-220.0, -210.0, -200.0],
            v2=[15.0, 0.0, -15.0],
            v3=[0.0, 0.0, 0.0],
            t=[0.0, 0.0, 0.0],
            m2=[0.0, 0.0, 0.0],
            m3=[-35.0, 45.0, -35.0],
        )
        for m in members
    }
    results = UsmResults(
        modal=[ModalResult(mode=1, period_s=0.625, frequency_hz=1.6)],
        node_displacements={"DEAD": disp_dead},
        member_forces={"DEAD": force_dead},
    )
    return UsmModel(
        meta=Meta(project="WorkbenchTest", units="kN_m_C", source="test"),
        materials=[mat_c, mat_s],
        sections=[sec_col, sec_beam],
        nodes=nodes,
        members=members,
        areas=areas,
        results=results,
    )


def test_viewer_filter_hidden_and_clip_box() -> None:
    model = _make_workbench_model()

    vf_hidden = ViewerFilter(hidden_member_ids={"B1", "B2"}, hidden_area_ids={"S1"})
    visible_members = filter_members(model, vf_hidden)
    visible_areas = filter_areas(model, vf_hidden)
    assert {m.id for m in visible_members} == {"C1", "C2", "C3", "C4", "B3", "B4"}
    assert visible_areas == []

    # Clip box retaining only columns near X<=1, Y<=1 (C1: N1->N5 at (0,0,*))
    vf_clip = ViewerFilter(clip_box=(-0.5, 1.0, -0.5, 1.0, -0.5, 5.0))
    clipped_members = filter_members(model, vf_clip)
    assert [m.id for m in clipped_members] == ["C1"]
    assert filter_areas(model, vf_clip) == []


def _member_by_id(model: UsmModel, member_id: str) -> Member:
    member = next((m for m in model.members if m.id == member_id), None)
    assert member is not None
    return member


def _node_by_id(model: UsmModel, node_id: str) -> Node:
    node = next((n for n in model.nodes if n.id == node_id), None)
    assert node is not None
    return node


def test_model_edit_session_operations_and_undo_redo(tmp_path: Path) -> None:
    model = _make_workbench_model()
    session = ModelEditSession(model)

    assert not session.can_undo
    assert not session.can_redo
    assert not session.dirty

    # 1. Assign newly parsed GB steel section H500x250x10x16 to B1
    changed = session.assign_member_section(["B1"], "H500x250x10x16", material_id="Q355")
    assert changed == 1
    assert any(s.id == "H500x250x10x16" for s in session.model.sections)
    assert _member_by_id(session.model, "B1").section_id == "H500x250x10x16"
    assert session.can_undo
    assert session.dirty

    # 2. Assign role, end releases, node restraint, and point load
    assert session.assign_member_role(["B1"], "brace") == 1
    assert _member_by_id(session.model, "B1").role == "brace"

    rel_i, rel_j = RELEASE_PRESETS["PIN_PIN"]
    assert session.assign_member_releases(["B1"], rel_i, rel_j) == 1
    assert _member_by_id(session.model, "B1").releases_i == rel_i
    assert _member_by_id(session.model, "B1").releases_j == rel_j

    assert session.assign_node_restraint(["N1"], RESTRAINT_PRESETS["PINNED"]) == 1
    assert _node_by_id(session.model, "N1").restraint == RESTRAINT_PRESETS["PINNED"]

    assert session.add_point_load("N5", "DEAD", (0.0, 0.0, -120.0)) == 1
    assert len(session.model.loads.point) == 1
    assert session.model.loads.point[0].forces[2] == -120.0

    # 3. Delete a member and verify Undo / Redo restores it
    assert session.delete_members(["B4"]) == 1
    assert all(m.id != "B4" for m in session.model.members)
    assert session.undo() is True
    assert any(m.id == "B4" for m in session.model.members)
    assert session.can_redo is True
    assert session.redo() is True
    assert all(m.id != "B4" for m in session.model.members)

    # Undo deletion before validating and saving
    assert session.undo() is True
    assert session.validate() == []

    saved_path = session.save(tmp_path / "edited_model.usm.json")
    assert saved_path.exists()
    reloaded = load_usm(saved_path)
    assert _member_by_id(reloaded, "B1").section_id == "H500x250x10x16"
    assert _node_by_id(reloaded, "N1").restraint == RESTRAINT_PRESETS["PINNED"]


def test_viewer_workbench_manual_operations_and_vtu(tmp_path: Path) -> None:
    _ensure_qapp()
    model = _make_workbench_model()
    win = StructAIViewerWindow(model=model, headless_test=True)
    try:
        assert win.edit_session is not None
        assert win.workbench_panel.code_table.rowCount() == 0

        # Focus object, isolate, hide, show all
        assert win.focus_object("member", "B1") is True
        assert win._last_pick is not None
        assert win._last_pick.object_id == "B1"

        res_iso = win.isolate_selected()
        assert res_iso is not None
        assert "B1" in res_iso.member_ids_rendered
        assert "B2" not in res_iso.member_ids_rendered

        res_all = win.show_all_objects()
        assert res_all is not None
        assert len(res_all.member_ids_rendered) == 8

        assert win.focus_object("member", "B2") is True
        res_hidden = win.hide_selected()
        assert res_hidden is not None
        assert "B2" not in res_hidden.member_ids_rendered

        win.show_all_objects()

        # Bounding-box clipping
        res_clip = win.set_clip_box((-0.5, 1.0, -0.5, 1.0, -0.5, 5.0))
        assert res_clip is not None
        assert res_clip.member_ids_rendered == ["C1"]
        win.set_clip_box(None)

        # Manual model edits via GUI API + Undo/Redo + Save
        assert win.apply_section_to_selected("H500x250x10x16", role="beam", member_ids=["B1"]) is True
        assert win._model is not None
        assert _member_by_id(win._model, "B1").section_id == "H500x250x10x16"

        rel_i, rel_j = RELEASE_PRESETS["PIN_PIN"]
        assert win.apply_releases_to_selected(rel_i, rel_j, member_ids=["B1"]) is True
        assert _member_by_id(win._model, "B1").releases_i == rel_i

        assert win.apply_restraint_to_selected(RESTRAINT_PRESETS["PINNED"], node_ids=["N1"]) is True
        assert _node_by_id(win._model, "N1").restraint == RESTRAINT_PRESETS["PINNED"]

        assert win.apply_point_load_to_selected("DEAD", (0.0, 0.0, -80.0), node_id="N5") is True
        assert len(win._model.loads.point) == 1

        assert win.undo_edit() is True
        assert len(win._model.loads.point) == 0
        assert win.redo_edit() is True
        assert len(win._model.loads.point) == 1

        out_usm = win.save_model(tmp_path / "gui_saved.usm.json")
        assert out_usm.exists()
        assert _member_by_id(load_usm(out_usm), "B1").section_id == "H500x250x10x16"

        # Interactive GB code check populates code_table
        report = win.run_code_check_interactive()
        assert report is not None
        assert win.workbench_panel.code_table.rowCount() == len(model.members)

        # VTU viewer load + exit
        grid = pv.ImageData(dimensions=(3, 3, 3), spacing=(10.0, 10.0, 10.0))
        grid.point_data["Mises_MPa"] = [float(i * 15.0) for i in range(grid.n_points)]
        grid.point_data["U_mag_mm"] = [float(i * 0.2) for i in range(grid.n_points)]
        vtu_path = tmp_path / "joint_test.vtu"
        grid.cast_to_unstructured_grid().save(vtu_path)

        assert win.load_vtu_file(vtu_path, scalar="Mises_MPa") is True
        assert win.workbench_panel.exit_vtu_btn.isEnabled() is True
        assert win.workbench_panel.vtu_scalar_combo.count() >= 2

        win.exit_vtu_mode()
        assert win.workbench_panel.exit_vtu_btn.isEnabled() is False

        # Mixed selection breakdown, Revit-style filter_selection & SelectionFilterBar
        win.set_selection(
            [("member", "C1"), ("member", "B1"), ("area", "S1"), ("node", "N5")],
            append=False,
        )
        bd = win.get_selection_breakdown()
        assert bd["total"] == 4
        assert bd["counts"]["column"] == 1
        assert bd["counts"]["beam"] == 1
        assert bd["counts"]["slab"] == 1
        assert bd["counts"]["node"] == 1
        assert win.selection_filter_bar.isHidden() is False

        # Mixed selection + AreaLoad auto-filters out S1 cleanly
        assert win.workbench_panel.load_kind_combo.count() == 3
        area_idx = win.workbench_panel.load_kind_combo.findData("area")
        win.workbench_panel.load_kind_combo.setCurrentIndex(area_idx)
        win.workbench_panel.area_load_spin.setValue(3.5)
        win._on_apply_load_clicked()
        assert any(
            al.area_id == "S1" and al.value == 3.5 for al in win._model.loads.area
        )

        # Narrow selection to slabs via filter_selection
        kept = win.filter_selection(roles={"slab"})
        assert kept == [("area", "S1")]

        # HUD story quick switcher sync
        assert win.viewport_hud.story_quick_combo.count() >= 2
        win.set_pick_mask("slab")
        assert win.get_pick_mask() == "slab"
    finally:
        win.close()


def test_load_pattern_combo_includes_live_and_preserves_selection() -> None:
    _ensure_qapp()
    model = _make_workbench_model().model_copy(
        update={
            "load_patterns": [LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0)]
        }
    )
    win = StructAIViewerWindow(model=model, headless_test=True)
    try:
        combo = win.workbench_panel.load_pattern_combo
        items = [combo.itemText(i) for i in range(combo.count())]
        for expected in ("DEAD", "LIVE", "WIND_X", "WIND_Y"):
            assert expected in items

        live_idx = combo.findText("LIVE")
        assert live_idx >= 0
        combo.setCurrentIndex(live_idx)
        win.workbench_panel.sync_from_model(model)
        assert combo.currentText() == "LIVE"

        # Applying an area load with LIVE auto-creates LIVE pattern on the DEAD-only model
        assert win.apply_area_load_to_selected("LIVE", 2.0, area_ids=["S1"]) is True
        assert any(lp.id == "LIVE" and lp.type == "live" for lp in win._model.load_patterns)
    finally:
        win.close()


def test_reset_3d_view_and_hud_full_building_recovery() -> None:
    _ensure_qapp()
    model = _make_workbench_model()
    win = StructAIViewerWindow(model=model, headless_test=True)
    try:
        assert len(win._scene.member_ids_rendered) == 8
        assert len(win._scene.area_ids_rendered) == 1

        # 1. Switch to elevation view: story combo resets to 0 ("3D 全楼"), elev combo selects item >= 1
        win.set_elevation_view("X", 0.0)
        assert win._filter.clip_box is not None
        assert win.viewport_hud.story_quick_combo.currentIndex() == 0
        assert win.viewport_hud.elev_quick_combo.currentIndex() >= 1

        # Clicking "3D 全楼" while index is already 0 must still fire via activated signal
        win.viewport_hud.story_quick_combo.activated.emit(0)
        assert win._filter.clip_box is None
        assert win.viewport_hud.elev_quick_combo.currentIndex() == 0
        assert win._options.camera_preset.value == "iso"
        assert len(win._scene.member_ids_rendered) == 8
        assert len(win._scene.area_ids_rendered) == 1

        # 2. Isolate a single member, then recover full 3D building via HUD "3D 全楼"
        win.focus_object("member", "B1")
        assert win.isolate_selected() is not None
        assert len(win._scene.member_ids_rendered) < 8

        win.viewport_hud.story_quick_combo.activated.emit(0)
        assert win._filter.member_ids == []
        assert win._filter.clip_box is None
        assert len(win._scene.member_ids_rendered) == 8
        assert len(win._scene.area_ids_rendered) == 1

        # 3. Story plan view + model edit preserves active story in HUD; stepping back to 0 restores full 3D
        win.set_plan_view("Story1", 3.6)
        assert win.viewport_hud.story_quick_combo.currentIndex() >= 1
        win._sync_after_model_edit("edit")
        assert win.viewport_hud.story_quick_combo.currentIndex() >= 1

        win.viewport_hud._step_story(-win.viewport_hud.story_quick_combo.currentIndex())
        assert win.viewport_hud.story_quick_combo.currentIndex() == 0
        assert win._filter.clip_box is None
        assert len(win._scene.member_ids_rendered) == 8
    finally:
        win.close()

