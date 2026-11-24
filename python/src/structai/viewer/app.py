"""PySide6 desktop 3D engineering viewer for StructAI USM models."""

from __future__ import annotations

import inspect
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pyvista as pv
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QColor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStatusBar,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel, UsmResults, load_usm
from structai.viewer.editor import ModelEditSession
from structai.viewer.state import (
    CameraPreset,
    DisplayOptions,
    ForceComponent,
    PickEvent,
    SceneBuildResult,
    ViewerFilter,
    ViewerMode,
    available_cases,
    compute_model_bounds,
    extract_story_elevations,
    is_light_background,
    model_characteristic_span,
    resolve_background_color,
    resolve_default_case,
)
from structai.viewer.workbench import BackgroundTaskWorker, ManualOpsPanel

_DARK_ENGINEERING_QSS = """
QMainWindow, QWidget {
    background-color: #0f141c;
    color: #e6edf3;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 12px;
}
QMenuBar {
    background-color: #161e2b;
    color: #e6edf3;
    border-bottom: 1px solid #253042;
}
QMenuBar::item:selected, QMenu::item:selected {
    background-color: #26354a;
}
QMenu {
    background-color: #161e2b;
    border: 1px solid #253042;
}
QToolBar {
    background-color: #161e2b;
    border-bottom: 1px solid #253042;
    spacing: 4px;
    padding: 4px 6px;
}
QToolButton {
    background-color: #1c2636;
    color: #dbe4ef;
    border: 1px solid #2b384d;
    border-radius: 4px;
    padding: 4px 8px;
}
QToolButton:hover {
    background-color: #253348;
    border-color: #3b82f6;
}
QToolButton:checked {
    background-color: #1e3a5f;
    border-color: #38bdf8;
    color: #ffffff;
}
QDockWidget {
    titlebar-close-icon: none;
    color: #e6edf3;
}
QDockWidget::title {
    background-color: #161e2b;
    padding: 6px 8px;
    border-bottom: 1px solid #253042;
    font-weight: 600;
}
QGroupBox {
    background-color: #161e2b;
    border: 1px solid #253042;
    border-radius: 6px;
    margin-top: 10px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: #7dd3fc;
}
QFrame#analysisStrip {
    background-color: #161e2b;
    border-bottom: 1px solid #253042;
}
QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QLineEdit, QPlainTextEdit, QTableWidget {
    background-color: #0f141c;
    color: #e6edf3;
    border: 1px solid #2b384d;
    border-radius: 4px;
    padding: 3px 6px;
}
QHeaderView::section {
    background-color: #1c2636;
    color: #dbe4ef;
    border: 1px solid #253042;
    padding: 4px;
}
QTabWidget::pane {
    border: 1px solid #253042;
}
QTabBar::tab {
    background-color: #161e2b;
    color: #94a3b8;
    padding: 6px 10px;
    border: 1px solid #253042;
}
QTabBar::tab:selected {
    background-color: #1f2b3d;
    color: #ffffff;
    border-bottom-color: #38bdf8;
}
QPushButton {
    background-color: #1f2b3d;
    color: #e6edf3;
    border: 1px solid #2f4059;
    border-radius: 4px;
    padding: 5px 10px;
}
QPushButton:hover {
    background-color: #293952;
    border-color: #38bdf8;
}
QStatusBar {
    background-color: #161e2b;
    color: #94a3b8;
    border-top: 1px solid #253042;
}
"""

_LIGHT_ENGINEERING_QSS = """
QMainWindow, QWidget {
    background-color: #f8fafc;
    color: #0f172a;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 12px;
}
QMenuBar {
    background-color: #f1f5f9;
    color: #0f172a;
    border-bottom: 1px solid #cbd5e1;
}
QMenuBar::item:selected, QMenu::item:selected {
    background-color: #e2e8f0;
}
QMenu {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
}
QToolBar {
    background-color: #f1f5f9;
    border-bottom: 1px solid #cbd5e1;
    spacing: 4px;
    padding: 4px 6px;
}
QToolButton {
    background-color: #ffffff;
    color: #1e293b;
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    padding: 4px 8px;
}
QToolButton:hover {
    background-color: #e2e8f0;
    border-color: #0284c7;
}
QToolButton:checked {
    background-color: #0284c7;
    border-color: #0369a1;
    color: #ffffff;
}
QDockWidget {
    titlebar-close-icon: none;
    color: #0f172a;
}
QDockWidget::title {
    background-color: #f1f5f9;
    padding: 6px 8px;
    border-bottom: 1px solid #cbd5e1;
    font-weight: 600;
}
QGroupBox {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    margin-top: 10px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: #0369a1;
}
QFrame#analysisStrip {
    background-color: #f1f5f9;
    border-bottom: 1px solid #cbd5e1;
}
QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QLineEdit, QPlainTextEdit, QTableWidget {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    padding: 3px 6px;
}
QHeaderView::section {
    background-color: #f1f5f9;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    padding: 4px;
}
QTabWidget::pane {
    border: 1px solid #cbd5e1;
}
QTabBar::tab {
    background-color: #f1f5f9;
    color: #475569;
    padding: 6px 10px;
    border: 1px solid #cbd5e1;
}
QTabBar::tab:selected {
    background-color: #ffffff;
    color: #0f172a;
    border-bottom-color: #0284c7;
}
QPushButton {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    padding: 5px 10px;
}
QPushButton:hover {
    background-color: #e2e8f0;
    border-color: #0284c7;
}
QStatusBar {
    background-color: #f1f5f9;
    color: #475569;
    border-top: 1px solid #cbd5e1;
}
"""

_BG_PRESET_ITEMS: list[tuple[str, str]] = [
    ("深蓝工程", "#11161f"),
    ("纯白报告", "#ffffff"),
    ("浅灰工程", "#f1f5f9"),
    ("石板灰", "#1e293b"),
    ("纯黑", "#000000"),
    ("CAD 深蓝", "#0b192c"),
]

_MODE_LABELS: list[tuple[ViewerMode, str]] = [
    (ViewerMode.MODEL, "模型几何 / Model"),
    (ViewerMode.DEFORMED, "变形云图 / Deformed"),
    (ViewerMode.FORCE_DIAGRAM, "内力图 / Force Diagram"),
    (ViewerMode.MODAL, "模态振型 / Modal"),
    (ViewerMode.UTILIZATION, "应力比 / Utilization"),
]

_ROLE_OPTIONS: list[tuple[str, str]] = [
    ("column", "柱 Column"),
    ("beam", "梁 Beam"),
    ("brace", "支撑 Brace"),
    ("wall", "剪力墙 Wall"),
    ("slab", "楼板 Slab"),
]

_TOGGLE_SPECS: list[tuple[str, str]] = [
    ("show_extruded_sections", "截面拉伸"),
    ("single_line_contours", "云图单线图"),
    ("show_undeformed_ghost", "未变形轮廓"),
    ("show_nodes", "节点"),
    ("show_supports", "支座"),
    ("show_loads", "荷载"),
    ("show_local_axes", "局部坐标轴"),
    ("show_areas", "楼板/墙面"),
]


def _import_optional(module_name: str) -> Any | None:
    try:
        return __import__(module_name, fromlist=["*"])
    except ImportError:
        return None


