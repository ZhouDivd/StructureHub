"""Modern B+C Fusion workbench shell construction mixin for StructAIViewerWindow."""

from __future__ import annotations

from typing import Any

import pyvista as pv
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QAction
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
    QMenu,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.chrome_widgets import (
    ActivityRail,
    CollapsibleBottomDrawer,
    WorkflowHeaderBar,
)
from structai.viewer.copilot.panel import CopilotPanel
from structai.viewer.document_tabs import DocumentViewportTabs
from structai.viewer.layout_manager import WORKSPACE_LABELS, WorkspacePreset
from structai.viewer.multi_viewport import MultiViewportGrid
from structai.viewer.panels_p2 import ModelTreePanel, PlanElevationPanel, ResultsTablePanel
from structai.viewer.pipeline_panel import PipelineTreePanel
from structai.viewer.state import CameraPreset
from structai.viewer.themes import (
    _ROLE_OPTIONS,
    _TOGGLE_SPECS,
)
from structai.viewer.viewport_hud import (
    FloatingAnimBar,
    FloatingInspectorCard,
    SelectionFilterBar,
    ViewportHudBar,
)
from structai.viewer.workbench import ManualOpsPanel

_RAIL_PAGE_ORDER: tuple[str, ...] = ("pipeline", "filter", "edit", "vtu", "solve", "style")
_ARCH_DISPLAY_TOGGLES: tuple[tuple[str, str], ...] = (
    ("enable_ssao", "环境光遮蔽 (SSAO)"),
    ("show_member_edges", "显示构件轮廓线"),
    ("extrude_areas", "楼板/墙实体厚度"),
)


