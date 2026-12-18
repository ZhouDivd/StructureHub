"""Central area, viewport overlays, side drawer stack, and tab wiring mixin."""

from __future__ import annotations

from typing import Any

import pyvista as pv
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.actions.menus_toolbar import _ARCH_DISPLAY_TOGGLES
from structai.viewer.chrome_widgets import ActivityRail
from structai.viewer.copilot.panel import CopilotPanel
from structai.viewer.document_tabs import DocumentViewportTabs
from structai.viewer.inspector_panel import InspectorPanel
from structai.viewer.layout_manager import WorkspacePreset
from structai.viewer.multi_viewport import MultiViewportGrid
from structai.viewer.panels_p2 import ModelTreePanel, PlanElevationPanel, ResultsTablePanel
from structai.viewer.pipeline_panel import PipelineTreePanel
from structai.viewer.result_center import ResultCenter
from structai.viewer.scene_assets_panel import SceneAssetsPanel
from structai.viewer.state import CameraPreset
from structai.viewer.themes import _ROLE_OPTIONS, _TOGGLE_SPECS
from structai.viewer.viewport_hud import (
    FloatingAnimBar,
    FloatingInspectorCard,
    SelectionFilterBar,
    ViewportHudBar,
)
from structai.viewer.viewport_viewcube import ViewCubeWidget
from structai.viewer.workbench import ManualOpsPanel

_RAIL_PAGE_ORDER: tuple[str, ...] = ("pipeline", "filter", "edit", "vtu", "solve", "style", "scene")


