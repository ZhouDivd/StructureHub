"""Menus, toolbar, central viewport layout, and dock construction mixin for StructAIViewerWindow."""

from __future__ import annotations

from typing import Any

import pyvista as pv
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.multi_viewport import MultiViewportGrid
from structai.viewer.panels_p2 import ModelTreePanel, PlanElevationPanel, ResultsTablePanel
from structai.viewer.state import CameraPreset, ColorBy, ForceComponent
from structai.viewer.themes import (
    _BG_PRESET_ITEMS,
    _MODE_LABELS,
    _ROLE_OPTIONS,
    _TOGGLE_SPECS,
)
from structai.viewer.workbench import ManualOpsPanel


class MenusDocksMixin:
    """UI construction mixin: menus, icon toolbar, central viewport, and left/right/bottom docks."""

    def _build_menus_and_toolbar(self) -> None:
        menu_bar = self.menuBar()
        file_menu = menu_bar.addMenu("文件 / File")
        edit_menu = menu_bar.addMenu("编辑 / Edit")
        view_menu = menu_bar.addMenu("视图 / View")
        options_menu = menu_bar.addMenu("选项 / Options")
        export_menu = menu_bar.addMenu("导出 / Export")

        self.action_open = QAction("打开 USM", self)
        self.action_open.setShortcut("Ctrl+O")
        self.action_open.triggered.connect(self._on_open_dialog)
        file_menu.addAction(self.action_open)

        self.action_save_usm = QAction("保存 USM", self)
        self.action_save_usm.setShortcut("Ctrl+S")
        self.action_save_usm.triggered.connect(self._on_save_usm_action)
        file_menu.addAction(self.action_save_usm)

        self.action_save_as = QAction("另存为 USM...", self)
        self.action_save_as.triggered.connect(self._on_save_as_dialog)
        file_menu.addAction(self.action_save_as)

        file_menu.addSeparator()
        self.action_open_vtu = QAction("打开 Abaqus VTU...", self)
        self.action_open_vtu.triggered.connect(self._on_open_vtu_dialog)
        file_menu.addAction(self.action_open_vtu)

        file_menu.addSeparator()
        self.action_save_session = QAction("保存工作台会话...", self)
        self.action_save_session.setShortcut("Ctrl+Shift+S")
        self.action_save_session.triggered.connect(self._on_save_session_dialog)
        file_menu.addAction(self.action_save_session)

        self.action_load_session = QAction("加载工作台会话...", self)
        self.action_load_session.setShortcut("Ctrl+Shift+O")
        self.action_load_session.triggered.connect(self._on_load_session_dialog)
        file_menu.addAction(self.action_load_session)

        file_menu.addSeparator()
        self.recent_menu = file_menu.addMenu("最近打开 / Recent Files")
        self._rebuild_recent_menu()

        self.action_undo = QAction("撤销", self)
        self.action_undo.setShortcut("Ctrl+Z")
        self.action_undo.triggered.connect(self.undo_edit)
        edit_menu.addAction(self.action_undo)

        self.action_redo = QAction("重做", self)
        self.action_redo.setShortcut("Ctrl+Y")
        self.action_redo.triggered.connect(self.redo_edit)
        edit_menu.addAction(self.action_redo)

        self.action_screenshot = QAction("导出截图", self)
        self.action_screenshot.setShortcut("Ctrl+Shift+P")
        self.action_screenshot.triggered.connect(self._on_export_screenshot_dialog)
        export_menu.addAction(self.action_screenshot)

        self.action_multiview = QAction("导出四视图", self)
        self.action_multiview.triggered.connect(self._on_export_multiview_dialog)
        export_menu.addAction(self.action_multiview)

        self.action_animate = QAction("导出动画", self)
        self.action_animate.triggered.connect(self._on_export_animation_dialog)
        export_menu.addAction(self.action_animate)

        st = self.style()
        self.action_open.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self.action_save_usm.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.action_open_vtu.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon))
        self.action_save_session.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.action_load_session.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self.action_undo.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_ArrowBack))
        self.action_redo.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_ArrowForward))
        self.action_screenshot.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_DesktopIcon))
        self.action_multiview.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView))
        self.action_animate.setIcon(st.standardIcon(QStyle.StandardPixmap.SP_MediaPlay))

        toolbar = QToolBar("主工具栏", self)
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toolbar.setIconSize(QSize(18, 18))
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)
        toolbar.addAction(self.action_open)
        toolbar.addAction(self.action_save_usm)
        toolbar.addAction(self.action_undo)
        toolbar.addAction(self.action_redo)
        toolbar.addSeparator()
        toolbar.addAction(self.action_screenshot)
        toolbar.addAction(self.action_multiview)
        toolbar.addAction(self.action_animate)
        toolbar.addSeparator()

        for preset in (CameraPreset.ISO, CameraPreset.TOP, CameraPreset.FRONT, CameraPreset.RIGHT):
            act = QAction(preset.value.upper(), self)
            act.triggered.connect(lambda _checked=False, p=preset: self.set_camera(p))
            self.camera_actions[preset] = act
            toolbar.addAction(act)
            view_menu.addAction(act)

        toolbar.addSeparator()
        view_menu.addSeparator()

        for attr, label in _TOGGLE_SPECS:
            act = QAction(label, self)
            act.setCheckable(True)
            act.setChecked(bool(getattr(self._options, attr)))
            act.toggled.connect(lambda checked, k=attr: self._on_toggle_option(k, checked))
            self.toggle_actions[attr] = act
            toolbar.addAction(act)
            view_menu.addAction(act)

        view_menu.addSeparator()
        self.action_bg_color = QAction("图形颜色 / 背景颜色...", self)
        self.action_bg_color.triggered.connect(self._on_pick_background_color)
        view_menu.addAction(self.action_bg_color)

        # ETABS-style Options menu
        self.action_graphics_prefs = QAction("图形首选项(P)...", self)
        self.action_graphics_prefs.setShortcut("Ctrl+,")
        self.action_graphics_prefs.triggered.connect(self.show_graphics_preferences_dialog)
        options_menu.addAction(self.action_graphics_prefs)
        options_menu.addAction(self.action_bg_color)
        options_menu.addSeparator()
        self.action_reset_prefs = QAction("恢复默认设置(R)", self)
        self.action_reset_prefs.triggered.connect(self._on_reset_graphics_defaults)
        options_menu.addAction(self.action_reset_prefs)

    def _build_central_area(self) -> None:
        central = QWidget(self)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        strip = QFrame(central)
        strip.setObjectName("analysisStrip")
        strip_layout = QHBoxLayout(strip)
        strip_layout.setContentsMargins(10, 6, 10, 6)
        strip_layout.setSpacing(10)

        strip_layout.addWidget(QLabel("显示模式:", strip))
        self.mode_combo = QComboBox(strip)
        for mode_enum, label in _MODE_LABELS:
            self.mode_combo.addItem(label, mode_enum.value)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_combo_changed)
        strip_layout.addWidget(self.mode_combo)

        strip_layout.addWidget(QLabel("着色:", strip))
        self.color_by_combo = QComboBox(strip)
        for cb_enum, cb_label in (
            (ColorBy.ROLE, "角色 / Role"),
            (ColorBy.SECTION, "截面 / Section"),
            (ColorBy.MATERIAL, "材料 / Material"),
            (ColorBy.STORY, "楼层 / Story"),
            (ColorBy.DC_BAND, "应力比区间 / D/C"),
        ):
            self.color_by_combo.addItem(cb_label, cb_enum.value)
        self.color_by_combo.currentIndexChanged.connect(self._on_color_by_combo_changed)
        strip_layout.addWidget(self.color_by_combo)

        strip_layout.addWidget(QLabel("工况:", strip))
        self.case_combo = QComboBox(strip)
        self.case_combo.setMinimumWidth(140)
        self.case_combo.currentIndexChanged.connect(self._on_case_combo_changed)
        strip_layout.addWidget(self.case_combo)

        strip_layout.addWidget(QLabel("内力分量:", strip))
        self.component_combo = QComboBox(strip)
        for comp in ForceComponent:
            self.component_combo.addItem(comp.value.upper(), comp.value)
        self.component_combo.currentIndexChanged.connect(self._on_component_combo_changed)
        strip_layout.addWidget(self.component_combo)

        strip_layout.addWidget(QLabel("缩放:", strip))
        self.auto_scale_check = QCheckBox("自动", strip)
        self.auto_scale_check.setChecked(self._options.scale_factor is None)
        self.auto_scale_check.toggled.connect(self._on_scale_controls_changed)
        strip_layout.addWidget(self.auto_scale_check)

        self.scale_spin = QDoubleSpinBox(strip)
        self.scale_spin.setRange(0.0, 100000.0)
        self.scale_spin.setDecimals(2)
        self.scale_spin.setSingleStep(5.0)
        self.scale_spin.setSpecialValueText("Auto")
        self.scale_spin.setValue(self._options.scale_factor or 0.0)
        self.scale_spin.valueChanged.connect(self._on_scale_controls_changed)
        strip_layout.addWidget(self.scale_spin)

        strip_layout.addWidget(QLabel("模态阶数:", strip))
        self.mode_spin = QSpinBox(strip)
        self.mode_spin.setRange(1, 99)
        self.mode_spin.setValue(self._options.modal_index)
        self.mode_spin.valueChanged.connect(self._on_modal_index_changed)
        strip_layout.addWidget(self.mode_spin)

        self.modal_info_label = QLabel("", strip)
        self.modal_info_label.setStyleSheet("color: #38bdf8; font-weight: 600; padding: 0 4px;")
        self.modal_info_label.setVisible(False)
        strip_layout.addWidget(self.modal_info_label)

        strip_layout.addWidget(QLabel("背景:", strip))
        self.bg_combo = QComboBox(strip)
        for label, hex_val in _BG_PRESET_ITEMS:
            self.bg_combo.addItem(label, hex_val)
        self.bg_combo.addItem("自定义...", "__custom__")
        self.bg_combo.currentIndexChanged.connect(self._on_bg_combo_changed)
        strip_layout.addWidget(self.bg_combo)

        self.bg_color_btn = QPushButton("选色", strip)
        self.bg_color_btn.setToolTip("选择任意背景颜色 / Pick custom background color")
        self.bg_color_btn.clicked.connect(self._on_pick_background_color)
        strip_layout.addWidget(self.bg_color_btn)

        strip_layout.addWidget(QLabel("分屏:", strip))
        self.split_combo = QComboBox(strip)
        self.split_combo.addItem("单视口 1×1", "1x1")
        self.split_combo.addItem("左右分屏 1×2", "1x2")
        self.split_combo.addItem("四分屏 2×2", "2x2")
        self.split_combo.currentIndexChanged.connect(self._on_split_combo_changed)
        strip_layout.addWidget(self.split_combo)

        strip_layout.addStretch(1)
        root_layout.addWidget(strip)

        self.viewport_stack = QStackedWidget(central)
        viewport_container = QWidget(self.viewport_stack)
        self._viewport_container = viewport_container
        vp_layout = QVBoxLayout(viewport_container)
        vp_layout.setContentsMargins(0, 0, 0, 0)

        if self._headless:
            self.viewport_placeholder = QLabel(
                "Headless VTK Offscreen Viewport", viewport_container
            )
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

        if not self._headless:
            self._install_legend_overlay(viewport_container)

        self.multi_viewport = MultiViewportGrid(headless=self._headless, parent=self.viewport_stack)
        self.viewport_stack.addWidget(viewport_container)
        self.viewport_stack.addWidget(self.multi_viewport)
        root_layout.addWidget(self.viewport_stack, stretch=1)

        anim_bar = QFrame(central)
        anim_bar.setObjectName("animationBar")
        anim_layout = QHBoxLayout(anim_bar)
        anim_layout.setContentsMargins(10, 4, 10, 4)
        anim_layout.setSpacing(8)
        anim_layout.addWidget(QLabel("动画:", anim_bar))

        self.anim_play_btn = QPushButton("播放", anim_bar)
        self.anim_play_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.anim_play_btn.clicked.connect(self._on_anim_toggle_clicked)
        anim_layout.addWidget(self.anim_play_btn)

        self.anim_slider = QSlider(Qt.Orientation.Horizontal, anim_bar)
        self.anim_slider.setRange(0, self._anim_frames - 1)
        self.anim_slider.setValue(0)
        self.anim_slider.valueChanged.connect(self._on_anim_slider_changed)
        anim_layout.addWidget(self.anim_slider, stretch=1)

        self.anim_speed_combo = QComboBox(anim_bar)
        self.anim_speed_combo.addItem("0.5×", 0.5)
        self.anim_speed_combo.addItem("1×", 1.0)
        self.anim_speed_combo.addItem("2×", 2.0)
        self.anim_speed_combo.setCurrentIndex(1)
        self.anim_speed_combo.currentIndexChanged.connect(self._on_anim_speed_changed)
        anim_layout.addWidget(self.anim_speed_combo)

        self.anim_frame_label = QLabel(f"帧 0/{self._anim_frames}", anim_bar)
        self.anim_frame_label.setMinimumWidth(58)
        anim_layout.addWidget(self.anim_frame_label)

        self.anim_bar = anim_bar
        self.anim_bar.setEnabled(False)
        root_layout.addWidget(anim_bar)

        self.setCentralWidget(central)

    def _build_filter_dock(self) -> None:
        self.filter_dock = QDockWidget("模型树与过滤 / Model Tree & Filter", self)
        self.filter_dock.setMinimumWidth(250)

        self.left_tabs = QTabWidget(self.filter_dock)
        self.model_tree_panel = ModelTreePanel(self.left_tabs)
        self.model_tree_panel.hiddenMembersChanged.connect(self._on_tree_hidden_changed)
        self.model_tree_panel.isolateMembersRequested.connect(self._on_tree_isolate_requested)
        self.model_tree_panel.selectMembersRequested.connect(self._on_tree_select_requested)
        self.model_tree_panel.showAllRequested.connect(self._on_reset_filter)
        self.model_tree_panel.planViewRequested.connect(
            lambda name, z: self.set_plan_view(name, z)
        )

        scroll = QScrollArea(self.left_tabs)
        scroll.setWidgetResizable(True)
        panel = QWidget(scroll)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        self.plan_elev_panel = PlanElevationPanel(panel)
        self.plan_elev_panel.planRequested.connect(self.set_plan_view)
        self.plan_elev_panel.elevationRequested.connect(self.set_elevation_view)
        self.plan_elev_panel.reset3dRequested.connect(self.reset_3d_view)
        layout.addWidget(self.plan_elev_panel)

        story_group = QGroupBox("楼层 / Stories", panel)
        story_layout = QVBoxLayout(story_group)
        self.story_list = QListWidget(story_group)
        self.story_list.setMinimumHeight(110)
        self.story_list.itemChanged.connect(self._on_filter_widget_changed)
        story_layout.addWidget(self.story_list)
        layout.addWidget(story_group)

        role_group = QGroupBox("构件类型 / Roles", panel)
        role_layout = QVBoxLayout(role_group)
        for role_key, role_label in _ROLE_OPTIONS:
            cb = QCheckBox(role_label, role_group)
            cb.setChecked(True)
            cb.toggled.connect(self._on_filter_widget_changed)
            self.role_checks[role_key] = cb
            role_layout.addWidget(cb)
        layout.addWidget(role_group)

        sec_group = QGroupBox("截面过滤 / Section", panel)
        sec_layout = QVBoxLayout(sec_group)
        self.section_combo = QComboBox(sec_group)
        self.section_combo.addItem("全部截面 / All", "")
        self.section_combo.currentIndexChanged.connect(self._on_filter_widget_changed)
        sec_layout.addWidget(self.section_combo)
        layout.addWidget(sec_group)

        self.reset_filter_btn = QPushButton("重置过滤", panel)
        self.reset_filter_btn.clicked.connect(self._on_reset_filter)
        layout.addWidget(self.reset_filter_btn)
        layout.addStretch(1)

        scroll.setWidget(panel)
        self.left_tabs.addTab(self.model_tree_panel, "模型树")
        self.left_tabs.addTab(scroll, "过滤与视图")
        self.filter_dock.setWidget(self.left_tabs)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.filter_dock)

    def _build_inspector_dock(self) -> None:
        self.inspector_dock = QDockWidget("检视与交互工作台 / Inspector & Workbench", self)
        self.inspector_dock.setMinimumWidth(330)

        self.right_tabs = QTabWidget(self.inspector_dock)

        scroll = QScrollArea(self.right_tabs)
        scroll.setWidgetResizable(True)
        panel = QWidget(scroll)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        summary_group = QGroupBox("模型概览 / Model Summary", panel)
        summary_form = QFormLayout(summary_group)
        summary_fields = [
            ("nodes", "Nodes:"),
            ("members", "Members:"),
            ("areas", "Areas:"),
            ("max_disp", "Max Disp:"),
            ("cases", "Cases:"),
            ("modal_t1", "Modal Period T1:"),
        ]
        for key, title in summary_fields:
            lbl = QLabel("-", summary_group)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.summary_labels[key] = lbl
            summary_form.addRow(title, lbl)
        layout.addWidget(summary_group)

        pick_group = QGroupBox("选中对象 / Picked Object", panel)
        pick_form = QFormLayout(pick_group)
        pick_fields = [
            ("id", "ID:"),
            ("role", "Role:"),
            ("story", "Story:"),
            ("section", "Section:"),
            ("material", "Material:"),
            ("coords", "Coords:"),
            ("metrics", "Metrics:"),
        ]
        for key, title in pick_fields:
            lbl = QLabel("-", pick_group)
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.pick_labels[key] = lbl
            pick_form.addRow(title, lbl)
        layout.addWidget(pick_group)
        self.inspect_force_btn = QPushButton("查看选中杆件内力图 / Member Forces...", panel)
        self.inspect_force_btn.clicked.connect(lambda: self.show_member_force_dialog())
        layout.addWidget(self.inspect_force_btn)
        self.pmm_btn = QPushButton("绘制柱 PMM 曲线 / Column P-M-M...", panel)
        self.pmm_btn.clicked.connect(lambda: self.show_column_pmm_dialog())
        layout.addWidget(self.pmm_btn)
        layout.addStretch(1)

        scroll.setWidget(panel)
        self.workbench_panel = ManualOpsPanel(self.right_tabs)
        self.results_table_panel = ResultsTablePanel(self.right_tabs)
        self.results_table_panel.memberSelected.connect(self._on_results_table_member_selected)
        self.results_table_panel.membersSelected.connect(self._on_results_table_members_selected)
        self.right_tabs.addTab(scroll, "构件检视")
        self.right_tabs.addTab(self.workbench_panel, "手工操作")
        self.right_tabs.addTab(self._build_cmap_tab(), "色阶")
        self.right_tabs.addTab(self.results_table_panel, "结果表格")

        self.inspector_dock.setWidget(self.right_tabs)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.inspector_dock)

    def _build_cmap_tab(self) -> QWidget:
        scroll = QScrollArea(self.right_tabs)
        scroll.setWidgetResizable(True)
        container = QWidget(scroll)
        layout = QVBoxLayout(container)

        group = QGroupBox("色阶 / Color Map", container)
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

        self.cmap_reverse_check = QCheckBox("反转色阶 / Reverse", group)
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

        self.clim_lock_check = QCheckBox("锁定范围 / Lock Range", group)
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
        layout.addStretch(1)
        scroll.setWidget(container)
        return scroll

    def _build_log_dock(self) -> None:
        self.log_dock = QDockWidget("操作日志 / Console", self)
        self.log_view = QPlainTextEdit(self.log_dock)
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(95)
        self.log_dock.setWidget(self.log_view)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.log_dock)

    def _wire_workbench_signals(self) -> None:
        wp = self.workbench_panel
        wp.locate_btn.clicked.connect(self._on_locate_clicked)
        wp.search_edit.returnPressed.connect(self._on_locate_clicked)
        wp.isolate_btn.clicked.connect(self.isolate_selected)
        wp.hide_btn.clicked.connect(self.hide_selected)
        wp.show_all_btn.clicked.connect(self.show_all_objects)
        wp.clear_sel_btn.clicked.connect(self.clear_selection)

        wp.apply_section_btn.clicked.connect(self._on_apply_section_clicked)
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

        wp.etabs_solve_btn.clicked.connect(self._on_run_etabs_clicked)
        wp.handoff_btn.clicked.connect(self._on_handoff_clicked)
        wp.abaqus_run_btn.clicked.connect(self._on_run_abaqus_clicked)
        wp.code_check_btn.clicked.connect(self.run_code_check_interactive)
        wp.report_btn.clicked.connect(self._on_build_report_clicked)
        wp.code_row_selected.connect(lambda mid: self.focus_object("member", mid))


__all__ = ["MenusDocksMixin"]