class MenusDocksMixin:
    """UI construction mixin assembling WorkflowHeaderBar, ActivityRail, DocumentTabs, and Viewport HUDs."""

    def _build_menus_and_toolbar(self) -> None:
        self.menuBar().hide()
        self.header_bar = WorkflowHeaderBar(self)

        self.main_menu = QMenu(self)
        file_menu = self.main_menu.addMenu("文件 / File")
        edit_menu = self.main_menu.addMenu("编辑 / Edit")
        view_menu = self.main_menu.addMenu("视图 / View")
        options_menu = self.main_menu.addMenu("选项 / Options")
        export_menu = self.main_menu.addMenu("导出 / Export")

        self.action_new = QAction("新建模型 / New USM", self)
        self.action_new.setShortcut("Ctrl+N")
        self.action_new.triggered.connect(self._on_new_model_action)
        file_menu.addAction(self.action_new)
        self.addAction(self.action_new)

        self.action_open = QAction("打开 USM", self)
        self.action_open.setShortcut("Ctrl+O")
        self.action_open.triggered.connect(self._on_open_dialog)
        file_menu.addAction(self.action_open)
        self.addAction(self.action_open)

        self.action_import_yjk = QAction("导入 YJK 模型/结果 (.ydb)...", self)
        self.action_import_yjk.triggered.connect(self._on_import_yjk_ydb_dialog)
        file_menu.addAction(self.action_import_yjk)

        self.action_save_usm = QAction("保存 USM", self)
        self.action_save_usm.setShortcut("Ctrl+S")
        self.action_save_usm.triggered.connect(self._on_save_usm_action)
        file_menu.addAction(self.action_save_usm)
        self.addAction(self.action_save_usm)

        self.action_save_as = QAction("另存为 USM...", self)
        self.action_save_as.triggered.connect(self._on_save_as_dialog)
        file_menu.addAction(self.action_save_as)

        self.action_set_project_dir = QAction("设置工程输出目录...", self)
        self.action_set_project_dir.triggered.connect(self._on_select_project_dir_dialog)
        file_menu.addAction(self.action_set_project_dir)

        file_menu.addSeparator()
        self.action_open_vtu = QAction("打开 Abaqus VTU...", self)
        self.action_open_vtu.triggered.connect(self._on_open_vtu_dialog)
        file_menu.addAction(self.action_open_vtu)

        file_menu.addSeparator()
        self.action_save_session = QAction("保存工作台会话...", self)
        self.action_save_session.setShortcut("Ctrl+Shift+S")
        self.action_save_session.triggered.connect(self._on_save_session_dialog)
        file_menu.addAction(self.action_save_session)
        self.addAction(self.action_save_session)

        self.action_load_session = QAction("加载工作台会话...", self)
        self.action_load_session.setShortcut("Ctrl+Shift+O")
        self.action_load_session.triggered.connect(self._on_load_session_dialog)
        file_menu.addAction(self.action_load_session)
        self.addAction(self.action_load_session)

        file_menu.addSeparator()
        self.recent_menu = file_menu.addMenu("最近打开 / Recent Files")
        self._rebuild_recent_menu()

        self.action_undo = QAction("撤销", self)
        self.action_undo.setShortcut("Ctrl+Z")
        self.action_undo.triggered.connect(self.undo_edit)
        edit_menu.addAction(self.action_undo)
        self.addAction(self.action_undo)

        self.action_redo = QAction("重做", self)
        self.action_redo.setShortcut("Ctrl+Y")
        self.action_redo.triggered.connect(self.redo_edit)
        edit_menu.addAction(self.action_redo)
        self.addAction(self.action_redo)

        self.action_screenshot = QAction("导出截图", self)
        self.action_screenshot.setShortcut("Ctrl+Shift+P")
        self.action_screenshot.triggered.connect(self._on_export_screenshot_dialog)
        export_menu.addAction(self.action_screenshot)
        self.addAction(self.action_screenshot)

        self.action_multiview = QAction("导出四视图", self)
        self.action_multiview.triggered.connect(self._on_export_multiview_dialog)
        export_menu.addAction(self.action_multiview)

        self.action_animate = QAction("导出动画", self)
        self.action_animate.triggered.connect(self._on_export_animation_dialog)
        export_menu.addAction(self.action_animate)

        export_menu.addSeparator()

        self.action_yjk_params = QAction("YJK 前处理参数...", self)
        self.action_yjk_params.triggered.connect(self._on_yjk_params_dialog)
        export_menu.addAction(self.action_yjk_params)

        self.action_export_yjk = QAction("导出 YJK 模型 (.ydb)...", self)
        self.action_export_yjk.triggered.connect(self._on_export_yjk_dialog)
        export_menu.addAction(self.action_export_yjk)

        self.action_export_etabs = QAction("导出 ETABS 模型 (.edb)...", self)
        self.action_export_etabs.triggered.connect(self._on_export_etabs_dialog)
        export_menu.addAction(self.action_export_etabs)

        st = self.style()
        self.action_open.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self.action_import_yjk.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self.action_save_usm.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.action_open_vtu.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon))
        self.action_save_session.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.action_load_session.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self.action_undo.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_ArrowBack))
        self.action_redo.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_ArrowForward))
        self.action_screenshot.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DesktopIcon))
        self.action_multiview.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView))
        self.action_animate.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.action_export_yjk.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.action_export_etabs.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))

        for preset in (CameraPreset.ISO, CameraPreset.TOP, CameraPreset.FRONT, CameraPreset.RIGHT):
            act = QAction(preset.value.upper(), self)
            act.triggered.connect(lambda _checked=False, p=preset: self.set_camera(p))
            self.camera_actions[preset] = act
            view_menu.addAction(act)

        view_menu.addSeparator()

        for attr, label in (*_TOGGLE_SPECS, *_ARCH_DISPLAY_TOGGLES):
            act = QAction(label, self)
            act.setCheckable(True)
            act.setChecked(bool(getattr(self._options, attr)))
            act.toggled.connect(lambda checked, k=attr: self._on_toggle_option(k, checked))
            self.toggle_actions[attr] = act
            view_menu.addAction(act)

        view_menu.addSeparator()
        self.view_menu = view_menu
        self.workspace_menu = view_menu.addMenu("工作区布局 / Workspace")
        for preset, label in WORKSPACE_LABELS:
            act = QAction(label, self)
            act.setCheckable(True)
            act.triggered.connect(lambda _checked=False, p=preset: self.set_workspace(p))
            self.workspace_actions[preset] = act
            self.workspace_menu.addAction(act)
        self.workspace_menu.addSeparator()
        self.action_reset_layout = QAction("重置默认布局 / Reset Layout", self)
        self.action_reset_layout.triggered.connect(self.reset_layout)
        self.workspace_menu.addAction(self.action_reset_layout)
        self.panels_menu = view_menu.addMenu("面板 / Panels")

        view_menu.addSeparator()
        self.action_bg_color = QAction("图形颜色 / 背景颜色...", self)
        self.action_bg_color.triggered.connect(self._on_pick_background_color)
        view_menu.addAction(self.action_bg_color)

        self.action_graphics_prefs = QAction("图形首选项(P)...", self)
        self.action_graphics_prefs.setShortcut("Ctrl+,")
        self.action_graphics_prefs.triggered.connect(self.show_graphics_preferences_dialog)
        self.addAction(self.action_graphics_prefs)
        options_menu.addAction(self.action_graphics_prefs)
        options_menu.addAction(self.action_bg_color)
        options_menu.addSeparator()
        self.action_reset_prefs = QAction("恢复默认设置(R)", self)
        self.action_reset_prefs.triggered.connect(self._on_reset_graphics_defaults)
        options_menu.addAction(self.action_reset_prefs)

        # Attach folded menus & export popup to header bar
        self.header_bar.menu_btn.setMenu(self.main_menu)
        export_popup = QMenu(self)
        for act in (
            self.action_screenshot,
            self.action_multiview,
            self.action_animate,
        ):
            export_popup.addAction(act)
        export_popup.addSeparator()
        export_popup.addAction(self.action_yjk_params)
        export_popup.addAction(self.action_export_yjk)
        export_popup.addAction(self.action_export_etabs)
        self.header_bar.export_menu_btn.setMenu(export_popup)

        self.header_bar.new_btn.clicked.connect(self.action_new.trigger)
        self.header_bar.open_btn.clicked.connect(self.action_open.trigger)
        self.header_bar.save_btn.clicked.connect(self.action_save_usm.trigger)
        self.header_bar.undo_btn.clicked.connect(self.action_undo.trigger)
        self.header_bar.redo_btn.clicked.connect(self.action_redo.trigger)
        self.header_bar.workflowSelected.connect(self._on_header_workflow_selected)
        self.header_bar.theme_toggle_btn.clicked.connect(self._on_quick_theme_toggle)

        self.action_toggle_copilot = QAction("AI Copilot", self)
        self.action_toggle_copilot.setCheckable(True)
        self.action_toggle_copilot.setShortcut("Ctrl+L")
        self.action_toggle_copilot.toggled.connect(self.toggle_copilot_panel)
        self.addAction(self.action_toggle_copilot)
        self.panels_menu.addAction(self.action_toggle_copilot)

        self.split_combo = self.header_bar.split_combo
        self.split_combo.currentIndexChanged.connect(self._on_split_combo_changed)

        # Compatibility hidden combo synced with header workflow pills & workspace_actions
        self.workspace_combo = QComboBox(self)
        for preset, label in WORKSPACE_LABELS:
            self.workspace_combo.addItem(label, preset.value)
        self.workspace_combo.currentIndexChanged.connect(self._on_workspace_combo_changed)
        self.workspace_combo.hide()

    def _build_central_area(self) -> None:
        central = QWidget(self)
        outer_layout = QVBoxLayout(central)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        outer_layout.addWidget(self.header_bar)

        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)

        self.activity_rail = ActivityRail(central)
        self.activity_rail.pageToggled.connect(self._on_rail_page_toggled)
        self.activity_rail.copilotToggled.connect(self.toggle_copilot_panel)
        self.activity_rail.preferencesRequested.connect(self.show_graphics_preferences_dialog)
        body_row.addWidget(self.activity_rail)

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

        self.doc_tabs = DocumentViewportTabs(
            global_widget=self.viewport_stack,
            results_table_widget=self.results_table_panel,
            layout2d_widget=self.layout2d_panel,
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

        self.bottom_drawer = CollapsibleBottomDrawer(center_col)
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

        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        self.main_splitter.setSizes([296, 1096, 0])

        body_row.addWidget(self.main_splitter, stretch=1)
        outer_layout.addLayout(body_row, stretch=1)

        self.setCentralWidget(central)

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
        self.anim_speed_combo.currentIndexChanged.connect(self._on_anim_speed_changed)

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
            self._on_tree_replace_section_requested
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
        self.activity_rail.set_active_page(page_key, drawer_open)
        if hasattr(self, "workbench_panel") and hasattr(self.workbench_panel.tabs, "sync_index"):
            if idx in (2, 3, 4):
                self.workbench_panel.tabs.sync_index(idx - 2)

    def _on_rail_page_toggled(self, page_key: str, drawer_open: bool) -> None:
        self._open_rail_page(page_key, drawer_open=drawer_open)

    def _on_workbench_tab_requested(self, wb_index: int) -> None:
        key_map = {0: "edit", 1: "vtu", 2: "solve"}
        key = key_map.get(int(wb_index))
        if key:
            self._open_rail_page(key, drawer_open=True)

    def _on_header_workflow_selected(self, key: str) -> None:
        if key == "modeling":
            self.set_workspace(WorkspacePreset.MODELING)
            if hasattr(self, "doc_tabs"):
                self.doc_tabs.show_layout2d_tab()
        elif key == "analysis":
            self.set_workspace(WorkspacePreset.ANALYSIS)
        elif key == "results":
            self.set_workspace(WorkspacePreset.ANALYSIS)
            self._open_rail_page("style", drawer_open=True)
            if (
                self._model is not None
                and self._model.results is not None
                and self._options.mode == self._options.mode.MODEL
            ):
                self.set_mode(self._options.mode.UTILIZATION)
        elif key == "detail":
            self.set_workspace(WorkspacePreset.DETAIL)
        elif key == "code":
            self._open_rail_page("solve", drawer_open=True)
            if self._model is not None and self._last_code_report is None:
                self.run_code_check_interactive()

    def _on_quick_theme_toggle(self) -> None:
        from structai.viewer.state import is_light_background

        is_light = is_light_background(self._options.background_color)
        self.set_background_color("#11161f" if is_light else "#ffffff")

    def toggle_copilot_panel(self, visible: bool | None = None) -> bool:
        """Show, hide, or toggle the right-hand AI Copilot panel cleanly."""
        panel = getattr(self, "copilot_panel", None)
        if panel is None:
            return False
        target = (not panel.isVisible()) if visible is None else bool(visible)
        panel.setVisible(target)

        if hasattr(self, "activity_rail") and hasattr(self.activity_rail, "copilot_btn"):
            with QSignalBlocker(self.activity_rail.copilot_btn):
                self.activity_rail.copilot_btn.setChecked(target)
        if hasattr(self, "action_toggle_copilot"):
            with QSignalBlocker(self.action_toggle_copilot):
                self.action_toggle_copilot.setChecked(target)

        if hasattr(self, "main_splitter") and self.main_splitter.count() == 3:
            sizes = list(self.main_splitter.sizes())
            left_w = max(0, int(sizes[0]))
            total_w = max(sum(sizes), self.width() - 48, 860)
            if target:
                panel_w = max(320, min(420, int(sizes[2]) if sizes[2] >= 260 else 360))
                center_w = max(380, total_w - left_w - panel_w)
                self.main_splitter.setSizes([left_w, center_w, panel_w])
            else:
                center_w = max(480, total_w - left_w)
                self.main_splitter.setSizes([left_w, center_w, 0])

        if target and getattr(self, "_copilot_controller", None) is not None:
            self._copilot_controller.get_context_snapshot()
        return target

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

    def _on_layout2d_delete_requested(self) -> None:
        aids = self._selected_area_ids()
        mids = self._selected_member_ids()
        nids = self._selected_node_ids()
        deleted_any = False
        if aids:
            deleted_any = bool(self.delete_selected_areas(area_ids=aids)) or deleted_any
        if mids:
            deleted_any = bool(self.delete_selected_members(member_ids=mids)) or deleted_any
        if not deleted_any and nids:
            deleted_any = bool(self.delete_selected_nodes(node_ids=nids))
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

        wp.apply_section_btn.clicked.connect(self._on_apply_section_clicked)
        wp.apply_alignment_btn.clicked.connect(self._on_apply_alignment_clicked)
        wp.add_section_btn.clicked.connect(self._on_add_section_clicked)
        wp.apply_restraint_btn.clicked.connect(self._on_apply_restraint_clicked)
        wp.apply_release_btn.clicked.connect(self._on_apply_release_clicked)
        wp.apply_load_btn.clicked.connect(self._on_apply_load_clicked)
        wp.clear_load_btn.clicked.connect(self._on_clear_load_clicked)

        wp.move_node_btn.clicked.connect(self._on_move_node_clicked)
        wp.add_node_btn.clicked.connect(self._on_add_node_clicked)
        wp.delete_node_btn.clicked.connect(self._on_delete_node_clicked)
        wp.add_member_btn.clicked.connect(self._on_add_member_clicked)
        wp.pick_connect_btn.toggled.connect(self._on_pick_connect_toggled)
        wp.split_member_btn.clicked.connect(self._on_split_member_clicked)
        wp.delete_member_btn.clicked.connect(self._on_delete_member_clicked)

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


__all__ = ["MenusDocksMixin"]
