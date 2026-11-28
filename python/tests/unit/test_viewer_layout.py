"""Unit tests for viewer workspace perspectives and contextual strip layout."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from structai.usm import Material, Member, Meta, Node, Section, UsmModel, UsmResults, compute_csi_axes
from structai.viewer.app import StructAIViewerWindow
from structai.viewer.layout_manager import WorkspacePreset
from structai.viewer.state import ViewerMode


def _get_qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _sample_model() -> UsmModel:
    n1_xyz = (0.0, 0.0, 0.0)
    n2_xyz = (0.0, 0.0, 3.6)
    return UsmModel(
        meta=Meta(project="LayoutTest"),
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


def test_workspace_perspectives_and_reset() -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        assert window._active_workspace == WorkspacePreset.ANALYSIS
        assert window.workspace_combo.currentData() == WorkspacePreset.ANALYSIS.value
        assert window.activity_rail.active_page() == "pipeline"
        assert window.activity_rail.is_drawer_open() is True
        assert window.side_drawer.isHidden() is False
        assert window.doc_tabs.current_index() == 0
        assert window.header_bar.active_workflow() == "analysis"

        window.set_workspace(WorkspacePreset.DETAIL)
        assert window.activity_rail.active_page() == "vtu"
        assert window.side_drawer.isHidden() is False
        assert window.workbench_panel.tabs.currentIndex() == 1
        assert window.header_bar.active_workflow() == "detail"

        window.set_workspace(WorkspacePreset.VIEWPORT_ONLY)
        assert window.side_drawer.isHidden() is True
        assert window.bottom_drawer.isHidden() is True
        assert window.floating_inspector.isHidden() is True

        window.set_workspace(WorkspacePreset.MODELING)
        assert window.activity_rail.active_page() == "edit"
        assert window.side_drawer.isHidden() is False
        assert window.workbench_panel.tabs.currentIndex() == 0
        assert window.header_bar.active_workflow() == "modeling"

        window.reset_layout()
        assert window._active_workspace == WorkspacePreset.ANALYSIS
        assert window.side_drawer.isHidden() is False
        assert window.bottom_drawer.isHidden() is False
        assert window.bottom_drawer.is_expanded() is False
        assert window.doc_tabs.current_index() == 0
    finally:
        window.close()


def test_contextual_strip_visibility_by_mode() -> None:
    _get_qapp()
    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        window.set_mode(ViewerMode.MODEL)
        assert window.component_combo.isHidden() is True
        assert window.component_label.isHidden() is True
        assert window.scale_spin.isHidden() is True
        assert window.auto_scale_check.isHidden() is True
        assert window.scale_label.isHidden() is True
        assert window.mode_spin.isHidden() is True
        assert window.modal_label.isHidden() is True

        window.set_mode(ViewerMode.DEFORMED)
        assert window.scale_spin.isHidden() is False
        assert window.auto_scale_check.isHidden() is False
        assert window.scale_label.isHidden() is False
        assert window.component_combo.isHidden() is True
        assert window.mode_spin.isHidden() is True

        window.set_mode(ViewerMode.FORCE_DIAGRAM)
        assert window.component_combo.isHidden() is False
        assert window.component_label.isHidden() is False
        assert window.scale_spin.isHidden() is False
        assert window.mode_spin.isHidden() is True

        window.set_mode(ViewerMode.MODAL)
        assert window.mode_spin.isHidden() is False
        assert window.modal_label.isHidden() is False
        assert window.scale_spin.isHidden() is False
        assert window.component_combo.isHidden() is True
    finally:
        window.close()


def test_vtu_reload_invalidates_stale_mesh_and_mode_switch_clears_vtu_legend(tmp_path) -> None:
    import time
    from structai.abaqus.odb_export import write_ascii_vtu

    _get_qapp()
    vtu_path = tmp_path / "joint.vtu"
    write_ascii_vtu(
        vtu_path,
        points=[(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)],
        cells=[[0, 1, 2], [0, 2, 3]],
        cell_types=[5, 5],
        point_data={"Mises_MPa": [1.0, 2.0, 23.5, 5.0], "Mises_SNEG_MPa": [1.0, 2.0, 27.9, 6.0]},
        cell_data={"Mises_MPa": [1.0, 23.5], "Mises_SNEG_MPa": [1.0, 27.9]},
    )

    window = StructAIViewerWindow(model=_sample_model(), headless_test=True)
    try:
        window.load_vtu_file(vtu_path, scalar="Mises_MPa")
        assert window._vtu_last_range == (1.0, 23.5)
        assert window._current_legend_spec().vmax == 23.5

        idx_sneg = window.workbench_panel.vtu_scalar_combo.findData("Mises_SNEG_MPa")
        assert idx_sneg >= 0
        window.workbench_panel.vtu_scalar_combo.setCurrentIndex(idx_sneg)
        assert window._vtu_last_range == (1.0, 27.9)
        assert window._current_legend_spec().vmax == 27.9

        # Overwrite same path on disk with updated Mises_MPa; reload must see new values.
        time.sleep(0.02)
        write_ascii_vtu(
            vtu_path,
            points=[(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)],
            cells=[[0, 1, 2], [0, 2, 3]],
            cell_types=[5, 5],
            point_data={"Mises_MPa": [1.0, 2.0, 33.1, 5.0], "Mises_SNEG_MPa": [1.0, 2.0, 28.3, 6.0]},
            cell_data={"Mises_MPa": [1.0, 33.1], "Mises_SNEG_MPa": [1.0, 28.3]},
        )
        window.load_vtu_file(vtu_path, scalar="Mises_MPa")
        assert window._vtu_last_range == (1.0, 33.1)
        assert window._current_legend_spec().vmax == 33.1

        # Switching global display mode directly from VTU mode must update legend off VTU spec.
        window.set_mode(ViewerMode.UTILIZATION)
        assert window._vtu_active_path is None
        spec = window._current_legend_spec()
        assert spec is not None
        assert "Mises" not in spec.title

        # Returning to global USM via plan/reset/load_model and switching background must NOT jump back to VTU.
        window.load_vtu_file(vtu_path, scalar="Mises_MPa")
        assert window._vtu_active_path is not None
        window.doc_tabs.set_current_index(0)
        window.set_background_color("white")
        assert window.doc_tabs.current_index() == 0

        window.load_model(_sample_model())
        assert window._vtu_active_path is None
        assert window._vtu_ctrl.raw_mesh is None
        assert window.doc_tabs.current_index() == 0
        window.set_background_color("dark")
        assert window._vtu_active_path is None
    finally:
        window.close()