def _call_with_supported_kwargs(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Invoke ``fn`` passing only keyword arguments accepted by its signature."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(*args, **kwargs)

    params = sig.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return fn(*args, **kwargs)

    filtered = {k: v for k, v in kwargs.items() if k in params}
    if "filter" in params and "flt" in kwargs and "filter" not in filtered:
        filtered["filter"] = kwargs["flt"]
    if "path" in params and "output_path" in kwargs and "path" not in filtered:
        filtered["path"] = kwargs["output_path"]
    return fn(*args, **filtered)


def _model_with_results(model: UsmModel) -> UsmModel:
    if model.results is not None:
        return model
    return model.model_copy(update={"results": UsmResults()})


def _safe_story_elevations(model: UsmModel) -> list[tuple[str, float]]:
    return extract_story_elevations(_model_with_results(model))


def _safe_available_cases(model: UsmModel) -> list[str]:
    proxy = _model_with_results(model)
    try:
        return available_cases(proxy)
    except AttributeError:
        ordered: list[str] = []
        seen: set[str] = set()

        def _add(name: str) -> None:
            if name and name not in seen:
                seen.add(name)
                ordered.append(name)

        res = proxy.results
        if res is not None:
            for key in res.node_displacements:
                _add(key)
            for key in res.member_forces:
                _add(key)
            for key in res.story_drifts:
                _add(key)
            for key in res.base_reactions:
                _add(key)
        for combo in proxy.combinations:
            _add(getattr(combo, "name", getattr(combo, "id", "")))
        for lp in proxy.load_patterns:
            _add(getattr(lp, "name", getattr(lp, "id", "")))
        return ordered


def _safe_resolve_default_case(model: UsmModel, requested: str = "") -> str:
    proxy = _model_with_results(model)
    try:
        return resolve_default_case(proxy, requested)
    except AttributeError:
        cases = _safe_available_cases(model)
        if requested and requested in cases:
            return requested
        return cases[0] if cases else ""


def _infer_actor_kind(actor_name: str) -> str:
    lowered = actor_name.lower()
    if "solid" in lowered:
        return "member_solids"
    if "line" in lowered:
        return "member_lines"
    if "area" in lowered:
        return "area_surface"
    if "node" in lowered:
        return "nodes_cloud"
    if "diagram" in lowered:
        return "diagram_mesh"
    return actor_name


class StructAIViewerWindow(QMainWindow):
    """Interactive PySide6 + VTK/PyVista 3D structural viewer window."""

    def __init__(
        self,
        model: UsmModel | None = None,
        model_path: str | Path | None = None,
        *,
        initial_options: DisplayOptions | None = None,
        initial_filter: ViewerFilter | None = None,
        enable_ipc: bool = False,
        headless_test: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._headless = (
            headless_test or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        )
        self._model: UsmModel | None = None
        self._model_path: Path | None = Path(model_path) if model_path is not None else None
        self._options = (
            initial_options.model_copy(deep=True)
            if initial_options is not None
            else DisplayOptions()
        )
        self._filter = (
            initial_filter.model_copy(deep=True)
            if initial_filter is not None
            else ViewerFilter()
        )
        self._scene: SceneBuildResult | None = None
        self._last_pick: PickEvent | None = None
        self._story_elevations: list[tuple[str, float]] = []
        self._updating_controls = False
        self._press_pos: tuple[int, int] | None = None
        self._ipc_bridge: Any | None = None
        self._ipc_timer: QTimer | None = None
        self.edit_session: ModelEditSession | None = None
        self._selected_object: tuple[str, str] | None = None
        self._vtu_active_path: Path | None = None
        self._last_code_report: Any | None = None
        self._last_handoff_path: Path | None = None
        self._last_abaqus_result: Any | None = None
        self._active_workers: list[BackgroundTaskWorker] = []

        self.camera_actions: dict[CameraPreset, QAction] = {}
        self.toggle_actions: dict[str, QAction] = {}
        self.role_checks: dict[str, QCheckBox] = {}
        self.summary_labels: dict[str, QLabel] = {}
        self.pick_labels: dict[str, QLabel] = {}

        self.setWindowTitle("StructAI 3D Workbench")
        self.resize(1440, 880)
        self.setStyleSheet(_DARK_ENGINEERING_QSS)

        self._build_menus_and_toolbar()
        self._build_central_area()
        self._build_filter_dock()
        self._build_inspector_dock()
        self._build_log_dock()
        self._wire_workbench_signals()
        self.setStatusBar(QStatusBar(self))
        self._sync_controls_from_options()
        self._sync_filter_widgets()

        if model is not None:
            self.load_model(model, path=model_path, reset_filter=False)
        elif model_path is not None and Path(model_path).exists():
            self.load_model(load_usm(model_path), path=model_path, reset_filter=False)
        else:
            self._update_summary_card(None)

        if enable_ipc:
            self._init_ipc()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_menus_and_toolbar(self) -> None:
        menu_bar = self.menuBar()
        file_menu = menu_bar.addMenu("文件 / File")
        edit_menu = menu_bar.addMenu("编辑 / Edit")
        view_menu = menu_bar.addMenu("视图 / View")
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

        toolbar = QToolBar("主工具栏", self)
        toolbar.setMovable(False)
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
        self.action_bg_color = QAction("背景颜色...", self)
        self.action_bg_color.triggered.connect(self._on_pick_background_color)
        view_menu.addAction(self.action_bg_color)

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
            self.mode_combo.addItem(label, mode_enum)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_combo_changed)
        strip_layout.addWidget(self.mode_combo)

        strip_layout.addWidget(QLabel("工况:", strip))
        self.case_combo = QComboBox(strip)
        self.case_combo.setMinimumWidth(140)
        self.case_combo.currentIndexChanged.connect(self._on_case_combo_changed)
        strip_layout.addWidget(self.case_combo)

        strip_layout.addWidget(QLabel("内力分量:", strip))
        self.component_combo = QComboBox(strip)
        for comp in ForceComponent:
            self.component_combo.addItem(comp.value.upper(), comp)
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

        strip_layout.addStretch(1)
        root_layout.addWidget(strip)

        viewport_container = QWidget(central)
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
            self.plotter.set_background(self._options.background_color)
        else:
            from pyvistaqt import QtInteractor

            self.plotter = QtInteractor(viewport_container)
            self.plotter.set_background(self._options.background_color)
            vp_layout.addWidget(self.plotter.interactor)
            self._install_vtk_pick_observer()

        root_layout.addWidget(viewport_container, stretch=1)
        self.setCentralWidget(central)

    def _build_filter_dock(self) -> None:
        self.filter_dock = QDockWidget("模型过滤 / Filter", self)
        self.filter_dock.setMinimumWidth(230)

        scroll = QScrollArea(self.filter_dock)
        scroll.setWidgetResizable(True)
        panel = QWidget(scroll)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        story_group = QGroupBox("楼层 / Stories", panel)
        story_layout = QVBoxLayout(story_group)
        self.story_list = QListWidget(story_group)
        self.story_list.setMinimumHeight(140)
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
        self.filter_dock.setWidget(scroll)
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
        layout.addStretch(1)

        scroll.setWidget(panel)
        self.workbench_panel = ManualOpsPanel(self.right_tabs)
        self.right_tabs.addTab(scroll, "构件检视")
        self.right_tabs.addTab(self.workbench_panel, "手工操作")

        self.inspector_dock.setWidget(self.right_tabs)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.inspector_dock)

    def _build_log_dock(self) -> None:
        self.log_dock = QDockWidget("操作日志 / Console", self)
        self.log_view = QPlainTextEdit(self.log_dock)
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(110)
        self.log_dock.setWidget(self.log_view)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.log_dock)

    def _wire_workbench_signals(self) -> None:
        wp = self.workbench_panel
        wp.locate_btn.clicked.connect(self._on_locate_clicked)
        wp.search_edit.returnPressed.connect(self._on_locate_clicked)
        wp.isolate_btn.clicked.connect(self.isolate_selected)
        wp.hide_btn.clicked.connect(self.hide_selected)
        wp.show_all_btn.clicked.connect(self.show_all_objects)

        wp.apply_section_btn.clicked.connect(self._on_apply_section_clicked)
        wp.apply_restraint_btn.clicked.connect(self._on_apply_restraint_clicked)
        wp.apply_release_btn.clicked.connect(self._on_apply_release_clicked)
        wp.apply_load_btn.clicked.connect(self._on_apply_load_clicked)
        wp.clear_load_btn.clicked.connect(self._on_clear_load_clicked)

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

        wp.load_vtu_btn.clicked.connect(self._on_open_vtu_dialog)
        wp.exit_vtu_btn.clicked.connect(self.exit_vtu_mode)
        wp.vtu_scalar_combo.currentIndexChanged.connect(self._on_vtu_scalar_changed)

        wp.etabs_solve_btn.clicked.connect(self._on_run_etabs_clicked)
        wp.handoff_btn.clicked.connect(self._on_handoff_clicked)
        wp.abaqus_run_btn.clicked.connect(self._on_run_abaqus_clicked)
        wp.code_check_btn.clicked.connect(self.run_code_check_interactive)
        wp.report_btn.clicked.connect(self._on_build_report_clicked)
        wp.code_row_selected.connect(lambda mid: self.focus_object("member", mid))

    def log_message(self, message: str) -> None:
        """Append a status message to the bottom console dock and status bar."""
        if hasattr(self, "log_view"):
            self.log_view.appendPlainText(message)
        self.statusBar().showMessage(message)

    # ------------------------------------------------------------------
    # Public Programmatic API
    # ------------------------------------------------------------------

    def load_model(
        self,
        model: UsmModel,
        path: str | Path | None = None,
        *,
        reset_filter: bool = True,
        reset_edit_session: bool = True,
    ) -> SceneBuildResult | None:
        """Load a ``UsmModel`` into the viewer, sync UI controls, and rebuild scene."""
        self._model = model
        self._vtu_active_path = None
        if hasattr(self, "workbench_panel"):
            self.workbench_panel.exit_vtu_btn.setEnabled(False)
        if path is not None:
            self._model_path = Path(path)
        if reset_edit_session or self.edit_session is None:
            self.edit_session = ModelEditSession(model)
        if reset_filter:
            self._filter = ViewerFilter()
            self._selected_object = None

        self._story_elevations = _safe_story_elevations(model)
        cases = _safe_available_cases(model)
        if not self._options.case_name or (cases and self._options.case_name not in cases):
            self._options.case_name = _safe_resolve_default_case(model, self._options.case_name)

        self._populate_model_controls(cases)
        self._sync_filter_widgets()
        self._sync_controls_from_options()
        self.workbench_panel.sync_from_model(model)
        self.handle_pick_event(PickEvent())

        self._update_window_title()
        self.log_message(
            f"Loaded USM model '{model.meta.project}' "
            f"({len(model.nodes)} nodes, {len(model.members)} members)."
        )
        return self.refresh_scene()

    def _update_window_title(self) -> None:
        if self._model is None:
            self.setWindowTitle("StructAI 3D Workbench")
            return
        project = self._model.meta.project or (self._model_path.name if self._model_path else "USM")
        dirty_mark = " *" if (self.edit_session is not None and self.edit_session.dirty) else ""
        self.setWindowTitle(f"StructAI 3D Workbench - {project}{dirty_mark}")

    def set_mode(self, mode: ViewerMode | str) -> SceneBuildResult | None:
        """Switch the active viewer display mode and refresh the scene."""
        self._options.mode = ViewerMode(mode)
        self._sync_controls_from_options()
        return self.refresh_scene()

    def set_case(self, case_name: str) -> SceneBuildResult | None:
        """Switch the active result/load case and refresh the scene."""
        self._options.case_name = case_name
        self._sync_controls_from_options()
        return self.refresh_scene()

    def set_force_component(self, comp: ForceComponent | str) -> SceneBuildResult | None:
        """Switch the active internal force component and refresh the scene."""
        self._options.force_component = ForceComponent(comp)
        self._sync_controls_from_options()
        return self.refresh_scene()

    def set_single_line_contours(self, enabled: bool) -> SceneBuildResult | None:
        """Toggle single-line contour rendering for post-processing modes."""
        self._options.single_line_contours = bool(enabled)
        self._sync_controls_from_options()
        return self.refresh_scene()

    def set_background_color(self, color: str) -> None:
        """Switch viewport background color and adapt UI/VTK contrast theme."""
        bg_hex = resolve_background_color(color)
        self._options.background_color = bg_hex
        self._apply_bg_theme(bg_hex)
        self._sync_bg_controls()
        try:
            self.plotter.set_background(bg_hex)
        except Exception:
            pass
        if self._model is not None:
            self.refresh_scene()

    def set_camera(self, preset: CameraPreset | str) -> None:
        """Apply a standard engineering camera preset to the active plotter."""
        cam = CameraPreset(preset)
        self._options.camera_preset = cam
        render_mod = _import_optional("structai.viewer.render")
        if render_mod is not None and hasattr(render_mod, "apply_camera_preset"):
            bounds = compute_model_bounds(self._model) if self._model is not None else None
            _call_with_supported_kwargs(
                render_mod.apply_camera_preset,
                self.plotter,
                cam,
                bounds=bounds,
            )
            return

        if cam == CameraPreset.TOP:
            self.plotter.view_xy()
        elif cam == CameraPreset.FRONT:
            self.plotter.view_xz()
        elif cam == CameraPreset.RIGHT:
            self.plotter.view_yz()
        else:
            self.plotter.view_isometric()

    def set_filter(self, flt: ViewerFilter) -> SceneBuildResult | None:
        """Apply a new ``ViewerFilter``, sync dock widgets, and rebuild the scene."""
        self._filter = flt.model_copy(deep=True)
        self._sync_filter_widgets()
        return self.refresh_scene()

    def refresh_scene(self) -> SceneBuildResult | None:
        """Rebuild the 3D scene from current model, options, and filter."""
        if self._model is None:
            self._scene = None
            self.plotter.clear()
            self._update_summary_card(None)
            return None

        scene_mod = _import_optional("structai.viewer.scene")
        render_mod = _import_optional("structai.viewer.render")
        scene: SceneBuildResult | None = None

        if scene_mod is not None and hasattr(scene_mod, "build_scene"):
            scene = _call_with_supported_kwargs(
                scene_mod.build_scene,
                self._model,
                options=self._options,
                flt=self._filter,
            )

        self._scene = scene
        if (
            scene is not None
            and render_mod is not None
            and hasattr(render_mod, "populate_plotter")
        ):
            _call_with_supported_kwargs(
                render_mod.populate_plotter,
                self.plotter,
                self._model,
                scene,
                options=self._options,
            )
            if self._selected_object is not None:
                self._render_focus_highlight(*self._selected_object, move_camera=False)

        self._update_summary_card(scene)
        self._update_status_bar(scene)
        self._emit_ipc_state()
        return scene

    def export_screenshot(self, output_path: str | Path) -> Path:
        """Save the current viewport render as a PNG image and return its path."""
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.plotter.render()
        self.plotter.screenshot(str(out))
        return out

    def handle_pick_event(self, event: PickEvent) -> None:
        """Update the Inspector dock and status bar from a ``PickEvent``."""
        self._last_pick = event
        if event.object_type == "none":
            self._selected_object = None
            for lbl in self.pick_labels.values():
                lbl.setText("-")
            return
        self._selected_object = (event.object_type, event.object_id)

        id_text = event.object_id or "-"
        if event.label and event.label != event.object_id:
            id_text = f"{id_text} ({event.label})"
        self.pick_labels["id"].setText(id_text)
        self.pick_labels["role"].setText(event.role or event.object_type)
        self.pick_labels["story"].setText(event.story or "-")
        self.pick_labels["section"].setText(event.section_id or "-")
        self.pick_labels["material"].setText(event.material_id or "-")
        if event.world_point is not None:
            x, y, z = event.world_point
            self.pick_labels["coords"].setText(f"({x:.3f}, {y:.3f}, {z:.3f}) m")
        else:
            self.pick_labels["coords"].setText("-")

        if event.metrics:
            lines = []
            for k, v in event.metrics.items():
                lines.append(f"{k}: {v:.4g}" if isinstance(v, float) else f"{k}: {v}")
            self.pick_labels["metrics"].setText("\n".join(lines))
        else:
            self.pick_labels["metrics"].setText("-")

        picking_mod = _import_optional("structai.viewer.picking")
        if picking_mod is not None and hasattr(picking_mod, "format_pick_summary"):
            summary = picking_mod.format_pick_summary(event)
        else:
            summary = f"{event.object_type}:{event.object_id} ({event.role})"
        self.statusBar().showMessage(summary)

        if self._ipc_bridge is not None:
            ipc_mod = _import_optional("structai.viewer.ipc")
            if ipc_mod is not None and hasattr(ipc_mod, "ViewerEvent"):
                self._publish_ipc_event(
                    ipc_mod.ViewerEvent(event_type="pick", payload=event.model_dump())
                )

    def closeEvent(self, event: QCloseEvent) -> None:
        """Cleanly shut down timers, background workers, IPC bridge, and VTK plotter."""
        for worker in list(self._active_workers):
            if worker.isRunning():
                worker.quit()
                worker.wait(2000)
        if self._ipc_timer is not None:
            self._ipc_timer.stop()
        if self._ipc_bridge is not None:
            for method_name in ("close", "stop"):
                fn = getattr(self._ipc_bridge, method_name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
        try:
            self.plotter.close()
        except Exception:
            pass
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # Control Synchronization & Slots
    # ------------------------------------------------------------------

    def _populate_model_controls(self, cases: list[str]) -> None:
        self._updating_controls = True
        try:
            self.case_combo.clear()
            for case in cases:
                self.case_combo.addItem(case, case)

            self.story_list.clear()
            for story_name, elev in self._story_elevations:
                item = QListWidgetItem(f"{story_name} ({elev:.2f} m)")
                item.setData(Qt.ItemDataRole.UserRole, story_name)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked)
                self.story_list.addItem(item)

            self.section_combo.clear()
            self.section_combo.addItem("全部截面 / All", "")
            if self._model is not None:
                for sec in self._model.sections:
                    self.section_combo.addItem(f"{sec.id} ({sec.shape})", sec.id)
        finally:
            self._updating_controls = False

    def _sync_controls_from_options(self) -> None:
        self._updating_controls = True
        try:
            idx = self.mode_combo.findData(self._options.mode)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)

            case_idx = self.case_combo.findData(self._options.case_name)
            if case_idx >= 0:
                self.case_combo.setCurrentIndex(case_idx)

            comp_idx = self.component_combo.findData(self._options.force_component)
            if comp_idx >= 0:
                self.component_combo.setCurrentIndex(comp_idx)

            is_auto = self._options.scale_factor is None or self._options.scale_factor <= 0.0
            self.auto_scale_check.setChecked(is_auto)
            self.scale_spin.setValue(0.0 if is_auto else float(self._options.scale_factor or 0.0))
            self.mode_spin.setValue(self._options.modal_index)

            for attr, action in self.toggle_actions.items():
                action.setChecked(bool(getattr(self._options, attr)))
            self._apply_bg_theme(self._options.background_color)
            self._sync_bg_controls()
        finally:
            self._updating_controls = False

    def _sync_filter_widgets(self) -> None:
        self._updating_controls = True
        try:
            story_set = {s.lower() for s in self._filter.stories}
            for i in range(self.story_list.count()):
                item = self.story_list.item(i)
                name = str(item.data(Qt.ItemDataRole.UserRole) or "")
                checked = not story_set or name.lower() in story_set
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

            role_set = {r.lower() for r in self._filter.roles}
            for role_key, cb in self.role_checks.items():
                cb.setChecked(not role_set or role_key.lower() in role_set)

            sec_val = self._filter.section_ids[0] if len(self._filter.section_ids) == 1 else ""
            sec_idx = self.section_combo.findData(sec_val)
            self.section_combo.setCurrentIndex(sec_idx if sec_idx >= 0 else 0)
        finally:
            self._updating_controls = False

    def _update_summary_card(self, scene: SceneBuildResult | None) -> None:
        if self._model is None:
            for lbl in self.summary_labels.values():
                lbl.setText("-")
            return

        total_nodes = len(self._model.nodes)
        total_members = len(self._model.members)
        total_areas = len(self._model.areas)
        vis_members = len(scene.member_ids_rendered) if scene is not None else total_members
        vis_areas = len(scene.area_ids_rendered) if scene is not None else total_areas

        self.summary_labels["nodes"].setText(str(total_nodes))
        self.summary_labels["members"].setText(
            f"{vis_members} / {total_members}" if vis_members != total_members else str(total_members)
        )
        self.summary_labels["areas"].setText(
            f"{vis_areas} / {total_areas}" if vis_areas != total_areas else str(total_areas)
        )

        max_disp = scene.max_displacement_mm if scene is not None else 0.0
        self.summary_labels["max_disp"].setText(f"{max_disp:.2f} mm")
        self.summary_labels["cases"].setText(str(len(_safe_available_cases(self._model))))

        t1 = "-"
        if self._model.results is not None and self._model.results.modal:
            first_mode = min(self._model.results.modal, key=lambda m: m.mode)
            t1 = f"{first_mode.period_s:.3f} s"
        self.summary_labels["modal_t1"].setText(t1)

    def _update_status_bar(self, scene: SceneBuildResult | None) -> None:
        if self._model is None:
            self.statusBar().showMessage("未加载模型 / Ready")
            return
        case_str = self._options.case_name or "-"
        if scene is None:
            self.statusBar().showMessage(
                f"Mode: {self._options.mode.value} | Case: {case_str}"
            )
            return
        msg = (
            f"Mode: {self._options.mode.value} | Case: {scene.case_used or case_str} | "
            f"Members: {len(scene.member_ids_rendered)} | Areas: {len(scene.area_ids_rendered)}"
        )
        if scene.scalar_title:
            lo, hi = scene.scalar_range
            msg += f" | {scene.scalar_title}: [{lo:.3g}, {hi:.3g}]"
        self.statusBar().showMessage(msg)

    def _on_toggle_option(self, attr: str, checked: bool) -> None:
        if self._updating_controls:
            return
        setattr(self._options, attr, checked)
        self.refresh_scene()

    def _on_mode_combo_changed(self) -> None:
        if self._updating_controls:
            return
        mode = self.mode_combo.currentData()
        if isinstance(mode, ViewerMode):
            self.set_mode(mode)

    def _on_case_combo_changed(self) -> None:
        if self._updating_controls:
            return
        case_name = str(self.case_combo.currentData() or self.case_combo.currentText() or "")
        self.set_case(case_name)

    def _on_component_combo_changed(self) -> None:
        if self._updating_controls:
            return
        comp = self.component_combo.currentData()
        if isinstance(comp, ForceComponent):
            self.set_force_component(comp)

    def _on_scale_controls_changed(self) -> None:
        if self._updating_controls:
            return
        val = self.scale_spin.value()
        if self.sender() is self.scale_spin and val > 0.0 and self.auto_scale_check.isChecked():
            self._updating_controls = True
            self.auto_scale_check.setChecked(False)
            self._updating_controls = False

        if self.auto_scale_check.isChecked() or val <= 0.0:
            self._options.scale_factor = None
        else:
            self._options.scale_factor = val
        self.refresh_scene()

    def _on_modal_index_changed(self, value: int) -> None:
        if self._updating_controls:
            return
        self._options.modal_index = int(value)
        self.refresh_scene()

    def _apply_bg_theme(self, color: str) -> None:
        bg_hex = resolve_background_color(color)
        light = is_light_background(bg_hex)
        self.setStyleSheet(_LIGHT_ENGINEERING_QSS if light else _DARK_ENGINEERING_QSS)
        if self._headless and hasattr(self, "viewport_placeholder"):
            vp_text = "#475569" if light else "#64748b"
            self.viewport_placeholder.setStyleSheet(
                f"background-color: {bg_hex}; color: {vp_text}; font-size: 13px;"
            )

    def _sync_bg_controls(self) -> None:
        bg_hex = resolve_background_color(self._options.background_color)
        light = is_light_background(bg_hex)
        text_color = "#0f172a" if light else "#f8fafc"
        border_color = "#64748b" if light else "#94a3b8"
        self.bg_color_btn.setStyleSheet(
            f"background-color: {bg_hex}; color: {text_color}; "
            f"border: 1px solid {border_color}; border-radius: 4px; padding: 4px 10px;"
        )
        was_updating = self._updating_controls
        self._updating_controls = True
        try:
            idx = self.bg_combo.findData(bg_hex)
            if idx < 0:
                idx = self.bg_combo.findData("__custom__")
            if idx >= 0:
                self.bg_combo.setCurrentIndex(idx)
        finally:
            self._updating_controls = was_updating

    def _on_bg_combo_changed(self) -> None:
        if self._updating_controls:
            return
        data = str(self.bg_combo.currentData() or "")
        if data == "__custom__":
            self._on_pick_background_color()
            return
        if data:
            self.set_background_color(data)

    def _on_pick_background_color(self) -> None:
        current = QColor(resolve_background_color(self._options.background_color))
        chosen = QColorDialog.getColor(current, self, "选择背景颜色 / Select Background Color")
        if chosen.isValid():
            self.set_background_color(chosen.name())
        else:
            self._sync_bg_controls()

    def _on_filter_widget_changed(self) -> None:
        if self._updating_controls:
            return
        checked_stories: list[str] = []
        total_stories = self.story_list.count()
        for i in range(total_stories):
            item = self.story_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                checked_stories.append(str(item.data(Qt.ItemDataRole.UserRole) or ""))

        if total_stories == 0 or len(checked_stories) == total_stories:
            stories: list[str] = []
        elif checked_stories:
            stories = checked_stories
        else:
            stories = ["__NONE__"]

        checked_roles = [k for k, cb in self.role_checks.items() if cb.isChecked()]
        if len(checked_roles) == len(self.role_checks):
            roles: list[str] = []
        elif checked_roles:
            roles = checked_roles
        else:
            roles = ["__NONE__"]

        sec_id = str(self.section_combo.currentData() or "")
        section_ids = [sec_id] if sec_id else []

        self._filter = self._filter.model_copy(
            update={
                "stories": stories,
                "roles": roles,
                "section_ids": section_ids,
            }
        )
        self.refresh_scene()

    def _on_reset_filter(self) -> None:
        self._selected_object = None
        if hasattr(self, "workbench_panel"):
            self._updating_controls = True
            try:
                self.workbench_panel.clip_enable_check.setChecked(False)
                for key, val in (
                    ("x_min", 0),
                    ("x_max", 100),
                    ("y_min", 0),
                    ("y_max", 100),
                    ("z_min", 0),
                    ("z_max", 100),
                ):
                    self.workbench_panel.clip_spins[key].setValue(val)
            finally:
                self._updating_controls = False
        self.set_filter(ViewerFilter())

    # ------------------------------------------------------------------
    # Dialog Actions & VTK Picking
    # ------------------------------------------------------------------

    def _on_open_dialog(self) -> None:
        start_dir = str(self._model_path.parent) if self._model_path is not None else ""
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "打开 USM 模型文件",
            start_dir,
            "USM JSON (*.json);;All Files (*)",
        )
        if not path_str:
            return
        try:
            self.load_model(load_usm(path_str), path=path_str)
        except Exception as exc:
            QMessageBox.critical(self, "加载失败", str(exc))

    def _on_export_screenshot_dialog(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出截图", "viewer_snapshot.png", "PNG Images (*.png)"
        )
        if path_str:
            self.export_screenshot(path_str)

    def _on_export_multiview_dialog(self) -> None:
        if self._model is None:
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出四视图", "viewer_multiview.png", "PNG Images (*.png)"
        )
        if not path_str:
            return
        render_mod = _import_optional("structai.viewer.render")
        if render_mod is not None and hasattr(render_mod, "render_multiview_grid"):
            _call_with_supported_kwargs(
                render_mod.render_multiview_grid,
                self._model,
                path_str,
                options=self._options,
                flt=self._filter,
            )

    def _on_export_animation_dialog(self) -> None:
        if self._model is None:
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出变形动画", "viewer_deformed.mp4", "MP4 Video (*.mp4)"
        )
        if not path_str:
            return
        render_mod = _import_optional("structai.viewer.render")
        if render_mod is not None and hasattr(render_mod, "render_deformed_animation"):
            _call_with_supported_kwargs(
                render_mod.render_deformed_animation,
                self._model,
                path_str,
                options=self._options,
                flt=self._filter,
            )

    def _install_vtk_pick_observer(self) -> None:
        iren = getattr(self.plotter, "iren", None)
        if iren is None:
            return
        iren.add_observer("LeftButtonPressEvent", self._on_vtk_left_press)
        iren.add_observer("LeftButtonReleaseEvent", self._on_vtk_left_release)

    def _on_vtk_left_press(self, obj: Any, _event: str) -> None:
        try:
            self._press_pos = tuple(obj.GetEventPosition())
        except Exception:
            self._press_pos = None

    def _on_vtk_left_release(self, obj: Any, _event: str) -> None:
        if self._press_pos is None or self._model is None or self._scene is None:
            return
        try:
            x, y = obj.GetEventPosition()
        except Exception:
            return
        if abs(x - self._press_pos[0]) > 4 or abs(y - self._press_pos[1]) > 4:
            return

        picking_mod = _import_optional("structai.viewer.picking")
        if picking_mod is None or not hasattr(picking_mod, "resolve_pick_from_cell"):
            return

        from vtkmodules.vtkRenderingCore import vtkCellPicker

        picker = vtkCellPicker()
        picker.SetTolerance(0.005)
        if not picker.Pick(x, y, 0, self.plotter.renderer):
            return
        actor = picker.GetActor()
        if actor is None:
            return

        actor_name = ""
        for name, candidate in self.plotter.renderer.actors.items():
            if candidate is actor:
                actor_name = str(name)
                break

        actor_kind = _infer_actor_kind(actor_name)
        cell_or_point = picker.GetPointId() if actor_kind == "nodes_cloud" else picker.GetCellId()
        if cell_or_point is None or cell_or_point < 0:
            return

        world_pt = tuple(float(v) for v in picker.GetPickPosition())
        evt = picking_mod.resolve_pick_from_cell(
            self._model,
            self._scene,
            actor_kind,
            int(cell_or_point),
            world_point=world_pt,
            case_name=self._options.case_name,
        )
        self.handle_pick_event(evt)

    # ------------------------------------------------------------------
    # Manual Workbench Operations (Edit, Focus, Clip, VTU & Solvers)
    # ------------------------------------------------------------------

    def _sync_after_model_edit(self, note: str) -> None:
        if self.edit_session is None:
            return
        self._model = self.edit_session.model
        cases = _safe_available_cases(self._model)
        self._populate_model_controls(cases)
        self.workbench_panel.sync_from_model(self._model)
        self._sync_filter_widgets()
        self._sync_controls_from_options()
        self._update_window_title()
        self.refresh_scene()
        self.log_message(note)

    def _render_focus_highlight(
        self,
        object_type: str,
        object_id: str,
        *,
        move_camera: bool = True,
    ) -> tuple[float, float, float] | None:
        if self._model is None:
            return None
        node_map = {n.id: n for n in self._model.nodes}
        span = model_characteristic_span(compute_model_bounds(self._model))
        center: tuple[float, float, float] | None = None
        highlight_mesh: pv.PolyData | None = None

        if object_type == "member":
            mem = next((m for m in self._model.members if m.id == object_id), None)
            if mem is not None and mem.i_node in node_map and mem.j_node in node_map:
                p1 = np.asarray(node_map[mem.i_node].xyz, dtype=np.float64)
                p2 = np.asarray(node_map[mem.j_node].xyz, dtype=np.float64)
                mid = 0.5 * (p1 + p2)
                center = (float(mid[0]), float(mid[1]), float(mid[2]))
                highlight_mesh = pv.PolyData(
                    np.vstack([p1, p2]), lines=np.array([2, 0, 1], dtype=np.int64)
                )
        elif object_type == "node":
            node = node_map.get(object_id)
            if node is not None:
                center = node.xyz
                highlight_mesh = pv.Sphere(radius=max(0.03 * span, 0.15), center=center)
        elif object_type == "area":
            area = next((a for a in self._model.areas if a.id == object_id), None)
            if area is not None:
                pts = [
                    np.asarray(node_map[nid].xyz, dtype=np.float64)
                    for nid in area.node_ids
                    if nid in node_map
                ]
                if pts:
                    cen = np.mean(pts, axis=0)
                    center = (float(cen[0]), float(cen[1]), float(cen[2]))
                    highlight_mesh = pv.Sphere(radius=max(0.035 * span, 0.2), center=center)

        if highlight_mesh is not None:
            self.plotter.add_mesh(
                highlight_mesh,
                color="#f59e0b",
                line_width=8.0,
                pickable=False,
                name="focus_highlight",
            )
            if move_camera and center is not None:
                try:
                    self.plotter.camera.focal_point = center
                    self.plotter.render()
                except Exception:
                    pass
        return center

    def focus_object(self, object_type: str = "", object_id: str = "") -> bool:
        """Select, highlight, inspect, and focus the camera on a structural object."""
        if self._model is None or not object_id:
            return False
        target_id = object_id.strip()
        resolved_type = object_type.strip().lower()
        if not resolved_type:
            if any(m.id == target_id for m in self._model.members):
                resolved_type = "member"
            elif any(n.id == target_id for n in self._model.nodes):
                resolved_type = "node"
            elif any(a.id == target_id for a in self._model.areas):
                resolved_type = "area"
            else:
                return False

        center = self._render_focus_highlight(resolved_type, target_id, move_camera=True)
        if center is None:
            return False

        story = ""
        role = ""
        section_id = ""
        material_id = ""
        metrics: dict[str, float | str] = {}
        if resolved_type == "member":
            mem = next(m for m in self._model.members if m.id == target_id)
            role = mem.role
            section_id = mem.section_id
            sec = next((s for s in self._model.sections if s.id == mem.section_id), None)
            material_id = sec.material_id if sec else ""
            node_map = {n.id: n for n in self._model.nodes}
            p1 = np.asarray(node_map[mem.i_node].xyz, dtype=np.float64)
            p2 = np.asarray(node_map[mem.j_node].xyz, dtype=np.float64)
            metrics["length_m"] = float(np.linalg.norm(p2 - p1))
        elif resolved_type == "node":
            role = "joint"
            node = next(n for n in self._model.nodes if n.id == target_id)
            metrics["restrained"] = "Yes" if any(node.restraint) else "No"
        elif resolved_type == "area":
            area = next(a for a in self._model.areas if a.id == target_id)
            role = area.type
            section_id = area.section_id or ""
            material_id = area.material_id
            metrics["thickness_m"] = float(area.thickness)

        evt = PickEvent(
            object_type=resolved_type,  # type: ignore[arg-type]
            object_id=target_id,
            label=target_id,
            role=role,
            section_id=section_id,
            material_id=material_id,
            story=story,
            world_point=center,
            metrics=metrics,
        )
        self.handle_pick_event(evt)
        self.log_message(f"Focused {resolved_type} '{target_id}'.")
        return True

    def _selected_member_ids(self) -> list[str]:
        if self._last_pick is not None and self._last_pick.object_type == "member":
            return [self._last_pick.object_id]
        typed = self.workbench_panel.search_edit.text().strip() if hasattr(self, "workbench_panel") else ""
        if typed and self._model is not None and any(m.id == typed for m in self._model.members):
            return [typed]
        return []

    def _selected_node_ids(self) -> list[str]:
        if self._last_pick is not None and self._last_pick.object_type == "node":
            return [self._last_pick.object_id]
        typed = self.workbench_panel.search_edit.text().strip() if hasattr(self, "workbench_panel") else ""
        if typed and self._model is not None and any(n.id == typed for n in self._model.nodes):
            return [typed]
        return []

    def isolate_selected(self) -> SceneBuildResult | None:
        """Show only the currently selected member or area."""
        if self._last_pick is None or self._last_pick.object_type not in ("member", "area"):
            return None
        if self._last_pick.object_type == "member":
            self._filter.member_ids = [self._last_pick.object_id]
            self._filter.area_ids = ["__NONE__"]
        else:
            self._filter.area_ids = [self._last_pick.object_id]
            self._filter.member_ids = ["__NONE__"]
        self.log_message(f"Isolated {self._last_pick.object_type} '{self._last_pick.object_id}'.")
        return self.refresh_scene()

    def hide_selected(self) -> SceneBuildResult | None:
        """Hide the currently selected member or area from the viewport."""
        if self._last_pick is None or self._last_pick.object_type not in ("member", "area"):
            return None
        if self._last_pick.object_type == "member":
            if self._last_pick.object_id not in self._filter.hidden_member_ids:
                self._filter.hidden_member_ids.append(self._last_pick.object_id)
        else:
            if self._last_pick.object_id not in self._filter.hidden_area_ids:
                self._filter.hidden_area_ids.append(self._last_pick.object_id)
        self.log_message(f"Hid {self._last_pick.object_type} '{self._last_pick.object_id}'.")
        self.handle_pick_event(PickEvent())
        return self.refresh_scene()

    def show_all_objects(self) -> SceneBuildResult | None:
        """Clear isolation, hidden lists, and clip box to restore full visibility."""
        self._on_reset_filter()
        self.log_message("Restored visibility of all structural objects.")
        return self._scene

    def set_clip_box(
        self,
        clip_box: tuple[float, float, float, float, float, float] | None,
    ) -> SceneBuildResult | None:
        """Set or clear the 3D clipping bounding box (in meters) and rebuild scene."""
        self._filter = self._filter.model_copy(update={"clip_box": clip_box})
        return self.refresh_scene()

    def apply_section_to_selected(
        self,
        section_spec: str,
        role: str | None = None,
        *,
        member_ids: list[str] | None = None,
    ) -> bool:
        """Assign a section (and optionally role) to selected or explicit members."""
        if self.edit_session is None:
            return False
        targets = member_ids if member_ids is not None else self._selected_member_ids()
        if not targets:
            self.log_message("No member selected for section assignment.")
            return False
        changed = self.edit_session.assign_member_section(targets, section_spec)
        if role:
            self.edit_session.assign_member_role(targets, role)
        if changed > 0:
            self._sync_after_model_edit(
                f"Assigned section '{section_spec}' to {changed} member(s)."
            )
            return True
        return False

    def apply_restraint_to_selected(
        self,
        restraint: tuple[bool, bool, bool, bool, bool, bool],
        *,
        node_ids: list[str] | None = None,
    ) -> bool:
        """Assign 6-DOF nodal support restraints to selected or explicit nodes."""
        if self.edit_session is None:
            return False
        targets = node_ids if node_ids is not None else self._selected_node_ids()
        if not targets:
            self.log_message("No node selected for restraint assignment.")
            return False
        changed = self.edit_session.assign_node_restraint(targets, restraint)
        if changed > 0:
            self._sync_after_model_edit(f"Updated support restraint on {changed} node(s).")
            return True
        return False

    def apply_releases_to_selected(
        self,
        releases_i: tuple[bool, ...],
        releases_j: tuple[bool, ...],
        *,
        member_ids: list[str] | None = None,
    ) -> bool:
        """Assign member end-release 6-DOF flags to selected or explicit members."""
        if self.edit_session is None:
            return False
        targets = member_ids if member_ids is not None else self._selected_member_ids()
        if not targets:
            self.log_message("No member selected for end release assignment.")
            return False
        changed = self.edit_session.assign_member_releases(targets, releases_i, releases_j)
        if changed > 0:
            self._sync_after_model_edit(f"Updated end releases on {changed} member(s).")
            return True
        return False

    def apply_point_load_to_selected(
        self,
        pattern: str,
        forces: tuple[float, ...],
        *,
        node_id: str | None = None,
    ) -> bool:
        """Apply a nodal ``PointLoad`` (kN) to the selected or explicit node."""
        if self.edit_session is None:
            return False
        targets = [node_id] if node_id is not None else self._selected_node_ids()
        if not targets or not targets[0]:
            self.log_message("No node selected for point load assignment.")
            return False
        self.edit_session.add_point_load(targets[0], pattern, forces)
        self._sync_after_model_edit(f"Applied point load ({pattern}) on node '{targets[0]}'.")
        return True

    def undo_edit(self) -> bool:
        """Undo the latest manual model edit in ``ModelEditSession``."""
        if self.edit_session is None or not self.edit_session.undo():
            return False
        self._sync_after_model_edit("Undid last model edit.")
        return True

    def redo_edit(self) -> bool:
        """Redo a previously undone manual model edit in ``ModelEditSession``."""
        if self.edit_session is None or not self.edit_session.redo():
            return False
        self._sync_after_model_edit("Redid model edit.")
        return True

    def save_model(self, path: str | Path | None = None) -> Path:
        """Save the current edited USM model to disk and return the saved path."""
        if self.edit_session is None:
            raise RuntimeError("No active model loaded to save.")
        target = Path(path) if path is not None else self._model_path
        if target is None:
            raise ValueError("Specify an output path to save the USM model.")
        saved = self.edit_session.save(target)
        self._model_path = saved
        self._update_window_title()
        self.log_message(f"Saved USM model to {saved}")
        return saved

    def run_code_check_interactive(self) -> Any:
        """Run GB 50017 / GB 50011 / GB 50010 code checks and populate the workbench table."""
        if self._model is None:
            return None
        from structai.codes import run_code_checks

        report = run_code_checks(self._model)
        self._last_code_report = report
        self.workbench_panel.populate_code_table(report)
        self.right_tabs.setCurrentWidget(self.workbench_panel)
        self.workbench_panel.tabs.setCurrentIndex(2)
        self.log_message(
            f"Code check complete: {report.overall_status.value} "
            f"(exceedances={len(report.exceedances)}, counts={report.counts})."
        )
        return report

    def load_vtu_file(self, vtu_path: str | Path, scalar: str = "Mises_MPa") -> bool:
        """Render an Abaqus ``.vtu`` submodel mesh directly inside the central VTK viewport."""
        from structai.viewer.submodel import _warp_submodel, load_vtu_mesh

        mesh = load_vtu_mesh(vtu_path)
        mesh_disp = _warp_submodel(mesh, None)
        bg_hex = resolve_background_color(self._options.background_color)
        light_bg = is_light_background(bg_hex)

        self.plotter.clear_actors() if hasattr(self.plotter, "clear_actors") else self.plotter.clear()
        self.plotter.set_background(bg_hex)

        chosen_scalar = scalar
        if chosen_scalar not in mesh_disp.cell_data and chosen_scalar not in mesh_disp.point_data:
            for cand in ("Mises_MPa", "U_mag_mm", "PEEQ"):
                if cand in mesh_disp.cell_data or cand in mesh_disp.point_data:
                    chosen_scalar = cand
                    break
            else:
                chosen_scalar = ""

        if chosen_scalar:
            cmap = (
                "turbo"
                if chosen_scalar == "Mises_MPa"
                else ("plasma" if chosen_scalar == "PEEQ" else "viridis")
            )
            self.plotter.add_mesh(
                mesh_disp,
                scalars=chosen_scalar,
                cmap=cmap,
                show_edges=True,
                edge_color="#64748b" if light_bg else "#1e293b",
                scalar_bar_args={
                    "title": chosen_scalar,
                    "color": "#0f172a" if light_bg else "#e2e8f0",
                    "vertical": True,
                },
                name="vtu_submodel",
            )
        else:
            self.plotter.add_mesh(mesh_disp, show_edges=True, name="vtu_submodel")

        self.plotter.add_axes()
        self.plotter.reset_camera()
        self._vtu_active_path = Path(vtu_path)
        self.workbench_panel.exit_vtu_btn.setEnabled(True)
        self.log_message(f"Loaded Abaqus VTU '{self._vtu_active_path.name}' ({chosen_scalar or 'geometry'}).")
        return True

    def exit_vtu_mode(self) -> None:
        """Return from local Abaqus VTU view back to the global USM structural scene."""
        self._vtu_active_path = None
        self.workbench_panel.exit_vtu_btn.setEnabled(False)
        self.refresh_scene()
        self.log_message("Returned to global USM model view.")

    # Workbench UI slots
    def _on_locate_clicked(self) -> None:
        target = self.workbench_panel.search_edit.text().strip()
        if target and not self.focus_object("", target):
            self.log_message(f"Object ID '{target}' not found in model.")

    def _on_apply_section_clicked(self) -> None:
        sec_text = self.workbench_panel.edit_section_combo.currentText().strip()
        role_val = str(self.workbench_panel.edit_role_combo.currentData() or "") or None
        try:
            self.apply_section_to_selected(sec_text, role=role_val)
        except Exception as exc:
            self.log_message(f"Section assign error: {exc}")

    def _on_apply_restraint_clicked(self) -> None:
        self.apply_restraint_to_selected(self.workbench_panel.current_restraint_dof6())

    def _on_apply_release_clicked(self) -> None:
        ri, rj = self.workbench_panel.current_release_pair()
        self.apply_releases_to_selected(ri, rj)

    def _on_apply_load_clicked(self) -> None:
        pat = self.workbench_panel.load_pattern_combo.currentText().strip() or "DEAD"
        forces = (
            float(self.workbench_panel.fx_spin.value()),
            float(self.workbench_panel.fy_spin.value()),
            float(self.workbench_panel.fz_spin.value()),
            0.0,
            0.0,
            0.0,
        )
        self.apply_point_load_to_selected(pat, forces)

    def _on_clear_load_clicked(self) -> None:
        if self.edit_session is None:
            return
        targets = self._selected_node_ids()
        if not targets:
            self.log_message("No node selected to clear loads.")
            return
        removed = self.edit_session.clear_node_loads(targets[0])
        if removed > 0:
            self._sync_after_model_edit(f"Cleared {removed} load(s) on '{targets[0]}'.")

    def _on_validate_clicked(self) -> None:
        if self.edit_session is None:
            return
        issues = self.edit_session.validate()
        if not issues:
            self.log_message("USM validation passed: 0 issues.")
        else:
            self.log_message(f"USM validation found {len(issues)} issue(s): {issues[0]}")

    def _on_save_usm_action(self) -> None:
        if self._model_path is None:
            self._on_save_as_dialog()
            return
        self.save_model(self._model_path)

    def _on_save_as_dialog(self) -> None:
        if self.edit_session is None:
            return
        start_dir = str(self._model_path) if self._model_path is not None else "edited_model.json"
        path_str, _ = QFileDialog.getSaveFileName(
            self, "保存 USM 模型", start_dir, "USM JSON (*.json)"
        )
        if path_str:
            self.save_model(path_str)

    def _on_open_vtu_dialog(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "打开 Abaqus VTU 结果文件", "", "VTK UnstructuredGrid (*.vtu);;All Files (*)"
        )
        if path_str:
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(path_str, scalar=scalar)

    def _on_vtu_scalar_changed(self) -> None:
        if self._vtu_active_path is not None and self._vtu_active_path.is_file():
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(self._vtu_active_path, scalar=scalar)

    def _on_clip_controls_changed(self) -> None:
        if self._updating_controls or self._model is None:
            return
        if not self.workbench_panel.clip_enable_check.isChecked():
            self.set_clip_box(None)
            return
        xmin, xmax, ymin, ymax, zmin, zmax = compute_model_bounds(self._model)
        dx, dy, dz = max(xmax - xmin, 1e-6), max(ymax - ymin, 1e-6), max(zmax - zmin, 1e-6)
        sp = self.workbench_panel.clip_spins
        x0, x1 = sorted((sp["x_min"].value() / 100.0, sp["x_max"].value() / 100.0))
        y0, y1 = sorted((sp["y_min"].value() / 100.0, sp["y_max"].value() / 100.0))
        z0, z1 = sorted((sp["z_min"].value() / 100.0, sp["z_max"].value() / 100.0))
        box = (
            xmin + x0 * dx,
            xmin + x1 * dx,
            ymin + y0 * dy,
            ymin + y1 * dy,
            zmin + z0 * dz,
            zmin + z1 * dz,
        )
        self.set_clip_box(box)

    def _on_reset_clip_clicked(self) -> None:
        self._updating_controls = True
        try:
            self.workbench_panel.clip_enable_check.setChecked(False)
            for key, val in (
                ("x_min", 0),
                ("x_max", 100),
                ("y_min", 0),
                ("y_max", 100),
                ("z_min", 0),
                ("z_max", 100),
            ):
                self.workbench_panel.clip_spins[key].setValue(val)
        finally:
            self._updating_controls = False
        self.set_clip_box(None)

    def _on_style_controls_changed(self) -> None:
        if self._updating_controls:
            return
        self._options.line_width = float(self.workbench_panel.line_width_spin.value())
        self._options.area_opacity = float(self.workbench_panel.area_opacity_slider.value()) / 100.0
        self.refresh_scene()

    def _launch_background_task(
        self,
        label: str,
        fn: Any,
        on_success: Any,
    ) -> None:
        self.log_message(f"Starting {label}...")
        worker = BackgroundTaskWorker(fn, self)
        self._active_workers.append(worker)

        def _cleanup() -> None:
            if worker in self._active_workers:
                self._active_workers.remove(worker)
            worker.deleteLater()

        worker.succeeded.connect(lambda res: (on_success(res), _cleanup()))
        worker.failed.connect(lambda err: (self.log_message(f"{label} failed: {err}"), _cleanup()))
        worker.start()

    def _ensure_saved_usm_path(self) -> Path:
        if self._model is None:
            raise RuntimeError("No USM model loaded.")
        out = self._model_path or Path(r"C:\Temp\structai_run\workbench_input.json")
        if self.edit_session is not None and (self.edit_session.dirty or self._model_path is None):
            out = self.save_model(out)
        return out

    def _on_run_etabs_clicked(self) -> None:
        try:
            usm_in = self._ensure_saved_usm_path()
        except Exception as exc:
            self.log_message(f"ETABS solve aborted: {exc}")
            return
        usm_out = usm_in.with_name(f"{usm_in.stem}_results.json")

        def _task() -> tuple[Path, Any]:
            from structai.runners import EtabsCliRunner

            summary = EtabsCliRunner().run(usm_in, usm_out)
            return usm_out, summary

        def _done(payload: tuple[Path, Any]) -> None:
            out_path, summary = payload
            self.load_model(load_usm(out_path), path=out_path)
            eq_ok = getattr(summary.equilibrium, "all_balanced", "N/A")
            self.log_message(f"ETABS solve completed -> {out_path} (equilibrium ok={eq_ok})")

        self._launch_background_task("ETABS analysis", _task, _done)

    def _on_handoff_clicked(self) -> None:
        if self._model is None:
            return
        from structai.abaqus import extract_joint_handoff, save_handoff_spec, select_critical_joint

        target_node = (
            self._last_pick.object_id
            if (self._last_pick is not None and self._last_pick.object_type == "node")
            else select_critical_joint(self._model, self._options.case_name)
        )
        spec = extract_joint_handoff(self._model, target_node, self._options.case_name)
        out_dir = (self._model_path.parent if self._model_path else Path("output")) / "abaqus"
        handoff_path = save_handoff_spec(spec, out_dir / f"handoff_{spec.node_id}.json")
        self._last_handoff_path = handoff_path
        self.focus_object("node", spec.node_id)
        self.log_message(
            f"Joint handoff '{spec.node_id}' ({spec.joint_type.value}) "
            f"residual={spec.equilibrium.residual_force_ratio:.2e} -> {handoff_path}"
        )

    def _on_run_abaqus_clicked(self) -> None:
        if self._model is None:
            return
        from structai.abaqus import (
            AbaqusJointRunner,
            extract_joint_handoff,
            select_critical_joint,
        )

        target_node = (
            self._last_pick.object_id
            if (self._last_pick is not None and self._last_pick.object_type == "node")
            else select_critical_joint(self._model, self._options.case_name)
        )
        spec = extract_joint_handoff(self._model, target_node, self._options.case_name)
        out_dir = (
            (self._model_path.parent if self._model_path else Path("output"))
            / "abaqus"
            / f"{spec.node_id}_{spec.case_name}"
        )

        def _task() -> Any:
            return AbaqusJointRunner().run(spec, out_dir)

        def _done(res: Any) -> None:
            self._last_abaqus_result = res
            self.load_vtu_file(res.vtu_path, scalar="Mises_MPa")
            self.log_message(
                f"Abaqus 2025 converged in {res.elapsed_s:.1f}s: "
                f"max_mises={res.summary.max_mises_mpa:.1f} MPa"
            )

        self._launch_background_task(f"Abaqus 2025 solve ({spec.node_id})", _task, _done)

    def _on_build_report_clicked(self) -> None:
        if self._model is None:
            return
        out_dir = (self._model_path.parent if self._model_path else Path("output")) / "reports"
        model_snap = self._model.model_copy(deep=True)
        code_rep = self._last_code_report
        abq_res = self._last_abaqus_result
        jgj7 = getattr(abq_res, "jgj7_report", None) if abq_res is not None else None

        def _task() -> Any:
            from structai.report import generate_calculation_book

            return generate_calculation_book(
                model_snap,
                out_dir,
                code_report=code_rep,
                jgj7_report=jgj7,
                auto_render=True,
                background_color="white",
            )

        def _done(bundle: Any) -> None:
            self.log_message(f"Calculation book saved: {bundle.docx_path}")

        self._launch_background_task("Calculation book export", _task, _done)

    # ------------------------------------------------------------------
    # Optional IPC Integration
    # ------------------------------------------------------------------

    def _init_ipc(self) -> None:
        ipc_mod = _import_optional("structai.viewer.ipc")
        if ipc_mod is None or not hasattr(ipc_mod, "ViewerIpcBridge"):
            return
        try:
            self._ipc_bridge = ipc_mod.ViewerIpcBridge()
            start_fn = getattr(self._ipc_bridge, "start", None)
            if callable(start_fn):
                start_fn()
        except Exception:
            self._ipc_bridge = None
            return

        self._ipc_timer = QTimer(self)
        self._ipc_timer.setInterval(100)
        self._ipc_timer.timeout.connect(self._poll_ipc_commands)
        self._ipc_timer.start()

    def _poll_ipc_commands(self) -> None:
        if self._ipc_bridge is None:
            return
        for method_name in ("drain_commands", "poll_commands", "pop_commands"):
            fn = getattr(self._ipc_bridge, method_name, None)
            if callable(fn):
                for cmd in fn() or ():
                    self._apply_ipc_command(cmd)
                return

        for method_name in ("pop_command", "poll", "receive"):
            fn = getattr(self._ipc_bridge, method_name, None)
            if callable(fn):
                cmd = fn()
                if cmd is not None:
                    self._apply_ipc_command(cmd)
                return

    def _apply_ipc_command(self, cmd: Any) -> None:
        action = getattr(cmd, "action", getattr(cmd, "command", ""))
        payload = getattr(cmd, "payload", {}) or {}
        if action == "set_mode" and "mode" in payload:
            self.set_mode(payload["mode"])
        elif action == "set_case" and "case_name" in payload:
            self.set_case(str(payload["case_name"]))
        elif action == "set_camera" and "preset" in payload:
            self.set_camera(payload["preset"])
        elif action == "set_filter":
            self.set_filter(ViewerFilter.model_validate(payload))
        elif action == "screenshot" and "output_path" in payload:
            self.export_screenshot(payload["output_path"])

    def _publish_ipc_event(self, evt: Any) -> None:
        if self._ipc_bridge is None:
            return
        for method_name in ("publish", "emit", "send_event"):
            fn = getattr(self._ipc_bridge, method_name, None)
            if callable(fn):
                try:
                    fn(evt)
                except Exception:
                    pass
                return

    def _emit_ipc_state(self) -> None:
        if self._ipc_bridge is None:
            return
        ipc_mod = _import_optional("structai.viewer.ipc")
        if ipc_mod is None or not hasattr(ipc_mod, "ViewerEvent"):
            return
        self._publish_ipc_event(
            ipc_mod.ViewerEvent(
                event_type="scene_updated",
                payload={
                    "mode": self._options.mode.value,
                    "case_name": self._options.case_name,
                },
            )
        )


def launch_viewer(
    model: UsmModel | None = None,
    model_path: str | Path | None = None,
    *,
    initial_options: DisplayOptions | None = None,
    initial_filter: ViewerFilter | None = None,
    enable_ipc: bool = False,
    headless_test: bool = False,
    title: str | None = None,
    argv: list[str] | None = None,
) -> int:
    """Create/reuse ``QApplication``, open ``StructAIViewerWindow``, and run event loop."""
    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    window = StructAIViewerWindow(
        model=model,
        model_path=model_path,
        initial_options=initial_options,
        initial_filter=initial_filter,
        enable_ipc=enable_ipc,
        headless_test=headless_test,
    )
    if title:
        window.setWindowTitle(title)
    window.show()
    return int(app.exec())


__all__ = ["StructAIViewerWindow", "launch_viewer"]
