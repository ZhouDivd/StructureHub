"""Unit tests for the finalized top chrome: header bar, Ribbon bar, and activity rail.

Covers:
* 40px header; only save / undo / redo quick buttons visible; legacy entry points kept
  as hidden compatibility attributes.
* RibbonBar: six workflow tabs, 32px tab row + 74px body, minimize/collapse API, and
  ``actionRequested`` / ``workflowSelected`` signals.
* Header <-> Ribbon workflow sync through the assembled window.
* ActivityRail width moved from 48px to 52px.
"""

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
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.chrome_widgets import ActivityRail, RibbonBar, WorkflowHeaderBar


def _get_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _sample_model() -> UsmModel:
    n1_xyz = (0.0, 0.0, 0.0)
    n2_xyz = (0.0, 0.0, 3.6)
    return UsmModel(
        meta=Meta(project="RibbonTest"),
        materials=[
            Material(id="M1", type="steel", grade="Q355", e=2.06e8, nu=0.3, density=78.5, fy=3.55e5)
        ],
        sections=[Section(id="S1", shape="rect", dims={"b": 0.2, "h": 0.4}, material_id="M1")],
        nodes=[
            Node(id="N1", xyz=n1_xyz, restraint=(True, True, True, True, True, True)),
            Node(id="N2", xyz=n2_xyz),
        ],
        members=[
            Member(
                id="C1",
                i_node="N1",
                j_node="N2",
                section_id="S1",
                role="column",
                local_axes=compute_csi_axes(n1_xyz, n2_xyz),
            )
        ],
        results=UsmResults(),
    )


# ---------------------------------------------------------------------------
# Header bar
# ---------------------------------------------------------------------------
def test_header_bar_is_40px_and_quick_buttons() -> None:
    _get_qapp()
    header = WorkflowHeaderBar()
    try:
        assert header.height() == 40
        assert header.minimumHeight() <= 40

        # Visible quick-access and header-right controls on the 40px header.
        for attr in (
            "app_menu_btn",
            "project_label",
            "save_btn",
            "undo_btn",
            "redo_btn",
            "vp_layout_btn",
            "tree_toggle_btn",
            "inspector_toggle_btn",
            "theme_toggle_btn",
            "export_menu_btn",
        ):
            assert hasattr(header, attr), attr
            assert not getattr(header, attr).isHidden(), attr

        # Legacy entry points are retained as attributes but hidden.
        for attr in (
            "new_btn",
            "open_btn",
            "close_btn",
            "split_combo",
            "workflow_group",
        ):
            assert hasattr(header, attr), attr
            assert getattr(header, attr).isHidden(), attr

        # Compatibility menu alias still exists; app_menu_btn opens main menu.
        assert header.menu_btn is not None
    finally:
        header.close()


def test_header_workflow_api_roundtrip() -> None:
    _get_qapp()
    header = WorkflowHeaderBar()
    try:
        for wf in ("modeling", "analysis", "results", "detail", "code"):
            header.set_active_workflow(wf)
            assert header.active_workflow() == wf
    finally:
        header.close()


# ---------------------------------------------------------------------------
# Ribbon bar
# ---------------------------------------------------------------------------
def test_ribbon_structure_six_tabs_and_dimensions() -> None:
    _get_qapp()
    ribbon = RibbonBar()
    try:
        assert ribbon.tab_row.height() == RibbonBar.TAB_ROW_HEIGHT == 32
        assert ribbon.body.height() == RibbonBar.BODY_HEIGHT == 72

        assert list(ribbon.tab_buttons.keys()) == [
            "modeling",
            "loads",
            "analysis",
            "results",
            "detail",
            "code",
        ]

        assert set(ribbon.action_buttons.keys()) == set(RibbonBar.RIBBON_ICON_MAP.keys())
        for light in (True, False):
            ribbon.apply_icon_theme(light)
            for token, btn in ribbon.action_buttons.items():
                assert not btn.icon().isNull(), f"Null ribbon icon: {token} (light={light})"
    finally:
        ribbon.close()


def test_ribbon_workflow_api_and_signals() -> None:
    _get_qapp()
    ribbon = RibbonBar()
    try:
        selected: list[str] = []
        ribbon.workflowSelected.connect(selected.append)

        ribbon.set_active_workflow("analysis")
        assert ribbon.active_workflow() == "analysis"
        assert selected == []  # programmatic set does not emit

        ribbon.tab_buttons["loads"].click()
        assert ribbon.active_workflow() == "loads"
        assert selected == ["loads"]

        ribbon.set_active_workflow("code")
        assert ribbon.active_workflow() == "code"
    finally:
        ribbon.close()


