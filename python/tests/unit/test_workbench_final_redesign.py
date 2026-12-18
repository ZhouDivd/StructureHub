"""Integration tests for the finalized persistent inspector and bottom Result Center."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from structai.usm import Material, Member, Meta, Node, Section, UsmModel, UsmResults, compute_csi_axes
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
        results=UsmResults(),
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
