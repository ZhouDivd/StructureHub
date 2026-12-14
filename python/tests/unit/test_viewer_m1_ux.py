"""Unit tests for Milestone M1 UX upgrades: 3D load glyphs/labels, context menu, and .ydb drop."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication

from structai.usm import (
    Area,
    AreaLoad,
    LineLoad,
    LoadPattern,
    Loads,
    Material,
    Member,
    Meta,
    Node,
    PointLoad,
    Section,
    UsmModel,
    compute_csi_axes,
)
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.glyphs import build_load_labels, build_loads_glyphs
from structai.viewer.scene import build_scene
from structai.viewer.state import DisplayOptions


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _make_loaded_frame_model() -> UsmModel:
    mat_c = Material(id="C40", type="concrete", grade="C40", e=3.25e7, nu=0.2, density=25.0, fc=19.1)
    sec_col = Section(id="C500x500", shape="rect", dims={"b": 0.5, "h": 0.5}, material_id="C40")
    sec_bm = Section(id="B300x600", shape="rect", dims={"b": 0.3, "h": 0.6}, material_id="C40")
    sec_slab = Section(id="SLAB_150", shape="slab", dims={"thickness": 0.15}, material_id="C40")
    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True,) * 6),
        Node(id="N2", xyz=(6.0, 0.0, 0.0), restraint=(True,) * 6),
        Node(id="N3", xyz=(6.0, 6.0, 0.0), restraint=(True,) * 6),
        Node(id="N4", xyz=(0.0, 6.0, 0.0), restraint=(True,) * 6),
        Node(id="N5", xyz=(0.0, 0.0, 4.0)),
        Node(id="N6", xyz=(6.0, 0.0, 4.0)),
        Node(id="N7", xyz=(6.0, 6.0, 4.0)),
        Node(id="N8", xyz=(0.0, 6.0, 4.0)),
    ]
    pts = {n.id: n.xyz for n in nodes}

    def _mem(mid: str, ni: str, nj: str, sec: str, role: str) -> Member:
        return Member(
            id=mid,
            i_node=ni,
            j_node=nj,
            section_id=sec,
            role=role,  # type: ignore[arg-type]
            local_axes=compute_csi_axes(pts[ni], pts[nj]),
        )

    members = [
        _mem("C1", "N1", "N5", "C500x500", "column"),
        _mem("C2", "N2", "N6", "C500x500", "column"),
        _mem("C3", "N3", "N7", "C500x500", "column"),
        _mem("C4", "N4", "N8", "C500x500", "column"),
        _mem("B1", "N5", "N6", "B300x600", "beam"),
        _mem("B2", "N6", "N7", "B300x600", "beam"),
        _mem("B3", "N7", "N8", "B300x600", "beam"),
        _mem("B4", "N8", "N5", "B300x600", "beam"),
    ]
    areas = [
        Area(
            id="S1",
            node_ids=["N5", "N6", "N7", "N8"],
            type="slab",
            section_id="SLAB_150",
            thickness=0.15,
            material_id="C40",
        )
    ]
    return UsmModel(
        meta=Meta(project="M1LoadLabelTest", units="kN_m_C"),
        materials=[mat_c],
        sections=[sec_col, sec_bm, sec_slab],
        nodes=nodes,
        members=members,
        areas=areas,
        load_patterns=[
            LoadPattern(id="DEAD", type="dead", self_weight_factor=1.0),
            LoadPattern(id="LIVE", type="live", self_weight_factor=0.0),
        ],
        loads=Loads(
            area=[
                AreaLoad(area_id="S1", pattern="DEAD", direction="gravity", value=4.0),
                AreaLoad(area_id="S1", pattern="LIVE", direction="gravity", value=16.5),
            ],
            line=[LineLoad(member_id="B1", pattern="DEAD", direction="gravity", val_i=12.0, val_j=12.0)],
            point=[PointLoad(node_id="N5", pattern="DEAD", forces=(0.0, 0.0, -50.0, 0.0, 0.0, 0.0))],
        ),
    )


def test_load_glyphs_comb_and_labels_in_scene() -> None:
    model = _make_loaded_frame_model()
    mesh_all = build_loads_glyphs(model, span=10.0)
    # 1 point + 3 line (comb) + 2 area (DEAD + LIVE) = 6 arrows * 12 tris
    assert mesh_all is not None and mesh_all.n_cells == 6 * 12

    mesh_beam_only = build_loads_glyphs(
        model,
        span=10.0,
        visible_member_ids={"B1"},
        visible_area_ids=set(),
        visible_node_ids=set(),
    )
    assert mesh_beam_only is not None and mesh_beam_only.n_cells == 3 * 12

    pos, texts = build_load_labels(model)
    assert pos.shape == (3, 3)
    assert any("D:4.0" in t and "L:16.5" in t for t in texts)
    assert any("D:12.0" in t for t in texts)
    assert any("D:Fz-50" in t for t in texts)

    scene = build_scene(model, options=DisplayOptions(show_loads=True))
    assert scene.loads_glyphs is not None
    assert scene.load_label_positions is not None
    assert len(scene.load_label_texts) == 3


def test_context_menu_and_select_same_section() -> None:
    _ensure_qapp()
    model = _make_loaded_frame_model()
    win = StructAIViewerWindow(model=model, headless_test=True)
    try:
        win.set_selection([("member", "B1")], append=False)
        same = win.select_same_section()
        assert {oid for _t, oid in same} == {"B1", "B2", "B3", "B4"}

        menu = win._show_viewport_context_menu(QPoint(10, 10))
        assert menu is not None
        labels = [act.text() for act in menu.actions() if not act.isSeparator()]
        assert any("隔离选中" in lbl for lbl in labels)
        assert any("选中同截面构件" in lbl for lbl in labels)
        assert any("施加荷载" in lbl for lbl in labels)
        assert any("查看内力图" in lbl for lbl in labels)
        assert any("荷载" in lbl for lbl in labels)

        win.clear_selection()
        menu_empty = win._show_viewport_context_menu(QPoint(10, 10))
        assert menu_empty is not None
        empty_labels = [act.text() for act in menu_empty.actions() if not act.isSeparator()]
        assert not any("隔离选中" in lbl for lbl in empty_labels)
        assert any("显示全部构件" in lbl for lbl in empty_labels)
    finally:
        win.close()


def test_ydb_drag_and_drop_and_recent_file(tmp_path: Path) -> None:
    _ensure_qapp()
    ydb_path = tmp_path / "mini_drop.ydb"
    conn = sqlite3.connect(str(ydb_path))
    conn.executescript(
        """
        CREATE TABLE tblFloor (ID INTEGER PRIMARY KEY, No_ INTEGER, Name TEXT, StdFlrID INTEGER,
                               LevelB REAL, Height REAL);
        CREATE TABLE tblColSect (ID INTEGER PRIMARY KEY, No_ INTEGER, Name TEXT, Mat INTEGER,
                                 Kind INTEGER, ShapeVal TEXT, b REAL, h REAL);
        CREATE TABLE tblJoint (ID INTEGER PRIMARY KEY, No_ INTEGER, StdFlrID INTEGER,
                               X REAL, Y REAL, HDiff REAL);
        CREATE TABLE tblColSeg (ID INTEGER PRIMARY KEY, No_ INTEGER, StdFlrID INTEGER,
                                SectID INTEGER, JtID INTEGER, Rotation REAL, HDiffB REAL);
        """
    )
    conn.execute("INSERT INTO tblFloor VALUES (1, 1, '1F', 10, 0.0, 3600.0)")
    conn.execute("INSERT INTO tblColSect VALUES (1, 1, '', 6, 1, '1,500,500,6,1,', 500.0, 500.0)")
    conn.execute("INSERT INTO tblJoint VALUES (1, 1, 10, 0.0, 0.0, 0.0)")
    conn.execute("INSERT INTO tblColSeg VALUES (1, 1, 10, 1, 1, 0.0, 0.0)")
    conn.commit()
    conn.close()

    win = StructAIViewerWindow(headless_test=True)
    try:
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(ydb_path))])
        drag = QDragEnterEvent(
            QPoint(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win.dragEnterEvent(drag)
        assert drag.isAccepted() is True

        drop = QDropEvent(
            QPoint(10, 10),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win.dropEvent(drop)
        assert drop.isAccepted() is True
        assert win._model is not None and len(win._model.members) == 1

        # Re-open from recent files helper
        win._open_recent_file(str(ydb_path))
        assert win._model is not None and len(win._model.members) == 1
    finally:
        win.close()


def test_clip_and_load_form_widgets_have_nonzero_width_and_work() -> None:
    """All QFormLayout fields in ManualOpsPanel must stay non-zero width and drive clip/load actions."""
    from structai.viewer.workbench import _CollapsibleSection

    qapp = _ensure_qapp()
    model = _make_loaded_frame_model()
    win = StructAIViewerWindow(model=model, headless_test=True)
    try:
        win.resize(1280, 820)
        win.show()
        qapp.processEvents()

        wp = win.workbench_panel
        for sec in wp.edit_page.findChildren(_CollapsibleSection):
            sec.set_expanded(True)
        for sec in wp.clip_vtu_page.findChildren(_CollapsibleSection):
            sec.set_expanded(True)
        qapp.processEvents()

        win._open_rail_page("edit", drawer_open=True)
        qapp.processEvents()
        for w in (
            wp.edit_role_combo,
            wp.edit_cardinal_combo,
            wp.edit_beta_spin,
            wp.load_kind_combo,
            wp.load_scope_combo,
            wp.load_pattern_combo,
            wp.fx_spin,
            wp.fy_spin,
            wp.fz_spin,
        ):
            assert w.width() > 60 and w.height() >= 20

        win._open_rail_page("vtu", drawer_open=True)
        qapp.processEvents()
        for w in (
            wp.vtu_scalar_combo,
            wp.vtu_cut_axis_combo,
            wp.clip_spins["x_min"],
            wp.clip_spins["x_max"],
            wp.clip_spins["z_max"],
            wp.line_width_spin,
            wp.label_font_family_combo,
        ):
            assert w.width() > 60 and w.height() >= 20

        # Test 3D clipping box reduces rendered member set
        wp.clip_spins["x_max"].setValue(40)
        wp.clip_enable_check.setChecked(True)
        qapp.processEvents()
        assert win._filter.clip_box is not None
        assert win._scene is not None
        assert len(win._scene.member_ids_rendered) < len(model.members)

        # Test load assignment through UI controls
        before_line_count = len(win._model.loads.line)
        kind_idx = wp.load_kind_combo.findData("line")
        scope_idx = wp.load_scope_combo.findData("all_model")
        wp.load_kind_combo.setCurrentIndex(kind_idx)
        wp.load_scope_combo.setCurrentIndex(scope_idx)
        wp.line_load_spin.setValue(12.5)
        win._on_apply_load_clicked()
        assert len(win._model.loads.line) > before_line_count
        assert win._options.show_loads is True
    finally:
        win.close()