def test_ribbon_action_requested_signal() -> None:
    _get_qapp()
    ribbon = RibbonBar()
    try:
        received: list[str] = []
        ribbon.actionRequested.connect(received.append)

        ribbon.action_buttons["analysis.run_etabs"].click()
        ribbon.action_buttons["loads.clear"].click()
        ribbon.trigger_action("code.report")

        assert received == ["analysis.run_etabs", "loads.clear", "code.report"]
    finally:
        ribbon.close()


def test_ribbon_collapse_api() -> None:
    _get_qapp()
    ribbon = RibbonBar()
    try:
        assert ribbon.is_collapsed() is False
        assert ribbon.body.isHidden() is False

        collapsed_states: list[bool] = []
        ribbon.collapsedChanged.connect(collapsed_states.append)

        ribbon.set_collapsed(True)
        assert ribbon.is_collapsed() is True
        assert ribbon.body.isHidden() is True
        assert collapsed_states == [True]

        ribbon.toggle_collapsed()
        assert ribbon.is_collapsed() is False
        assert ribbon.body.isHidden() is False
        assert collapsed_states == [True, False]

        ribbon.set_collapsed(False)
        assert ribbon.is_collapsed() is False
    finally:
        ribbon.close()


# ---------------------------------------------------------------------------
# Activity rail
# ---------------------------------------------------------------------------
def test_activity_rail_width_52() -> None:
    _get_qapp()
    rail = ActivityRail()
    try:
        assert rail.width() == 52
        for light in (True, False):
            rail.apply_icon_theme(light)
            for key, btn in rail.buttons.items():
                assert btn.width() == 42
                assert not btn.icon().isNull(), f"Null rail icon: {key} (light={light})"
            assert not rail.copilot_btn.icon().isNull()
            assert not rail.prefs_btn.icon().isNull()
    finally:
        rail.close()


# ---------------------------------------------------------------------------
# Assembled window
# ---------------------------------------------------------------------------
def test_window_creates_ribbon_and_syncs_workflow() -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        assert hasattr(window, "ribbon_bar")
        assert isinstance(window.ribbon_bar, RibbonBar)

        # Ribbon tab follows header pill selection.
        window.header_bar.set_active_workflow("results")
        assert window.ribbon_bar.active_workflow() == "results"

        # Header pill follows Ribbon tab selection (unknown-to-header keys ignored).
        window.ribbon_bar.set_active_workflow("analysis")
        assert window.header_bar.active_workflow() == "analysis"

        window.ribbon_bar.tab_buttons["detail"].click()
        assert window.header_bar.active_workflow() == "detail"
    finally:
        window.close()


def test_ribbon_action_dispatch_to_existing_methods() -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        calls: list[str] = []
        window._on_run_etabs_clicked = lambda: calls.append("etabs")  # type: ignore[method-assign]
        window._on_run_yjk_clicked = lambda: calls.append("yjk")  # type: ignore[method-assign]
        window._on_apply_load_clicked = lambda: calls.append("apply_load")  # type: ignore[method-assign]
        window._on_clear_load_clicked = lambda: calls.append("clear_load")  # type: ignore[method-assign]
        window._on_build_report_clicked = lambda: calls.append("report")  # type: ignore[method-assign]

        window.ribbon_bar.trigger_action("analysis.run_etabs")
        window.ribbon_bar.trigger_action("analysis.run_yjk")
        window.ribbon_bar.trigger_action("loads.apply")
        window.ribbon_bar.trigger_action("loads.clear")
        window.ribbon_bar.trigger_action("code.report")

        assert calls == ["etabs", "yjk", "apply_load", "clear_load", "report"]
    finally:
        window.close()


def test_loads_workflow_opens_edit_page_without_preset() -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        preset_calls: list[object] = []
        original_set_workspace = window.set_workspace

        def _recording_set_workspace(preset: object) -> None:
            preset_calls.append(preset)
            original_set_workspace(preset)

        window.set_workspace = _recording_set_workspace  # type: ignore[method-assign]

        window.ribbon_bar.tab_buttons["loads"].click()

        # Loads route to the edit / load-controls page only.
        assert window.activity_rail.active_page() == "edit"
        # No WorkspacePreset perspective was applied for the loads workflow.
        assert preset_calls == []
    finally:
        window.close()