class DocksPanelsMixin:
    """Mixin building the central viewport area, side drawer pages, and workbench wiring."""

    def _build_central_area(self) -> None:
        central = QWidget(self)
        outer_layout = QVBoxLayout(central)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        outer_layout.addWidget(self.header_bar)
        if hasattr(self, "ribbon_bar"):
            outer_layout.addWidget(self.ribbon_bar)

        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)

        self.activity_rail = ActivityRail(central)
        self.activity_rail.pageToggled.connect(self._on_rail_page_toggled)
        self.activity_rail.copilotToggled.connect(self.toggle_copilot_panel)
        self.activity_rail.preferencesRequested.connect(self.show_graphics_preferences_dialog)
        body_row.addWidget(self.activity_rail)

        self.side_collapsed_handle = QToolButton(central)
        self.side_collapsed_handle.setObjectName("sideCollapsedHandle")
        self.side_collapsed_handle.setFixedWidth(26)
        self.side_collapsed_handle.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding
        )
        self.side_collapsed_handle.setText("\n".join("模型树"))
        self.side_collapsed_handle.setToolTip("展开模型树 (Alt+1)")
        self.side_collapsed_handle.clicked.connect(
            lambda: self._open_rail_page(self.activity_rail.active_page(), drawer_open=True)
        )
        self.side_collapsed_handle.hide()
        body_row.addWidget(self.side_collapsed_handle)

        self.main_splitter = QSplitter(Qt.Orientation.Horizontal, central)
        self.main_splitter.setHandleWidth(5)
        self.main_splitter.setChildrenCollapsible(False)

        # Left collapsible single-layer drawer (replaces legacy filter_dock + left_tabs)
        self.side_drawer = QFrame(self.main_splitter)
        self.side_drawer.setObjectName("sideDrawer")
        self.side_drawer.setMinimumWidth(220)
        self.side_drawer.setMaximumWidth(640)
        drawer_layout = QVBoxLayout(self.side_drawer)
        drawer_layout.setContentsMargins(6, 6, 6, 6)
        drawer_layout.setSpacing(6)

        self.side_drawer_stack = QStackedWidget(self.side_drawer)
        drawer_layout.addWidget(self.side_drawer_stack, stretch=1)

        self.side_footer_bar = QFrame(self.side_drawer)
        self.side_footer_bar.setObjectName("sideFooterBar")
        footer_layout = QHBoxLayout(self.side_footer_bar)
        footer_layout.setContentsMargins(8, 4, 8, 4)
        footer_layout.setSpacing(4)
        self.side_footer_label = QLabel(
            "节点 0 · 杆件 0 · 截面 0 · 组合 0",
            self.side_footer_bar,
        )
        self.side_footer_label.setObjectName("sideFooterLabel")
        self.side_footer_label.setStyleSheet("background: transparent; font-size: 11px;")
        footer_layout.addWidget(self.side_footer_label)
        drawer_layout.addWidget(self.side_footer_bar)

        self.main_splitter.addWidget(self.side_drawer)

        self.filter_dock = self.side_drawer
        self.left_tabs = self.side_drawer_stack

        # Right column: Document tabs (Global 3D / Abaqus VTU / Results Table) + Bottom drawer
        center_col = QWidget(self.main_splitter)
        center_layout = QVBoxLayout(center_col)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setSpacing(0)

        self.viewport_stack = QStackedWidget(center_col)
        viewport_container = QWidget(self.viewport_stack)
        self._viewport_container = viewport_container
        vp_layout = QVBoxLayout(viewport_container)
        vp_layout.setContentsMargins(0, 0, 0, 0)
        vp_layout.setSpacing(0)

        if self._headless:
            self.viewport_placeholder = QLabel("Headless VTK Offscreen Viewport", viewport_container)
            self.viewport_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.viewport_placeholder.setStyleSheet("color: #64748b; font-size: 13px;")
            vp_layout.addWidget(self.viewport_placeholder)
            self.plotter: Any = pv.Plotter(off_screen=True, window_size=(1024, 720))
            self._apply_plotter_background(self._options.background_color)
        else:
            from pyvistaqt import QtInteractor

            self.plotter = QtInteractor(viewport_container)
            self._apply_plotter_background(self._options.background_color)
            vp_layout.addWidget(self.plotter.interactor)
            self._install_vtk_pick_observer()
            self._apply_render_quality()

        # Floating viewport HUD overlays inside _viewport_container
        self._build_viewport_overlays(viewport_container)
        viewport_container.installEventFilter(self)

        if not self._headless:
            self._install_legend_overlay(viewport_container)

        self.multi_viewport = MultiViewportGrid(headless=self._headless, parent=self.viewport_stack)
        self.viewport_stack.addWidget(viewport_container)
        self.viewport_stack.addWidget(self.multi_viewport)

        self.results_table_panel = ResultsTablePanel(center_col)
        self.results_table_panel.memberSelected.connect(self._on_results_table_member_selected)
        self.results_table_panel.membersSelected.connect(self._on_results_table_members_selected)

        from structai.viewer.layout2d import Layout2DPanel

        self.layout2d_panel = Layout2DPanel(
            ensure_session=self._ensure_layout2d_edit_session,
            parent=center_col,
        )
        self.layout2d_panel.split2d3dToggled.connect(self._on_layout2d_split_toggled)
        self.layout2d_panel.modelMutated.connect(self._on_layout2d_model_mutated)
        self.layout2d_panel.selectionCommitted.connect(self._on_layout2d_selection_committed)
        self.layout2d_panel.undoRequested.connect(self.undo_edit)
        self.layout2d_panel.redoRequested.connect(self.redo_edit)
        self.layout2d_panel.deleteRequested.connect(self._on_layout2d_delete_requested)

        from structai.viewer.walkthrough import WalkthroughWidget

        self.walkthrough_widget = WalkthroughWidget(
            headless_test=self._headless,
            parent=center_col,
        )
        self.walkthrough_widget.exportHtmlRequested.connect(self._on_export_walkthrough_dialog)

        self.doc_tabs = DocumentViewportTabs(
            global_widget=self.viewport_stack,
            results_table_widget=None,
            layout2d_widget=self.layout2d_panel,
            walkthrough_widget=self.walkthrough_widget,
            headless=self._headless,
            parent=center_col,
        )
        self.doc_tabs.activeTabChanged.connect(self._on_document_tab_changed)
        self.doc_tabs.splitCompareToggled.connect(self._on_vtu_split_toggled)
        self.doc_tabs.backToGlobalRequested.connect(self._on_back_to_global_requested)
        self.doc_tabs.vtu_cut_quick_check.toggled.connect(self._on_doc_vtu_cut_quick_toggled)
        self.doc_tabs.vtu_scalar_combo.currentIndexChanged.connect(self._on_doc_vtu_scalar_changed)

        self.right_tabs = self.doc_tabs.tab_widget
        self.vtu_plotter = self.doc_tabs.vtu_plotter
        self._vtu_legend_overlay: Any | None = None
        if not self._headless:
            self._install_vtu_legend_overlay(self.doc_tabs.vtu_canvas_frame)

        center_layout.addWidget(self.doc_tabs, stretch=1)

        self.bottom_drawer = ResultCenter(
            results_widget=self.results_table_panel,
            parent=center_col,
        )
        self.bottom_drawer.setObjectName("bottomDrawer")
        self.bottom_drawer.toggle_btn.setText("▸ 结果中心")
        self.bottom_drawer.tabs.currentChanged.connect(self._on_result_center_tab_changed)
        self.doc_tabs.results_center = self.bottom_drawer
        self.log_dock = self.bottom_drawer
        self.log_view = self.bottom_drawer.log_view
        center_layout.addWidget(self.bottom_drawer)

        if hasattr(self, "panels_menu"):
            self.panels_menu.addAction(self.bottom_drawer.toggleViewAction())

        self.main_splitter.addWidget(center_col)
        self.copilot_panel = CopilotPanel(parent=self.main_splitter)
        self.copilot_panel.closeRequested.connect(lambda: self.toggle_copilot_panel(False))
        self.copilot_panel.hide()
        self.main_splitter.addWidget(self.copilot_panel)

        self.inspector_panel = InspectorPanel(self.main_splitter)
        self.inspector_panel.set_details_widget(self.floating_inspector)
        self.inspector_panel.collapseRequested.connect(lambda: self.set_inspector_visible(False))
        self.inspector_panel.clearSelectionRequested.connect(self.clear_selection)
        self.floating_inspector.visibilityChanged.connect(self.inspector_panel.show_details)
        self.inspector_panel.sync_from_model(None)
        self.inspector_dock = self.inspector_panel
        self.main_splitter.addWidget(self.inspector_panel)

        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        self.main_splitter.setStretchFactor(3, 0)
        self.main_splitter.setSizes([288, 800, 0, 296])

        body_row.addWidget(self.main_splitter, stretch=1)

        self.inspector_collapsed_handle = QToolButton(central)
        self.inspector_collapsed_handle.setObjectName("inspectorCollapsedHandle")
        self.inspector_collapsed_handle.setFixedWidth(26)
        self.inspector_collapsed_handle.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding
        )
        self.inspector_collapsed_handle.setText("\n".join("检查器"))
        self.inspector_collapsed_handle.setToolTip("展开检查器 (Alt+3)")
        self.inspector_collapsed_handle.clicked.connect(lambda: self.set_inspector_visible(True))
        self.inspector_collapsed_handle.hide()
        body_row.addWidget(self.inspector_collapsed_handle)

        outer_layout.addLayout(body_row, stretch=1)

        self.setCentralWidget(central)

    def _on_result_center_tab_changed(self, index: int) -> None:
        """Lazily move the legacy central table into the bottom results tab."""
        if index != 1 or self.bottom_drawer.results_widget is not None:
            return
        if not hasattr(self, "results_table_panel"):
            return
        legacy_index = self.doc_tabs.tab_widget.indexOf(self.results_table_panel)
        if legacy_index < 0:
            self.bottom_drawer.set_results_widget(self.results_table_panel)
            return
        placeholder = QWidget(self.doc_tabs.tab_widget)
        placeholder_layout = QVBoxLayout(placeholder)
        placeholder_layout.setContentsMargins(12, 12, 12, 12)
        label = QLabel("结果表已移至底部结果中心。按 Alt+2 或从结果中心打开。", placeholder)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addWidget(label)
        self.doc_tabs.tab_widget.removeTab(legacy_index)
        self.doc_tabs.tab_widget.insertTab(legacy_index, placeholder, "结果数据表")
        self.doc_tabs.results_page = placeholder
        self.bottom_drawer.set_results_widget(self.results_table_panel)

    def _build_viewport_overlays(self, container: QWidget) -> None:
        self.viewport_hud = ViewportHudBar(container)
        self.mode_combo = self.viewport_hud.mode_combo
        self.color_by_combo = self.viewport_hud.color_by_combo
        self.visual_style_combo = self.viewport_hud.visual_style_combo
        self.case_combo = self.viewport_hud.case_combo
        self.component_label = self.viewport_hud.component_label
        self.component_combo = self.viewport_hud.component_combo
        self.scale_label = self.viewport_hud.scale_label
        self.auto_scale_check = self.viewport_hud.auto_scale_check
        self.scale_spin = self.viewport_hud.scale_spin
        self.modal_label = self.viewport_hud.modal_label
        self.mode_spin = self.viewport_hud.mode_spin
        self.modal_info_label = self.viewport_hud.modal_info_label
        self.bg_combo = self.viewport_hud.bg_combo
        self.bg_color_btn = self.viewport_hud.bg_color_btn

        self.mode_combo.currentIndexChanged.connect(self._on_mode_combo_changed)
        self.color_by_combo.currentIndexChanged.connect(self._on_color_by_combo_changed)
        self.visual_style_combo.currentIndexChanged.connect(self._on_visual_style_combo_changed)
        self.case_combo.currentIndexChanged.connect(self._on_case_combo_changed)
        self.component_combo.currentIndexChanged.connect(self._on_component_combo_changed)
        self.auto_scale_check.toggled.connect(self._on_scale_controls_changed)
        self.scale_spin.valueChanged.connect(self._on_scale_controls_changed)
        self.mode_spin.valueChanged.connect(self._on_modal_index_changed)
        self.bg_combo.currentIndexChanged.connect(self._on_bg_combo_changed)
        self.bg_color_btn.clicked.connect(self._on_pick_background_color)

        for key, preset in (
            ("iso", CameraPreset.ISO),
            ("top", CameraPreset.TOP),
            ("front", CameraPreset.FRONT),
            ("right", CameraPreset.RIGHT),
        ):
            btn = self.viewport_hud.camera_buttons[key]
            btn.clicked.connect(lambda _checked=False, p=preset: self.set_camera(p))

        for attr, _label in (*_TOGGLE_SPECS, *_ARCH_DISPLAY_TOGGLES):
            act = self.toggle_actions.get(attr)
            if act is not None:
                self.viewport_hud.display_menu.addAction(act)

        self.viewport_hud.storyQuickSelected.connect(self._on_hud_story_quick_selected)
        self.viewport_hud.elevationQuickSelected.connect(self._on_hud_elevation_quick_selected)
        self.viewport_hud.pickMaskChanged.connect(self.set_pick_mask)

        self.selection_filter_bar = SelectionFilterBar(container)
        self.selection_filter_bar.filterRoleRequested.connect(self._on_selection_filter_role)
        self.selection_filter_bar.filterSectionRequested.connect(self._on_selection_filter_section)
        self.selection_filter_bar.clearSelectionRequested.connect(self.clear_selection)

        self.floating_inspector = FloatingInspectorCard(container)
        self.inspector_dock = self.floating_inspector
        self.pick_labels = self.floating_inspector.pick_labels
        self.inspect_force_btn = self.floating_inspector.inspect_force_btn
        self.pmm_btn = self.floating_inspector.pmm_btn
        self.inspect_force_btn.clicked.connect(lambda: self.show_member_force_dialog())
        self.pmm_btn.clicked.connect(lambda: self.show_column_pmm_dialog())
        self.floating_inspector.handoff_quick_btn.clicked.connect(self._on_handoff_clicked)
        self.floating_inspector.abaqus_quick_btn.clicked.connect(self._on_run_abaqus_clicked)
        self.floating_inspector.closeRequested.connect(self.clear_selection)
        self.floating_inspector.visibilityChanged.connect(lambda _vis: self._reposition_overlays())

        self.floating_anim_bar = FloatingAnimBar(container)
        self.anim_bar = self.floating_anim_bar
        self.anim_play_btn = self.floating_anim_bar.anim_play_btn
        self.anim_slider = self.floating_anim_bar.anim_slider
        self.anim_speed_combo = self.floating_anim_bar.anim_speed_combo
        self.anim_frame_label = self.floating_anim_bar.anim_frame_label
        self.anim_slider.setRange(0, self._anim_frames - 1)
        self.anim_frame_label.setText(f"帧 0/{self._anim_frames}")
        self.anim_play_btn.clicked.connect(self._on_anim_toggle_clicked)
        self.anim_slider.valueChanged.connect(self._on_anim_slider_changed)

        self.view_cube = ViewCubeWidget(container)
        self.view_cube.faceClicked.connect(self.set_camera_face)
        self.view_cube.isoRequested.connect(lambda: self.set_camera(CameraPreset.ISO))
        self.view_cube.orbitDragged.connect(self._on_view_cube_orbit_dragged)
        self.view_cube.setVisible(bool(getattr(self._options, "show_orientation_widget", True)))
        self.anim_speed_combo.currentIndexChanged.connect(self._on_anim_speed_changed)

        self.hud_selection_chip = QLabel("", container)
        self.hud_selection_chip.setObjectName("hudSelectionChip")
        self.hud_selection_chip.hide()

        self.viewport_hud.reposition_in_host()
        self.floating_anim_bar.reposition_in_host()

    def _build_filter_dock(self) -> None:
        # Page 0: Pipeline + Model Tree
        p0 = QWidget(self.side_drawer_stack)
        p0_layout = QVBoxLayout(p0)
        p0_layout.setContentsMargins(0, 0, 0, 0)
        p0_layout.setSpacing(6)

        self.pipeline_panel = PipelineTreePanel(p0)
        self.pipeline_panel.pipelineActivated.connect(self._on_pipeline_activated)
        self.summary_labels = self.pipeline_panel.summary_labels
        p0_layout.addWidget(self.pipeline_panel)

        # Unified compact component & section filter bar directly above ModelTreePanel
        role_group = QGroupBox("构件显隐 / 过滤", p0)
        role_vbox = QVBoxLayout(role_group)
        role_vbox.setContentsMargins(6, 8, 6, 6)
        role_vbox.setSpacing(4)
        role_layout = QHBoxLayout()
        role_layout.setContentsMargins(0, 0, 0, 0)
        role_layout.setSpacing(4)
        for role_key, role_label in _ROLE_OPTIONS:
            chip = QPushButton(role_label, role_group)
            chip.setProperty("chip", True)
            chip.setCheckable(True)
            chip.setChecked(True)
            chip.setMinimumWidth(0)
            chip.toggled.connect(self._on_filter_widget_changed)
            self.role_checks[role_key] = chip
            role_layout.addWidget(chip, stretch=1)
        role_vbox.addLayout(role_layout)

        sec_row = QHBoxLayout()
        sec_row.setContentsMargins(0, 0, 0, 0)
        sec_row.setSpacing(4)
        self.section_combo = QComboBox(role_group)
        self.section_combo.setMinimumWidth(0)
        self.section_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.section_combo.setMinimumContentsLength(6)
        self.section_combo.addItem("全部截面 / All", "")
        self.section_combo.currentIndexChanged.connect(self._on_filter_widget_changed)
        self.reset_filter_btn = QPushButton("重置", role_group)
        self.reset_filter_btn.setMinimumWidth(0)
        self.reset_filter_btn.setToolTip("重置全部楼层、类型、截面与剖切过滤")
        self.reset_filter_btn.clicked.connect(self._on_reset_filter)
        sec_row.addWidget(self.section_combo, stretch=1)
        sec_row.addWidget(self.reset_filter_btn)
        role_vbox.addLayout(sec_row)
        p0_layout.addWidget(role_group)

        self.model_tree_panel = ModelTreePanel(p0)
        self.model_tree_panel.hiddenMembersChanged.connect(self._on_tree_hidden_changed)
        self.model_tree_panel.hiddenAreasChanged.connect(self._on_tree_hidden_areas_changed)
        self.model_tree_panel.isolateMembersRequested.connect(self._on_tree_isolate_requested)
        self.model_tree_panel.isolateObjectsRequested.connect(
            self._on_tree_isolate_objects_requested
        )
        self.model_tree_panel.selectMembersRequested.connect(self._on_tree_select_requested)
        self.model_tree_panel.selectObjectsRequested.connect(
            self._on_tree_select_objects_requested
        )
        self.model_tree_panel.replaceSectionRequested.connect(
            lambda *args: self._run_with_std_floor_sync(
                self._on_tree_replace_section_requested, *args
            )
        )
        self.model_tree_panel.assignLoadRequested.connect(self._on_tree_assign_load_requested)
        self.model_tree_panel.showAllRequested.connect(self._on_reset_filter)
        self.model_tree_panel.planViewRequested.connect(lambda name, z: self.set_plan_view(name, z))
        p0_layout.addWidget(self.model_tree_panel, stretch=1)
        self.side_drawer_stack.addWidget(p0)

        # Page 1: Floor Slice & Multi-Story Checklist
        filter_scroll = QScrollArea(self.side_drawer_stack)
        filter_scroll.setWidgetResizable(True)
        filter_panel = QWidget(filter_scroll)
        layout = QVBoxLayout(filter_panel)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(8)

        self.plan_elev_panel = PlanElevationPanel(filter_panel)
        self.plan_elev_panel.planRequested.connect(self.set_plan_view)
        self.plan_elev_panel.elevationRequested.connect(self.set_elevation_view)
        self.plan_elev_panel.reset3dRequested.connect(self.reset_3d_view)
        layout.addWidget(self.plan_elev_panel)

        self.story_group = QGroupBox("楼层过滤", filter_panel)
        story_layout = QVBoxLayout(self.story_group)
        self.story_list = QListWidget(self.story_group)
        self.story_list.setMinimumHeight(110)
        self.story_list.itemChanged.connect(self._on_filter_widget_changed)
        story_layout.addWidget(self.story_list)
        layout.addWidget(self.story_group)
        layout.addStretch(1)

        filter_scroll.setWidget(filter_panel)
        self.side_drawer_stack.addWidget(filter_scroll)

        # Pages 2, 3, 4: Detached single-layer pages from ManualOpsPanel
        self.workbench_panel = ManualOpsPanel(self)
        self.workbench_panel.hide()
        edit_page, clip_vtu_page, solve_page = self.workbench_panel.detach_pages_for_rail(
            self._on_workbench_tab_requested
        )
        self.side_drawer_stack.addWidget(edit_page)
        self.side_drawer_stack.addWidget(clip_vtu_page)
        self.side_drawer_stack.addWidget(solve_page)

        # Page 5: Colormap & Display Style
        self.side_drawer_stack.addWidget(self._build_cmap_tab())

        # Page 6: Architectural Scene Assets (3DM / GLB / OBJ / STL)
        self.scene_assets_panel = SceneAssetsPanel(self.side_drawer_stack)
        self.scene_assets_panel.importFileRequested.connect(self._on_import_scene_asset_dialog)
        self.scene_assets_panel.importRhinoRequested.connect(self._on_import_rhino_scene_dialog)
        self.scene_assets_panel.assetRemoved.connect(self._on_scene_asset_removed)
        self.scene_assets_panel.assetUpdated.connect(self._on_scene_asset_updated)
        self.scene_assets_panel.assetSelected.connect(self._on_scene_asset_selected_in_panel)
        self.scene_assets_panel.dragMoveToggled.connect(self.set_scene_drag_move_mode)
        self.scene_assets_panel.clearGeneratedRequested.connect(self.clear_generated_scene_assets)
        self.scene_assets_panel.overlayToggled.connect(self._on_scene_overlay_toggled)
        self.scene_assets_panel.openWalkthroughRequested.connect(self.show_walkthrough_tab)
        self.side_drawer_stack.addWidget(self.scene_assets_panel)

    def _build_inspector_dock(self) -> None:
        # Replaced by FloatingInspectorCard in the viewport & PipelineTreePanel summary card.
        pass

    def _build_log_dock(self) -> None:
        # Replaced by CollapsibleBottomDrawer mounted in _build_central_area.
        pass

    def _build_cmap_tab(self) -> QWidget:
        scroll = QScrollArea(self.side_drawer_stack)
        scroll.setWidgetResizable(True)
        container = QWidget(scroll)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(8)

        group = QGroupBox("色阶配置", container)
        form = QFormLayout(group)

        self.cmap_combo = QComboBox(group)
        for label, val in (
            ("自动 / Auto", ""),
            ("turbo", "turbo"),
            ("jet", "jet"),
            ("viridis", "viridis"),
            ("plasma", "plasma"),
            ("coolwarm", "coolwarm"),
            ("RdYlBu_r", "RdYlBu_r"),
            ("rainbow", "rainbow"),
            ("hot", "hot"),
        ):
            self.cmap_combo.addItem(label, val)
        self.cmap_combo.currentIndexChanged.connect(self._on_cmap_controls_changed)
        form.addRow("配色方案:", self.cmap_combo)

        self.cmap_reverse_check = QCheckBox("反转色阶", group)
        self.cmap_reverse_check.toggled.connect(self._on_cmap_controls_changed)
        form.addRow("", self.cmap_reverse_check)

        n_row = QWidget(group)
        n_layout = QHBoxLayout(n_row)
        n_layout.setContentsMargins(0, 0, 0, 0)
        n_layout.setSpacing(6)
        self.n_colors_spin = QSpinBox(n_row)
        self.n_colors_spin.setRange(2, 256)
        self.n_colors_spin.setValue(int(self._options.n_colors))
        self.n_colors_spin.valueChanged.connect(self._on_cmap_controls_changed)
        n_layout.addWidget(self.n_colors_spin, stretch=1)
        self.discrete_12_btn = QPushButton("离散12", n_row)
        self.discrete_12_btn.clicked.connect(lambda: self.n_colors_spin.setValue(12))
        n_layout.addWidget(self.discrete_12_btn)
        form.addRow("色阶数:", n_row)

        self.clim_lock_check = QCheckBox("锁定范围", group)
        self.clim_lock_check.toggled.connect(self._on_cmap_controls_changed)
        form.addRow("", self.clim_lock_check)

        self.clim_min_spin = QDoubleSpinBox(group)
        self.clim_min_spin.setRange(-1e9, 1e9)
        self.clim_min_spin.setDecimals(4)
        self.clim_min_spin.setValue(float(self._options.clim_min))
        self.clim_min_spin.valueChanged.connect(self._on_cmap_controls_changed)
        form.addRow("最小值:", self.clim_min_spin)

        self.clim_max_spin = QDoubleSpinBox(group)
        self.clim_max_spin.setRange(-1e9, 1e9)
        self.clim_max_spin.setDecimals(4)
        self.clim_max_spin.setValue(float(self._options.clim_max))
        self.clim_max_spin.valueChanged.connect(self._on_cmap_controls_changed)
        form.addRow("最大值:", self.clim_max_spin)

        self.clim_from_scene_btn = QPushButton("取当前范围", group)
        self.clim_from_scene_btn.clicked.connect(self._on_fill_clim_from_scene)
        form.addRow("", self.clim_from_scene_btn)

        layout.addWidget(group)

        toggles_group = QGroupBox("显示项开关", container)
        toggles_layout = QVBoxLayout(toggles_group)
        toggles_layout.setSpacing(4)
        for attr, label in _TOGGLE_SPECS:
            act = self.toggle_actions.get(attr)
            if act is None:
                continue
            cb = QCheckBox(label, toggles_group)
            cb.setChecked(act.isChecked())
            cb.toggled.connect(lambda checked, a=attr: self._on_style_toggle_checked(a, checked))
            act.toggled.connect(cb.setChecked)
            toggles_layout.addWidget(cb)
        layout.addWidget(toggles_group)
        layout.addStretch(1)
        scroll.setWidget(container)
        return scroll

    def _on_style_toggle_checked(self, attr: str, checked: bool) -> None:
        act = self.toggle_actions.get(attr)
        if act is not None and act.isChecked() != checked:
            act.setChecked(checked)

    def _open_rail_page(self, page_key: str, *, drawer_open: bool = True) -> None:
        if page_key not in _RAIL_PAGE_ORDER:
            return
        idx = _RAIL_PAGE_ORDER.index(page_key)
        self.side_drawer_stack.setCurrentIndex(idx)
        self.side_drawer.setVisible(drawer_open)
        if hasattr(self, "side_collapsed_handle"):
            self.side_collapsed_handle.setVisible(not drawer_open)
            self.side_collapsed_handle.setText("\n".join("模型树" if page_key == "pipeline" else "展开"))
        self.activity_rail.set_active_page(page_key, drawer_open)
        if hasattr(self, "header_bar") and hasattr(self.header_bar, "tree_toggle_btn"):
            with QSignalBlocker(self.header_bar.tree_toggle_btn):
                self.header_bar.tree_toggle_btn.setChecked(bool(drawer_open))
        if drawer_open:
            sizes = self.main_splitter.sizes()
            if sizes and sizes[0] < 220:
                total = max(sum(sizes), 900)
                self.main_splitter.setSizes([288, max(360, total - 288 - sum(sizes[2:])), *sizes[2:]])
        if hasattr(self, "workbench_panel") and hasattr(self.workbench_panel.tabs, "sync_index"):
            if idx in (2, 3, 4):
                self.workbench_panel.tabs.sync_index(idx - 2)

    def toggle_side_drawer(self) -> bool:
        """Toggle the 288px drawer and its 26px vertical restore handle."""
        target = self.side_drawer.isHidden()
        self._open_rail_page(self.activity_rail.active_page(), drawer_open=target)
        return target

    def set_inspector_visible(self, visible: bool) -> bool:
        """Show or collapse the persistent right inspector."""
        target = bool(visible)
        if hasattr(self, "inspector_panel"):
            self.inspector_panel.setVisible(target)
        if target and hasattr(self, "main_splitter") and self.main_splitter.count() >= 4:
            sizes = list(self.main_splitter.sizes())
            if sizes[3] < 220:
                total = max(sum(sizes), 900)
                left_w = max(0, int(sizes[0]))
                copilot_w = max(0, int(sizes[2]))
                center_w = max(360, total - left_w - copilot_w - 296)
                self.main_splitter.setSizes([left_w, center_w, copilot_w, 296])
        if hasattr(self, "inspector_collapsed_handle"):
            in_clean = (
                getattr(self, "_active_workspace", None) == WorkspacePreset.VIEWPORT_ONLY
            )
            self.inspector_collapsed_handle.setVisible((not target) and (not in_clean))
        if hasattr(self, "header_bar") and hasattr(self.header_bar, "inspector_toggle_btn"):
            with QSignalBlocker(self.header_bar.inspector_toggle_btn):
                self.header_bar.inspector_toggle_btn.setChecked(target)
        return target

    def toggle_inspector(self) -> bool:
        panel = getattr(self, "inspector_panel", None)
        return self.set_inspector_visible(panel.isHidden() if panel is not None else False)

    def _on_rail_page_toggled(self, page_key: str, drawer_open: bool) -> None:
        self._open_rail_page(page_key, drawer_open=drawer_open)

    def _on_workbench_tab_requested(self, wb_index: int) -> None:
        key_map = {0: "edit", 1: "vtu", 2: "solve"}
        key = key_map.get(int(wb_index))
        if key:
            self._open_rail_page(key, drawer_open=True)

    def _on_pipeline_activated(self, node_key: str) -> None:
        if node_key == "global_model":
            self.doc_tabs.show_global_tab()
        elif node_key == "etabs_results":
            self.doc_tabs.show_global_tab()
            if self._model is not None and self._model.results is not None:
                self.set_mode(self._options.mode.DEFORMED)
        elif node_key == "plan_cut":
            self._open_rail_page("filter", drawer_open=True)
        elif node_key == "abaqus_vtu":
            self._open_rail_page("vtu", drawer_open=True)
            if self._vtu_active_path is not None:
                self.doc_tabs.show_vtu_tab()
        elif node_key == "code_check":
            self._open_rail_page("solve", drawer_open=True)

    def _ensure_layout2d_edit_session(self) -> Any:
        if self.edit_session is not None:
            return self.edit_session
        from structai.viewer.editor import ModelEditSession
        from structai.viewer.layout2d import make_blank_usm_model

        blank = self._model if self._model is not None else make_blank_usm_model()
        self.edit_session = ModelEditSession(blank)
        self._model = self.edit_session.model
        return self.edit_session

    def _on_layout2d_model_mutated(self, note: str) -> None:
        self._sync_after_model_edit(note)

    def _on_layout2d_selection_committed(self, items: list[Any]) -> None:
        cleaned = [(str(t), str(oid)) for t, oid in items if oid]
        self._selected_objects = list(cleaned)
        self._selected_object = cleaned[-1] if cleaned else None
        if hasattr(self, "_update_selection_badge"):
            self._update_selection_badge()
        if hasattr(self, "results_table_panel"):
            mids = [oid for otype, oid in cleaned if otype == "member"]
            self.results_table_panel.select_members(mids)
        if cleaned and hasattr(self, "_render_focus_highlight"):
            last_type, last_id = cleaned[-1]
            self._render_focus_highlight(last_type, last_id, move_camera=False)
        elif hasattr(self, "refresh_scene"):
            self.refresh_scene(reset_camera=False)

    def _is_layout2d_editing_linked_std_floor(self) -> bool:
        if not hasattr(self, "layout2d_panel") or self.edit_session is None:
            return False
        plane = getattr(self.layout2d_panel, "_active_plane", None)
        if plane is None or plane.story_no is None or len(plane.linked_story_names) <= 1:
            return False
        if hasattr(self, "doc_tabs"):
            return (
                self.doc_tabs.is_layout2d_tab_active()
                or self.doc_tabs.is_layout2d_split_active()
            )
        return True

    def _sync_active_layout2d_std_floor(self) -> int:
        if getattr(self, "_syncing_std_floor", False) or self.edit_session is None:
            return 0
        if not hasattr(self, "layout2d_panel"):
            return 0
        plane = getattr(self.layout2d_panel, "_active_plane", None)
        if plane is None or plane.story_no is None or len(plane.linked_story_names) <= 1:
            return 0
        from structai.viewer.layout2d.story_ops import sync_standard_floor

        self._syncing_std_floor = True
        try:
            synced = sync_standard_floor(
                self.edit_session,
                int(plane.story_no),
                coalesce_with_last_edit=True,
            )
            if synced > 0:
                self._sync_after_model_edit(
                    f"已同步当前标准层修改至其余 {synced} 个自然层"
                )
            return synced
        finally:
            self._syncing_std_floor = False

    def _run_with_std_floor_sync(
        self,
        fn: Any,
        *args: Any,
        force_if_linked: bool = False,
    ) -> Any:
        should_check = force_if_linked or self._is_layout2d_editing_linked_std_floor()
        sess = getattr(self, "edit_session", None)
        prev_len = len(sess.undo_stack) if sess is not None else 0
        prev_top = sess.undo_stack[-1] if (sess is not None and sess.undo_stack) else None
        res = fn(*args)
        if should_check and sess is not None and not getattr(self, "_syncing_std_floor", False):
            mutated = len(sess.undo_stack) != prev_len or (
                bool(sess.undo_stack) and sess.undo_stack[-1] is not prev_top
            )
            if mutated:
                self._sync_active_layout2d_std_floor()
        return res

    def _on_layout2d_delete_requested(self) -> None:
        aids = self._selected_area_ids()
        mids = self._selected_member_ids()
        nids = self._selected_node_ids()
        deleted_any = False
        if aids:
            if self.delete_selected_areas(area_ids=aids):
                deleted_any = True
                self._sync_active_layout2d_std_floor()
        if mids:
            if self.delete_selected_members(member_ids=mids):
                deleted_any = True
                self._sync_active_layout2d_std_floor()
        if not deleted_any and nids:
            if self.delete_selected_nodes(node_ids=nids):
                deleted_any = True
                self._sync_active_layout2d_std_floor()
        if deleted_any and hasattr(self, "layout2d_panel"):
            self.layout2d_panel.set_selected_items([])

    def _on_layout2d_split_toggled(self, enabled: bool) -> None:
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.set_layout2d_split(enabled)
        if hasattr(self, "viewport_hud"):
            self.viewport_hud.reposition_in_host()
        if hasattr(self, "_reposition_overlays"):
            self._reposition_overlays()

    def _on_document_tab_changed(self, _index: int) -> None:
        self._reposition_overlays()
        if hasattr(self, "doc_tabs") and self.doc_tabs.is_walkthrough_tab_active():
            wt = getattr(self, "walkthrough_widget", None)
            if wt is not None:
                base_dir = self._scene_assets_base_dir()
                if self._model is not None and (
                    wt._model is not self._model
                    or wt._case_name != self._options.case_name
                    or wt._base_dir != base_dir
                ):
                    wt.set_model(
                        self._model,
                        case_name=self._options.case_name,
                        base_dir=base_dir,
                    )
                wt.ensure_loaded()

    def _on_vtu_split_toggled(self, enabled: bool) -> None:
        if hasattr(self, "viewport_hud"):
            self.viewport_hud.reposition_in_host()
        self._reposition_overlays()
        if enabled and self._vtu_active_path is not None and self._vtu_active_path.is_file():
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(self._vtu_active_path, scalar=scalar, reset_camera=False, switch_tab=False)

    def _on_back_to_global_requested(self) -> None:
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.set_global_vtu_split(False)
            self.doc_tabs.show_global_tab()

    def _on_doc_vtu_cut_quick_toggled(self, checked: bool) -> None:
        if self._updating_controls:
            return
        self.workbench_panel.vtu_cut_enable_check.setChecked(checked)

    def _on_doc_vtu_scalar_changed(self) -> None:
        if self._updating_controls:
            return
        data = self.doc_tabs.vtu_scalar_combo.currentData()
        idx = self.workbench_panel.vtu_scalar_combo.findData(data)
        if idx >= 0 and self.workbench_panel.vtu_scalar_combo.currentIndex() != idx:
            self.workbench_panel.vtu_scalar_combo.setCurrentIndex(idx)

    def _wire_workbench_signals(self) -> None:
        wp = self.workbench_panel
        wp.locate_btn.clicked.connect(self._on_locate_clicked)
        wp.search_edit.returnPressed.connect(self._on_locate_clicked)
        wp.isolate_btn.clicked.connect(self.isolate_selected)
        wp.hide_btn.clicked.connect(self.hide_selected)
        wp.show_all_btn.clicked.connect(self.show_all_objects)
        wp.clear_sel_btn.clicked.connect(self.clear_selection)

        wp.apply_section_btn.clicked.connect(
            lambda _c=False: self._run_with_std_floor_sync(self._on_apply_section_clicked)
        )
        wp.apply_alignment_btn.clicked.connect(
            lambda _c=False: self._run_with_std_floor_sync(self._on_apply_alignment_clicked)
        )
        wp.add_section_btn.clicked.connect(self._on_add_section_clicked)
        wp.apply_restraint_btn.clicked.connect(
            lambda _c=False: self._run_with_std_floor_sync(self._on_apply_restraint_clicked)
        )
        wp.apply_release_btn.clicked.connect(
            lambda _c=False: self._run_with_std_floor_sync(self._on_apply_release_clicked)
        )
        wp.apply_load_btn.clicked.connect(
            lambda _c=False: self._run_with_std_floor_sync(self._on_apply_load_clicked)
        )
        wp.clear_load_btn.clicked.connect(
            lambda _c=False: self._run_with_std_floor_sync(self._on_clear_load_clicked)
        )

        wp.move_node_btn.clicked.connect(
            lambda _c=False: self._run_with_std_floor_sync(self._on_move_node_clicked)
        )
        wp.add_node_btn.clicked.connect(
            lambda _c=False: self._run_with_std_floor_sync(self._on_add_node_clicked)
        )
        wp.delete_node_btn.clicked.connect(
            lambda _c=False: self._run_with_std_floor_sync(self._on_delete_node_clicked)
        )
        wp.add_member_btn.clicked.connect(
            lambda _c=False: self._run_with_std_floor_sync(self._on_add_member_clicked)
        )
        wp.pick_connect_btn.toggled.connect(self._on_pick_connect_toggled)
        wp.split_member_btn.clicked.connect(
            lambda _c=False: self._run_with_std_floor_sync(self._on_split_member_clicked)
        )
        wp.delete_member_btn.clicked.connect(
            lambda _c=False: self._run_with_std_floor_sync(self._on_delete_member_clicked)
        )

        wp.undo_btn.clicked.connect(self.undo_edit)
        wp.redo_btn.clicked.connect(self.redo_edit)
        wp.validate_btn.clicked.connect(self._on_validate_clicked)
        wp.save_usm_btn.clicked.connect(self._on_save_usm_action)

        wp.clip_enable_check.toggled.connect(self._on_clip_controls_changed)
        wp.reset_clip_btn.clicked.connect(self._on_reset_clip_clicked)
        for sp in wp.clip_spins.values():
            sp.valueChanged.connect(self._on_clip_controls_changed)

        wp.line_width_spin.valueChanged.connect(self._on_style_controls_changed)
        wp.area_opacity_slider.valueChanged.connect(self._on_style_controls_changed)
        wp.show_all_labels_check.toggled.connect(self._on_style_controls_changed)
        wp.label_font_size_spin.valueChanged.connect(self._on_style_controls_changed)
        wp.label_font_family_combo.currentIndexChanged.connect(self._on_style_controls_changed)
        wp.export_scale_combo.currentIndexChanged.connect(self._on_style_controls_changed)

        wp.load_vtu_btn.clicked.connect(self._on_open_vtu_dialog)
        wp.exit_vtu_btn.clicked.connect(self.exit_vtu_mode)
        wp.vtu_scalar_combo.currentIndexChanged.connect(self._on_vtu_scalar_changed)
        wp.vtu_cut_enable_check.toggled.connect(self._on_vtu_cut_changed)
        wp.vtu_cut_invert_check.toggled.connect(self._on_vtu_cut_changed)
        wp.vtu_deform_check.toggled.connect(self._on_vtu_cut_changed)
        wp.vtu_cut_axis_combo.currentIndexChanged.connect(self._on_vtu_cut_changed)
        wp.vtu_cut_slider.valueChanged.connect(self._on_vtu_cut_changed)
        wp.vtu_export_cuts_btn.clicked.connect(self._on_export_vtu_cuts_clicked)

        wp.browse_project_dir_btn.clicked.connect(self._on_select_project_dir_dialog)
        wp.open_project_dir_btn.clicked.connect(self._on_open_project_dir)
        wp.etabs_solve_btn.clicked.connect(self._on_run_etabs_clicked)
        wp.yjk_solve_btn.clicked.connect(self._on_run_yjk_clicked)
        wp.yjk_params_btn.clicked.connect(self._on_yjk_params_dialog)
        wp.yjk_export_btn.clicked.connect(self._on_export_yjk_dialog)
        wp.handoff_btn.clicked.connect(self._on_handoff_clicked)
        wp.abaqus_run_btn.clicked.connect(self._on_run_abaqus_clicked)
        wp.code_check_btn.clicked.connect(self.run_code_check_interactive)
        wp.report_btn.clicked.connect(self._on_build_report_clicked)
        wp.code_row_selected.connect(lambda mid: self.focus_object("member", mid))


__all__ = ["DocksPanelsMixin", "_RAIL_PAGE_ORDER"]
