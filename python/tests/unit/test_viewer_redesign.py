"""Unit tests for StructAI viewer redesign (ActivityRail, FloatingInspectorCard, FloatingAnimBar, CollapsibleBottomDrawer, Folded Top Menu)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from structai.usm import Material, Member, Meta, Node, Section, UsmModel, UsmResults, compute_csi_axes
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.state import PickEvent, ViewerMode


def _get_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _sample_model() -> UsmModel:
    n1_xyz = (0.0, 0.0, 0.0)
    n2_xyz = (0.0, 0.0, 3.6)
    return UsmModel(
        meta=Meta(project="RedesignTest"),
        materials=[Material(id="M1", type="steel", grade="Q355", e=2.06e8, nu=0.3, density=78.5, fy=3.55e5)],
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


def test_folded_top_menu_and_workflows() -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        assert window.menuBar().isHidden() is True
        assert window.header_bar.menu_btn.menu() is not None

        for wf in ["modeling", "analysis", "results", "detail", "code"]:
            window.header_bar.set_active_workflow(wf)
            assert window.header_bar.active_workflow() == wf
    finally:
        window.close()


def test_activity_rail_toggle() -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        rail = window.activity_rail
        # Click different page
        rail.set_active_page("filter", True)
        assert rail.active_page() == "filter"
        assert rail.is_drawer_open() is True

        # Click active page once -> collapses
        rail.set_active_page("filter", False)
        assert rail.is_drawer_open() is False

        # Click active page again -> expands
        rail.set_active_page("filter", True)
        assert rail.is_drawer_open() is True
    finally:
        window.close()


def test_pipeline_tree_panel_navigation() -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        panel = window.pipeline_panel
        panel.sync_from_model(_sample_model(), vtu_name="", slice_label="", code_summary="")

        activated = []
        panel.pipelineActivated.connect(lambda k: activated.append(k))

        # Emit simulated clicks or test navigation routing
        panel.pipelineActivated.emit("plan_cut")
        assert "plan_cut" in activated
        window.activity_rail.set_active_page("filter", True)
        assert window.activity_rail.active_page() == "filter"

        panel.pipelineActivated.emit("code_check")
        assert "code_check" in activated
        window.activity_rail.set_active_page("solve", True)
        assert window.activity_rail.active_page() == "solve"
    finally:
        window.close()


def test_floating_inspector_card() -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        inspector = window.floating_inspector
        assert inspector.isHidden() is True

        # Member pick event
        member_pick = PickEvent(object_type="member", object_id="C1", role="column")
        window.handle_pick_event(member_pick)
        assert inspector.isHidden() is False
        assert inspector.member_actions_widget.isHidden() is False
        assert inspector.node_actions_widget.isHidden() is True

        # Node pick event
        node_pick = PickEvent(object_type="node", object_id="N1", role="joint")
        window.handle_pick_event(node_pick)
        assert inspector.isHidden() is False
        assert inspector.node_actions_widget.isHidden() is False
        assert inspector.member_actions_widget.isHidden() is True

        # Clear selection hides floating inspector automatically
        window.clear_selection()
        assert inspector.isHidden() is True
    finally:
        window.close()


def test_floating_anim_bar_visibility() -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        anim_bar = window.floating_anim_bar

        window.set_mode(ViewerMode.MODEL)
        assert anim_bar.isHidden() is True

        window.set_mode(ViewerMode.FORCE_DIAGRAM)
        assert anim_bar.isHidden() is True

        window.set_mode(ViewerMode.UTILIZATION)
        assert anim_bar.isHidden() is True

        window.set_mode(ViewerMode.DEFORMED)
        assert anim_bar.isHidden() is False

        window.set_mode(ViewerMode.MODAL)
        assert anim_bar.isHidden() is False
    finally:
        window.close()


def test_document_viewport_tabs_and_vtu(tmp_path) -> None:
    from structai.abaqus.odb_export import write_ascii_vtu

    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        vtu_path = tmp_path / "test.vtu"
        write_ascii_vtu(
            vtu_path,
            points=[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)],
            cells=[[0, 1, 2]],
            cell_types=[5],
            point_data={"Mises_MPa": [1.0, 2.0, 3.0, 4.0]},
        )

        assert window._scene is not None
        window.load_vtu_file(vtu_path, scalar="Mises_MPa")
        assert window.doc_tabs.current_index() == 1
        assert window._scene is not None  # Global scene preserved

        window.doc_tabs.set_global_vtu_split(True)
        assert window.doc_tabs.current_index() == 0

        window.set_background_color("white")
        assert window.doc_tabs.current_index() == 0
    finally:
        window.close()


def test_collapsible_bottom_drawer() -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        drawer = window.bottom_drawer
        assert drawer.is_expanded() is False

        drawer.toggle()
        assert drawer.is_expanded() is True

        drawer.set_expanded(False)
        assert drawer.is_expanded() is False

        drawer.append_log("hello structai")
        assert "hello structai" in drawer.latest_label.toolTip()
        assert "hello structai" in drawer.log_view.toPlainText()
    finally:
        window.close()


def test_picking_nodes_and_members_with_and_without_show_nodes() -> None:
    _get_qapp()
    model = _sample_model()
    window = StructAIViewerWindow(model=model, headless_test=True)
    try:
        window.plotter.render()
        renderer = window.plotter.renderer

        def _proj(xyz: tuple[float, float, float]) -> tuple[float, float]:
            renderer.SetWorldPoint(float(xyz[0]), float(xyz[1]), float(xyz[2]), 1.0)
            renderer.WorldToDisplay()
            dp = renderer.GetDisplayPoint()
            return float(dp[0]), float(dp[1])

        n2 = next(n for n in model.nodes if n.id == "N2")
        n1 = next(n for n in model.nodes if n.id == "N1")
        mid_xyz = (
            0.5 * (n1.xyz[0] + n2.xyz[0]),
            0.5 * (n1.xyz[1] + n2.xyz[1]),
            0.5 * (n1.xyz[2] + n2.xyz[2]),
        )

        # 1. Default show_nodes=False: clicking node N2 still selects node!
        assert window._options.show_nodes is False
        nx, ny = _proj(n2.xyz)
        evt_node_default = window._pick_at_display_pos(nx, ny)
        assert evt_node_default is not None
        assert evt_node_default.object_type == "node"
        assert evt_node_default.object_id == "N2"

        # 2. Enable show_nodes=True: clicking member midpoint selects member C1, not hijacked by node!
        window.toggle_actions["show_nodes"].setChecked(True)
        window.plotter.render()
        mx, my = _proj(mid_xyz)
        evt_member_with_nodes = window._pick_at_display_pos(mx, my)
        assert evt_member_with_nodes is not None
        assert evt_member_with_nodes.object_type == "member"
        assert evt_member_with_nodes.object_id == "C1"

        # 3. With show_nodes=True: clicking node N2 selects node N2
        nx2, ny2 = _proj(n2.xyz)
        evt_node_shown = window._pick_at_display_pos(nx2, ny2)
        assert evt_node_shown is not None
        assert evt_node_shown.object_type == "node"
        assert evt_node_shown.object_id == "N2"
    finally:
        window.close()


def test_pipe_section_renders_circular_cylinder_mesh() -> None:
    from structai.usm import Material, Member, Meta, Node, Section, compute_csi_axes
    from structai.viewer.mesh_builders import build_extruded_members_mesh

    n1 = Node(id="N1", xyz=(0.0, 0.0, 0.0))
    n2 = Node(id="N2", xyz=(3.0, 0.0, 0.0))
    sec_pipe = Section(id="P140x5", shape="pipe", dims={"od": 0.14, "tw": 0.005}, material_id="Q355")
    sec_rect = Section(id="B300x500", shape="rect", dims={"b": 0.3, "h": 0.5}, material_id="Q355")
    mem_pipe = Member(
        id="M1",
        i_node="N1",
        j_node="N2",
        section_id="P140x5",
        role="brace",
        local_axes=compute_csi_axes(n1.xyz, n2.xyz),
    )
    mem_rect = Member(
        id="M2",
        i_node="N1",
        j_node="N2",
        section_id="B300x500",
        role="beam",
        local_axes=compute_csi_axes(n1.xyz, n2.xyz),
    )
    mesh = build_extruded_members_mesh(
        [mem_pipe, mem_rect],
        {"N1": n1, "N2": n2},
        {"P140x5": sec_pipe, "B300x500": sec_rect},
    )
    assert mesh is not None
    # Pipe uses 16-gon cylinder (32 pts, 18 faces); rect uses box (8 pts, 6 faces)
    assert mesh.n_points == 40
    assert mesh.n_cells == 24
    assert list(mesh.cell_data["member_index"]).count(0) == 18
    assert list(mesh.cell_data["member_index"]).count(1) == 6


def test_multi_viewport_independent_zoom_by_default() -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        window.set_viewport_layout("1x2")
        mv = window.multi_viewport
        assert len(mv.panes) == 2
        assert mv.sync_cam_check.isChecked() is False

        p0_before = mv.panes[0].plotter.camera_position
        p1_before = mv.panes[1].plotter.camera_position
        mv.panes[0].plotter.camera.Dolly(1.8)
        mv._on_pane_camera_moved(0)
        assert mv.panes[0].plotter.camera_position != p0_before
        assert mv.panes[1].plotter.camera_position == p1_before

        mv.sync_cam_check.setChecked(True)
        mv._on_pane_camera_moved(0)
        assert mv.panes[1].plotter.camera_position == mv.panes[0].plotter.camera_position
    finally:
        window.close()
