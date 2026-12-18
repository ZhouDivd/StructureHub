"""Unit tests for Milestone M3 polish, UX, dynamic tool routing, naming dedup, and LOD."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from structai.usm import (
    Area,
    Material,
    Member,
    Meta,
    Node,
    Section,
    UsmModel,
    area_section_label,
    compute_csi_axes,
)
from structai.viewer import edit_actions, panels_p2, viewport_interaction
from structai.viewer.app import LARGE_MODEL_MEMBER_THRESHOLD, StructAIViewerWindow
from structai.viewer.copilot import tools as copilot_tools
from structai.viewer.copilot.tools import build_default_registry
from structai.viewer.viewport_hud import SelectionFilterBar, ViewportHudBar
from structai.viewer.yjk_params_dialog import YjkPreprocessDialog


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def test_area_section_label_shared() -> None:
    slab = Area(
        id="A1",
        type="slab",
        node_ids=["N1", "N2", "N3", "N4"],
        thickness=0.12,
        material_id="C30",
    )
    wall = Area(
        id="A2",
        type="wall",
        node_ids=["N1", "N2", "N5", "N6"],
        thickness=0.25,
        material_id="C35",
    )
    explicit = Area(
        id="A3",
        type="slab",
        node_ids=["N1", "N2", "N3", "N4"],
        thickness=0.18,
        material_id="C30",
        section_id="SLAB_CORE_180",
    )

    assert area_section_label(slab) == "SLAB_120"
    assert area_section_label(wall) == "WALL_250"
    assert area_section_label(explicit) == "SLAB_CORE_180"

    assert not hasattr(panels_p2, "_area_section_label")
    assert not hasattr(edit_actions.EditActionsMixin, "_area_section_label")
    assert panels_p2.area_section_label is area_section_label
    assert edit_actions.area_section_label is area_section_label
    assert viewport_interaction.area_section_label is area_section_label
    assert copilot_tools._area_section_label is area_section_label


def test_viewport_hud_bg_in_display_menu_and_selection_badges() -> None:
    _ensure_qapp()
    hud = ViewportHudBar()
    try:
        assert hud.bg_combo is not None
        assert hud.bg_color_btn is not None
        assert hud.bg_menu_action in hud.display_menu.actions()

        bar = SelectionFilterBar()
        try:
            for role_key in ("column", "beam", "brace", "slab", "wall", "node", "other"):
                btn = bar.role_buttons[role_key]
                assert not btn.icon().isNull()
        finally:
            bar.close()
    finally:
        hud.close()


def test_yjk_params_dialog_sidebar_and_search() -> None:
    _ensure_qapp()
    dlg = YjkPreprocessDialog()
    try:
        assert dlg.tabs.count() == 8
        assert dlg.nav_list.count() == 8
        assert dlg.tabs.tabBar().isHidden()

        dlg.nav_list.setCurrentRow(3)
        assert dlg.tabs.currentIndex() == 3

        dlg.search_edit.setText("阻尼")
        assert dlg.tabs.currentIndex() == 1
        assert "(" in dlg.nav_list.item(1).text()

        dlg.search_edit.clear()
        for idx in range(dlg.nav_list.count()):
            assert "(" not in dlg.nav_list.item(idx).text()
    finally:
        dlg.close()


def test_copilot_dynamic_tool_routing() -> None:
    reg = build_default_registry()
    all_tools = reg.to_openai_tools()
    all_names = {t["function"]["name"] for t in all_tools}
    assert len(all_tools) == 47

    modeling_tools = reg.to_openai_tools(
        context={
            "has_model": True,
            "has_results": False,
            "has_underlay": False,
            "web_search_enabled": False,
            "user_text": "把二层主梁截面修改为HN800",
        }
    )
    modeling_names = {t["function"]["name"] for t in modeling_tools}
    assert len(modeling_tools) <= int(len(all_tools) * 0.75)
    assert not any(name.startswith("underlay_") for name in modeling_names)
    assert not any(name.startswith("rhino_") for name in modeling_names)
    assert "web_search" not in modeling_names
    assert "query_members" in modeling_names

    dxf_names = {
        t["function"]["name"]
        for t in reg.to_openai_tools(
            context={
                "has_model": True,
                "has_results": False,
                "has_underlay": False,
                "web_search_enabled": False,
                "user_text": "导入 DXF 底图并识别柱墙",
            }
        )
    }
    assert "underlay_detect_columns_walls" in dxf_names

    rhino_names = {
        t["function"]["name"]
        for t in reg.to_openai_tools(
            context={
                "has_model": True,
                "has_results": False,
                "has_underlay": False,
                "web_search_enabled": False,
                "user_text": "从 Rhino 导出结构模型",
            }
        )
    }
    assert any(name.startswith("rhino_") for name in rhino_names)
    assert rhino_names <= all_names


def _make_member_count_model(member_count: int) -> UsmModel:
    mat = Material(id="Q355", type="steel", grade="Q355", e=2.06e8, nu=0.3, density=78.5, fy=355.0)
    sec = Section(
        id="HN400x200",
        shape="i_section",
        dims={"h": 0.4, "b": 0.2, "tw": 0.008, "tf": 0.013},
        material_id="Q355",
    )
    nodes = [
        Node(id="N1", xyz=(0.0, 0.0, 0.0), restraint=(True,) * 6),
        Node(id="N2", xyz=(6.0, 0.0, 0.0)),
    ]
    axes = compute_csi_axes((0.0, 0.0, 0.0), (6.0, 0.0, 0.0))
    members = [
        Member(
            id=f"M{i + 1}",
            role="beam",
            i_node="N1",
            j_node="N2",
            section_id="HN400x200",
            local_axes=axes,
        )
        for i in range(member_count)
    ]
    return UsmModel(
        meta=Meta(project="lod_test", units="kN_m_C"),
        materials=[mat],
        sections=[sec],
        nodes=nodes,
        members=members,
        areas=[],
    )


def test_large_model_auto_wireframe_lod() -> None:
    assert LARGE_MODEL_MEMBER_THRESHOLD == 2000
    _ensure_qapp()

    win_small = StructAIViewerWindow(headless_test=True)
    try:
        win_small._options.show_extruded_sections = True
        win_small.load_model(_make_member_count_model(10))
        assert win_small._options.show_extruded_sections is True
    finally:
        win_small.close()

    win_large = StructAIViewerWindow(headless_test=True)
    try:
        win_large._options.show_extruded_sections = True
        win_large.load_model(_make_member_count_model(LARGE_MODEL_MEMBER_THRESHOLD + 5))
        assert win_large._options.show_extruded_sections is False
    finally:
        win_large.close()
