"""Integration tests for the finalized persistent inspector and bottom Result Center."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from structai.usm import (
    Material,
    Member,
    Meta,
    Node,
    Section,
    UsmModel,
    UsmResults,
    compute_csi_axes,
)
from structai.usm.schema import MemberForceResult
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.state import DisplayOptions, PickEvent


def _qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _model() -> UsmModel:
    p1 = (0.0, 0.0, 0.0)
    p2 = (0.0, 0.0, 3.6)
    return UsmModel(
        meta=Meta(project="FinalRedesign"),
        materials=[Material(id="M", type="steel", grade="Q355", e=2.06e8, nu=0.3, density=78.5)],
        sections=[Section(id="S", shape="rect", dims={"b": 0.2, "h": 0.4}, material_id="M")],
        nodes=[Node(id="N1", xyz=p1), Node(id="N2", xyz=p2)],
        members=[
            Member(
                id="C1",
                i_node="N1",
                j_node="N2",
                section_id="S",
                role="column",
                local_axes=compute_csi_axes(p1, p2),
            )
        ],
        results=UsmResults(
            member_forces={
                "ULS_1.3D_1.5L": {
                    "C1": MemberForceResult(
                        stations=[0.0, 3.6],
                        p=[-1842.6, -1800.0],
                        v2=[34.7, 34.7],
                        v3=[0.0, 0.0],
                        t=[0.0, 0.0],
                        m2=[96.4, -40.0],
                        m3=[-58.1, 20.0],
                    )
                }
            }
        ),
    )


def test_persistent_inspector_summary_details_and_panel_shortcuts() -> None:
    _qapp()
    win = StructAIViewerWindow(model=_model(), headless_test=True)
    try:
        assert DisplayOptions().background_color == "#eef1f6"
        assert "#eef1f6" in win.styleSheet()
        assert win.main_splitter.count() == 4
        assert not win.inspector_panel.isHidden()
        assert win.inspector_collapsed_handle.isHidden()
        assert win.inspector_collapsed_handle.width() == 26
        assert win.inspector_panel.stack.currentWidget() == win.inspector_panel.summary_page
        assert win.inspector_panel.summary_labels["objects"].text() == "2 / 1"
        assert win.inspector_panel.summary_labels["weight"].text() == "22.61 kN"
        for key in ("drift", "max_disp", "max_dc", "alerts"):
            assert key in win.inspector_panel.summary_labels

        win.handle_pick_event(PickEvent(object_type="member", object_id="C1", role="column"))
        assert win.inspector_panel.stack.currentWidget() == win.inspector_panel.details_page
        assert not win.floating_inspector.isHidden()
        win.clear_selection()
        assert win.inspector_panel.stack.currentWidget() == win.inspector_panel.summary_page

        win.action_toggle_model_tree.trigger()
        assert win.side_drawer.isHidden()
        assert not win.side_collapsed_handle.isHidden()
        assert win.side_collapsed_handle.width() == 26
        win.action_toggle_model_tree.trigger()
        assert not win.side_drawer.isHidden()

        win.action_toggle_inspector.trigger()
        assert win.inspector_panel.isHidden()
        assert not win.inspector_collapsed_handle.isHidden()
        win.inspector_collapsed_handle.click()
        assert not win.inspector_panel.isHidden()
        assert win.inspector_collapsed_handle.isHidden()

        assert win.action_toggle_ribbon.shortcut().toString() == "Ctrl+F1"
        win.action_toggle_ribbon.trigger()
        assert win.ribbon_bar.is_collapsed() is True
        win.action_toggle_ribbon.trigger()
        assert win.ribbon_bar.is_collapsed() is False

        assert win.action_toggle_result_center.shortcut().toString() == "Alt+2"
        shortcuts = {s.toString() for s in win.action_toggle_result_center.shortcuts()}
        assert {"Alt+2", "Alt+0"} <= shortcuts
    finally:
        win.close()


def test_results_table_mounted_directly_in_result_center() -> None:
    _qapp()
    win = StructAIViewerWindow(model=_model(), headless_test=True)
    try:
        assert win.right_tabs.indexOf(win.results_table_panel) < 0
        assert win.bottom_drawer.results_widget is win.results_table_panel
        assert win.bottom_drawer.tabs.indexOf(win.results_table_panel) == 1
        assert win.bottom_drawer.tabs.currentIndex() == 0
        assert [button.text() for button in win.bottom_drawer.header_buttons] == [
            "消息",
            "结果表",
            "求解日志",
            "进度",
        ]

        win.bottom_drawer.header_buttons[1].click()
        assert win.bottom_drawer.is_expanded()
        assert win.bottom_drawer.tabs.currentWidget() is win.results_table_panel

        win.bottom_drawer.set_expanded(False)
        win.doc_tabs.show_results_table_tab()
        assert win.bottom_drawer.is_expanded()
        assert win.bottom_drawer.tabs.currentWidget() is win.results_table_panel
    finally:
        win.close()


def test_node_coord_spinboxes_have_editable_width() -> None:
    app = _qapp()
    win = StructAIViewerWindow(model=_model(), headless_test=True)
    win.resize(1440, 900)
    win._open_rail_page("edit", drawer_open=True)
    win.show()
    app.processEvents()
    try:
        wp = win.workbench_panel
        for sp in (wp.node_x_spin, wp.node_y_spin, wp.node_z_spin):
            assert sp.lineEdit().width() >= 40
            assert not sp.isReadOnly()
    finally:
        win.close()


def test_inspector_selection_renders_structured_engineering_groups() -> None:
    _qapp()
    win = StructAIViewerWindow(model=_model(), headless_test=True)
    try:
        win.handle_pick_event(
            PickEvent(
                object_type="member",
                object_id="C1",
                role="column",
                story="Story3",
                metrics={"dc_ratio": 0.62, "stability": 0.58},
            )
        )
        insp = win.inspector_panel
        assert insp.title_label.text() == "C1"
        assert insp.subtitle_label.text() == "柱"
        assert insp.dc_chip.text() == "D/C 0.62"
        assert not insp.dc_chip.isHidden()
        assert not insp.section_group.isHidden()
        assert not insp.force_group.isHidden()
        assert not insp.dc_group.isHidden()
        assert insp.dc_progress_bar.value() == 62
        assert "ULS_1.3D_1.5L" == insp.force_group.right_lbl.text()

        force_texts = [lbl.text() for _k, lbl, _u, _t in insp.force_group._rows]
        assert any("-1 842.6" in txt for txt in force_texts)
        assert any("96.4" in txt for txt in force_texts)
        assert any("-58.1" in txt for txt in force_texts)
        assert any("34.7" in txt for txt in force_texts)

        # Node pick switches groups & bottom action buttons to node FEA actions
        win.handle_pick_event(PickEvent(object_type="node", object_id="N2", role="joint"))
        assert insp.title_label.text() == "N2"
        assert insp.subtitle_label.text() == "节点"
        assert insp.secondary_action_btn.text() == "节点下传"
        assert insp.primary_action_btn.text() == "Abaqus 求解"
        assert insp.dc_group.isHidden()
    finally:
        win.close()
