"""PySide6 desktop 3D engineering viewer for StructAI USM models."""

from __future__ import annotations

import inspect
import math
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pyvista as pv
from PySide6.QtCore import QEvent, QSettings, QSize, Qt, QTimer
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
    QSlider,
    QSpinBox,
    QStackedWidget,
    QStatusBar,
    QStyle,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel, UsmResults, load_usm
from structai.viewer.edit_actions import EditActionsMixin
from structai.viewer.editor import ModelEditSession
from structai.viewer.multi_viewport import MultiViewportGrid
from structai.viewer.panels_p2 import ModelTreePanel, PlanElevationPanel, ResultsTablePanel
from structai.viewer.solve_actions import SolveActionsMixin
from structai.viewer.state import (
    CameraPreset,
    ColorBy,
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
from structai.viewer.tasks import TaskController
from structai.viewer.workbench import ManualOpsPanel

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
    border: none;
    border-bottom: 1px solid #253042;
    spacing: 4px;
    padding: 4px;
}
QToolButton {
    background-color: #1c2636;
    color: #dbe4ef;
    border: 1px solid #2b384d;
    border-radius: 6px;
    padding: 4px 8px;
}
QToolButton:hover {
    background-color: rgba(56, 189, 248, 0.20);
    border-color: #38bdf8;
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
    padding: 6px;
    border-bottom: 1px solid #253042;
    font-weight: 600;
}
QGroupBox {
    background-color: #161e2b;
    border: 1px solid #253042;
    border-radius: 8px;
    margin-top: 14px;
    padding: 10px 8px 8px 8px;
    padding-top: 6px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
    color: #7dd3fc;
    font-weight: 600;
}
QFrame#analysisStrip {
    background-color: #161e2b;
    border-bottom: 1px solid #253042;
}
QFrame#animationBar {
    background-color: #161e2b;
    border-top: 1px solid #253042;
}
QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QLineEdit, QPlainTextEdit, QTableWidget {
    background-color: #0f141c;
    color: #e6edf3;
    border: 1px solid #2b384d;
    border-radius: 5px;
    padding: 2px 6px;
}
QComboBox, QSpinBox, QDoubleSpinBox {
    min-height: 22px;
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
    padding: 6px 12px;
    border: 1px solid #253042;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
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
    border-radius: 6px;
    padding: 4px 10px;
}
QPushButton:hover {
    background-color: #293952;
    border-color: #38bdf8;
}
QSlider::groove:horizontal {
    height: 4px;
    border-radius: 2px;
    background-color: #253042;
}
QSlider::sub-page:horizontal {
    background-color: #38bdf8;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    width: 14px;
    margin: -6px 0;
    border-radius: 7px;
    background-color: #38bdf8;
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
    border: none;
    border-bottom: 1px solid #cbd5e1;
    spacing: 4px;
    padding: 4px;
}
QToolButton {
    background-color: #ffffff;
    color: #1e293b;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 4px 8px;
}
QToolButton:hover {
    background-color: rgba(2, 132, 199, 0.16);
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
    padding: 6px;
    border-bottom: 1px solid #cbd5e1;
    font-weight: 600;
}
QGroupBox {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    margin-top: 14px;
    padding: 10px 8px 8px 8px;
    padding-top: 6px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
    color: #0369a1;
    font-weight: 600;
}
QFrame#analysisStrip {
    background-color: #f1f5f9;
    border-bottom: 1px solid #cbd5e1;
}
QFrame#animationBar {
    background-color: #f1f5f9;
    border-top: 1px solid #cbd5e1;
}
QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QLineEdit, QPlainTextEdit, QTableWidget {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 5px;
    padding: 2px 6px;
}
QComboBox, QSpinBox, QDoubleSpinBox {
    min-height: 22px;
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
    padding: 6px 12px;
    border: 1px solid #cbd5e1;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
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
    border-radius: 6px;
    padding: 4px 10px;
}
QPushButton:hover {
    background-color: #e2e8f0;
    border-color: #0284c7;
}
QSlider::groove:horizontal {
    height: 4px;
    border-radius: 2px;
    background-color: #cbd5e1;
}
QSlider::sub-page:horizontal {
    background-color: #0284c7;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    width: 14px;
    margin: -6px 0;
    border-radius: 7px;
    background-color: #0284c7;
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

# Display labels for the Abaqus VTU scalars the submodel view understands.
_VTU_SCALAR_LABELS: dict[str, tuple[str, str]] = {
    "Mises_MPa": ("Mises 应力", "MPa"),
    "U_mag_mm": ("位移幅值", "mm"),
    "PEEQ": ("等效塑性应变", ""),
}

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
    if "node" in lowered:
        return "node"
    if "member" in lowered or "solid" in lowered or "line" in lowered or "diagram" in lowered:
        return "member"
    if "area" in lowered:
        return "area"
    return actor_name


class StructAIViewerWindow(SolveActionsMixin, EditActionsMixin, QMainWindow):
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
        self._vtu_last_range: tuple[float, float] | None = None
        self._legend_overlay: Any | None = None
        self._vtu_legend_spec: Any | None = None
        self._orient_widget: Any | None = None
        self._camera_initialized: bool = False
        self._anim_frame: int = 0
        self._anim_frames: int = 24
        self._anim_playing: bool = False
        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self._last_code_report: Any | None = None
        self._last_handoff_path: Path | None = None
        self._last_abaqus_result: Any | None = None
        self._active_workers: list[Any] = []  # legacy alias for tests / plugins
        self._tasks = TaskController(self)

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
        self._tasks.busyChanged.connect(self._on_task_busy_changed)
        self._tasks.taskFailed.connect(
            lambda label, err: self.log_message(f"{label} failed: {err}")
        )
        self._tasks.taskCancelled.connect(lambda label: self.log_message(f"{label} cancelled"))
        self._tasks.taskRejected.connect(
            lambda label: self.log_message(f"{label} 未启动：已有后台任务在运行")
        )
        self._install_task_actions()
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

    # -- colour legend --------------------------------------------------------

    def _install_legend_overlay(self, container: QWidget) -> None:
        """Attach the click-through legend card to the viewport container."""
        overlay_mod = _import_optional("structai.viewer.legend_overlay")
        if overlay_mod is None or not hasattr(overlay_mod, "create_legend_overlay"):
            return
        try:
            overlay = overlay_mod.create_legend_overlay(container)
        except Exception as exc:  # pragma: no cover - degraded GUI
            self.log_message(f"Legend overlay unavailable: {exc}")
            return
        self._legend_overlay = overlay
        container.installEventFilter(self)
        overlay.setGeometry(container.rect())

    def _legend_theme(self) -> str:
        bg_hex = resolve_background_color(self._options.background_color)
        return "light" if is_light_background(bg_hex) else "dark"

    def _current_legend_spec(self) -> Any:
        """Legend spec for whatever the viewport is currently showing."""
        legend_mod = _import_optional("structai.viewer.legend")
        if legend_mod is None:
            return None
        if self._vtu_active_path is not None and self._vtu_legend_spec is not None:
            return self._vtu_legend_spec
        if self._scene is None:
            return None
        return legend_mod.resolve_legend_spec(self._scene, self._options)

    def _update_legend_overlay(self) -> None:
        if self._legend_overlay is None:
            return
        self._legend_overlay.set_legend(self._current_legend_spec(), theme=self._legend_theme())

    def eventFilter(self, obj: Any, event: Any) -> bool:  # noqa: N802 - Qt naming
        if (
            self._legend_overlay is not None
            and obj is getattr(self, "_viewport_container", None)
            and event.type() == QEvent.Type.Resize
        ):
            self._legend_overlay.setGeometry(obj.rect())
        return super().eventFilter(obj, event)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        if self._legend_overlay is not None and self._viewport_container is not None:
            self._legend_overlay.setGeometry(self._viewport_container.rect())

    def _build_filter_dock(self) -> None:
        self.filter_dock = QDockWidget("模型树与过滤 / Model Tree & Filter", self)
        self.filter_dock.setMinimumWidth(250)

        self.left_tabs = QTabWidget(self.filter_dock)
        self.model_tree_panel = ModelTreePanel(self.left_tabs)
        self.model_tree_panel.hiddenMembersChanged.connect(self._on_tree_hidden_changed)
        self.model_tree_panel.isolateMembersRequested.connect(self._on_tree_isolate_requested)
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
        layout.addStretch(1)

        scroll.setWidget(panel)
        self.workbench_panel = ManualOpsPanel(self.right_tabs)
        self.results_table_panel = ResultsTablePanel(self.right_tabs)
        self.results_table_panel.memberSelected.connect(self._on_results_table_member_selected)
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
        self._vtu_last_range = None
        self.stop_animation(refresh=False)
        if hasattr(self, "workbench_panel"):
            self.workbench_panel.exit_vtu_btn.setEnabled(False)
        if path is not None:
            self._model_path = Path(path)
            self._add_recent_file(self._model_path)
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
        if hasattr(self, "model_tree_panel"):
            self.model_tree_panel.sync_from_model(model, set(self._filter.hidden_member_ids))
        if hasattr(self, "plan_elev_panel"):
            self.plan_elev_panel.sync_from_model(model)
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.populate(model, self._options.case_name)
        if hasattr(self, "multi_viewport") and self.multi_viewport.layout_kind != "1x1":
            self.multi_viewport.set_layout_kind(
                self.multi_viewport.layout_kind, model, self._options, self._filter
            )
        self.handle_pick_event(PickEvent())

        self._update_window_title()
        self._update_anim_bar_state()
        self.log_message(
            f"Loaded USM model '{model.meta.project}' "
            f"({len(model.nodes)} nodes, {len(model.members)} members)."
        )
        self._camera_initialized = False
        return self.refresh_scene(reset_camera=True)

    def _update_window_title(self) -> None:
        if self._model is None:
            self.setWindowTitle("StructAI 3D Workbench")
            return
        project = self._model.meta.project or (self._model_path.name if self._model_path else "USM")
        dirty_mark = " *" if (self.edit_session is not None and self.edit_session.dirty) else ""
        self.setWindowTitle(f"StructAI 3D Workbench - {project}{dirty_mark}")

    def set_mode(self, mode: ViewerMode | str) -> SceneBuildResult | None:
        """Switch the active viewer display mode and refresh the scene."""
        self.stop_animation(refresh=False)
        self._options.mode = ViewerMode(mode)
        self._sync_controls_from_options()
        self._update_anim_bar_state()
        return self.refresh_scene()

    def set_case(self, case_name: str) -> SceneBuildResult | None:
        """Switch the active result/load case and refresh the scene."""
        self._options.case_name = case_name
        self._sync_controls_from_options()
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.populate(self._model, case_name)
        return self.refresh_scene()

    def set_color_by(self, color_by: ColorBy | str) -> SceneBuildResult | None:
        """Switch attribute coloring scheme (role/section/material/story/dc_band)."""
        resolved = ColorBy(color_by)
        self._options.color_by = resolved
        if self._options.mode != ViewerMode.MODEL:
            self.stop_animation(refresh=False)
            self._options.mode = ViewerMode.MODEL
        self._sync_controls_from_options()
        self._update_anim_bar_state()
        return self.refresh_scene()

    def set_viewport_layout(self, kind: str) -> None:
        """Switch viewport between ``1x1``, ``1x2``, and ``2x2`` split layouts."""
        resolved = kind if kind in ("1x1", "1x2", "2x2") else "1x1"
        if hasattr(self, "split_combo"):
            was_updating = self._updating_controls
            self._updating_controls = True
            try:
                idx = self.split_combo.findData(resolved)
                if idx >= 0:
                    self.split_combo.setCurrentIndex(idx)
            finally:
                self._updating_controls = was_updating

        if resolved == "1x1":
            self.multi_viewport.set_layout_kind("1x1", self._model, self._options, self._filter)
            self.viewport_stack.setCurrentIndex(0)
            if self._model is not None:
                self.refresh_scene(reset_camera=False)
        else:
            self.stop_animation(refresh=False)
            self.multi_viewport.set_layout_kind(resolved, self._model, self._options, self._filter)
            self.viewport_stack.setCurrentIndex(1)
        self.log_message(f"Switched viewport layout to {resolved}.")

    def set_plan_view(self, story_name: str, z_elev: float, tol: float = 0.5) -> None:
        """One-click story Plan (XY) view with Z-slab clip and parallel projection."""
        if self._model is None:
            return
        if hasattr(self, "viewport_stack") and self.viewport_stack.currentIndex() != 0:
            self.set_viewport_layout("1x1")
        xmin, xmax, ymin, ymax, _zmin, _zmax = compute_model_bounds(self._model)
        pad = 1.0
        self._filter.clip_box = (
            xmin - pad,
            xmax + pad,
            ymin - pad,
            ymax + pad,
            float(z_elev) - float(tol),
            float(z_elev) + float(tol),
        )
        self._options.camera_preset = CameraPreset.TOP
        self.refresh_scene(reset_camera=True)
        try:
            self.plotter.enable_parallel_projection()
            self.plotter.render()
        except Exception:
            pass
        self.log_message(f"Plan view: {story_name} (Z={z_elev:.2f} ± {tol:.2f} m).")

    def set_elevation_view(self, axis_dir: str, coord: float, tol: float = 0.5) -> None:
        """One-click grid-axis Elevation (XZ or YZ) view with parallel projection."""
        if self._model is None:
            return
        if hasattr(self, "viewport_stack") and self.viewport_stack.currentIndex() != 0:
            self.set_viewport_layout("1x1")
        xmin, xmax, ymin, ymax, zmin, zmax = compute_model_bounds(self._model)
        pad = 1.0
        axis = axis_dir.strip().upper()
        if axis == "X":
            self._filter.clip_box = (
                float(coord) - float(tol),
                float(coord) + float(tol),
                ymin - pad,
                ymax + pad,
                zmin - pad,
                zmax + pad,
            )
            self._options.camera_preset = CameraPreset.RIGHT
        else:
            self._filter.clip_box = (
                xmin - pad,
                xmax + pad,
                float(coord) - float(tol),
                float(coord) + float(tol),
                zmin - pad,
                zmax + pad,
            )
            self._options.camera_preset = CameraPreset.FRONT
        self.refresh_scene(reset_camera=True)
        try:
            self.plotter.enable_parallel_projection()
            self.plotter.render()
        except Exception:
            pass
        self.log_message(f"Elevation view: {axis}={coord:.2f} ± {tol:.2f} m.")

    def reset_3d_view(self) -> None:
        """Exit plan/elevation clip view back to full 3D perspective ISO view."""
        self._filter.clip_box = None
        self._options.camera_preset = CameraPreset.ISO
        try:
            self.plotter.disable_parallel_projection()
        except Exception:
            pass
        self.refresh_scene(reset_camera=True)
        self.log_message("Restored full 3D ISO view.")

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

    def _apply_plotter_background(self, color: str) -> None:
        bg_hex = resolve_background_color(color)
        render_mod = _import_optional("structai.viewer.render")
        if render_mod is not None and hasattr(render_mod, "apply_viewport_background"):
            render_mod.apply_viewport_background(
                self.plotter,
                bg_hex,
                gradient=bool(getattr(self._options, "gradient_background", True)),
            )
            return
        self.plotter.set_background(bg_hex)

    def _apply_render_quality(self) -> None:
        if self._headless:
            return
        if getattr(self._options, "anti_aliasing", True):
            try:
                self.plotter.enable_anti_aliasing("ssaa")
            except Exception:
                try:
                    self.plotter.enable_anti_aliasing("fxaa")
                except Exception:
                    pass
        if getattr(self._options, "show_orientation_widget", True) and self._orient_widget is None:
            try:
                self._orient_widget = self.plotter.add_camera_orientation_widget()
            except Exception:
                try:
                    self.plotter.add_axes()
                except Exception:
                    pass

    def set_background_color(self, color: str) -> None:
        """Switch viewport background color and adapt UI/VTK contrast theme."""
        bg_hex = resolve_background_color(color)
        self._options.background_color = bg_hex
        self._apply_bg_theme(bg_hex)
        self._sync_bg_controls()
        try:
            self._apply_plotter_background(bg_hex)
        except Exception:
            pass
        vtu_path = getattr(self, "_vtu_active_path", None)
        if vtu_path is not None and Path(vtu_path).is_file():
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            camera = self.plotter.camera_position
            self.load_vtu_file(vtu_path, scalar=scalar)
            try:
                self.plotter.camera_position = camera
                self.plotter.render()
            except Exception:
                pass
        elif self._model is not None:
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

    def refresh_scene(self, *, reset_camera: bool | None = None) -> SceneBuildResult | None:
        """Rebuild the 3D scene from current model, options, and filter."""
        if self._model is None:
            self._scene = None
            self.plotter.clear()
            self._update_summary_card(None)
            self._update_legend_overlay()
            return None

        should_reset = (not self._camera_initialized) if reset_camera is None else bool(reset_camera)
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
                reset_camera=should_reset,
            )
            if should_reset:
                self._camera_initialized = True
            if self._selected_object is not None:
                self._render_focus_highlight(*self._selected_object, move_camera=False)
            if not self._headless and getattr(self._options, "show_orientation_widget", True) and self._orient_widget is None:
                try:
                    self._orient_widget = self.plotter.add_camera_orientation_widget()
                except Exception:
                    pass
            if not should_reset:
                try:
                    self.plotter.render()
                except Exception:
                    pass

        self._update_summary_card(scene)
        self._update_status_bar(scene)
        self._update_legend_overlay()
        self._update_anim_bar_state()
        if hasattr(self, "multi_viewport") and self.multi_viewport.layout_kind != "1x1":
            self.multi_viewport.refresh_all(
                self._model, self._options, self._filter, reset_camera=should_reset
            )
        self._emit_ipc_state()
        return scene

    def export_screenshot(self, output_path: str | Path) -> Path:
        """Save the current viewport render as a PNG image and return its path."""
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.plotter.render()
        image = np.asarray(self.plotter.screenshot(return_img=True))

        legend_mod = _import_optional("structai.viewer.legend")
        spec = self._current_legend_spec()
        if legend_mod is not None and spec is not None:
            image = legend_mod.draw_legend_pil(
                image,
                spec,
                theme=self._legend_theme(),
                position="top-right",
                top_inset=18,
                bottom_inset=18,
            )

        from PIL import Image as _PILImage

        _PILImage.fromarray(np.ascontiguousarray(image)).save(str(out))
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
        if (
            event.object_type == "member"
            and event.object_id
            and hasattr(self, "results_table_panel")
        ):
            self.results_table_panel.select_member(event.object_id)
        if event.object_type == "node" and event.object_id and hasattr(self, "workbench_panel"):
            wp = self.workbench_panel
            node = (
                next((n for n in self._model.nodes if n.id == event.object_id), None)
                if self._model is not None
                else None
            )
            if node is not None:
                wp.node_x_spin.setValue(float(node.xyz[0]))
                wp.node_y_spin.setValue(float(node.xyz[1]))
                wp.node_z_spin.setValue(float(node.xyz[2]))
            if wp.pick_connect_btn.isChecked():
                first = wp.member_i_edit.text().strip()
                if not first:
                    wp.member_i_edit.setText(event.object_id)
                    self.log_message(f"连杆起点已选: {event.object_id}，请点击终点节点。")
                elif first != event.object_id:
                    wp.member_j_edit.setText(event.object_id)
                    sec = wp.edit_section_combo.currentText().strip()
                    role = str(wp.edit_role_combo.currentData() or "") or "beam"
                    try:
                        self.add_member_between(first, event.object_id, section_spec=sec, role=role)
                    except Exception as exc:
                        self.log_message(f"点选连杆失败: {exc}")
                    wp.member_i_edit.clear()
                    wp.member_j_edit.clear()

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
        """Cancel background tasks, shut down timers/IPC/VTK, and never kill a live solver silently."""
        stopped = self._tasks.shutdown(2000)
        if not stopped:
            label = self._tasks.current_label or "后台任务"
            self.log_message(f"{label} 仍在运行，求解子进程无法安全中断")
            if self._headless:
                event.ignore()
                return
            answer = QMessageBox.question(
                self,
                "后台任务仍在运行",
                f"{label} 尚未结束（商业软件求解进程无法安全中断）。\n"
                "是否放弃等待并关闭窗口？关闭后可在日志目录继续查看该次运行。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        if self._anim_timer.isActive():
            self._anim_timer.stop()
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
        if hasattr(self, "multi_viewport"):
            self.multi_viewport.shutdown()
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
            idx = self.mode_combo.findData(self._options.mode.value)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)

            if hasattr(self, "color_by_combo"):
                cb_idx = self.color_by_combo.findData(self._options.color_by.value)
                if cb_idx >= 0:
                    self.color_by_combo.setCurrentIndex(cb_idx)

            case_idx = self.case_combo.findData(self._options.case_name)
            if case_idx >= 0:
                self.case_combo.setCurrentIndex(case_idx)

            comp_idx = self.component_combo.findData(self._options.force_component.value)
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

            if hasattr(self, "cmap_combo"):
                c_idx = self.cmap_combo.findData(str(self._options.cmap_override or ""))
                if c_idx >= 0:
                    self.cmap_combo.setCurrentIndex(c_idx)
                self.cmap_reverse_check.setChecked(bool(self._options.cmap_reverse))
                self.n_colors_spin.setValue(int(self._options.n_colors))
                self.clim_lock_check.setChecked(bool(self._options.clim_locked))
                self.clim_min_spin.setValue(float(self._options.clim_min))
                self.clim_max_spin.setValue(float(self._options.clim_max))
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
        if mode:
            try:
                self.set_mode(ViewerMode(mode))
            except ValueError:
                pass

    def _on_color_by_combo_changed(self) -> None:
        if self._updating_controls:
            return
        raw = str(self.color_by_combo.currentData() or "")
        if raw:
            try:
                self.set_color_by(ColorBy(raw))
            except ValueError:
                pass

    def _on_split_combo_changed(self) -> None:
        if self._updating_controls:
            return
        kind = str(self.split_combo.currentData() or "1x1")
        self.set_viewport_layout(kind)

    def _on_tree_hidden_changed(self, hidden_ids: list[str]) -> None:
        self._filter.hidden_member_ids = list(hidden_ids)
        self._filter.member_ids = []
        self.refresh_scene(reset_camera=False)

    def _on_tree_isolate_requested(self, member_ids: list[str]) -> None:
        if not member_ids:
            return
        self._filter.member_ids = list(member_ids)
        self._filter.hidden_member_ids = []
        self.refresh_scene(reset_camera=True)
        self.log_message(f"Isolated {len(member_ids)} members from model tree.")

    def _on_results_table_member_selected(self, member_id: str) -> None:
        if not member_id or self._model is None:
            return
        if hasattr(self, "viewport_stack") and self.viewport_stack.currentIndex() != 0:
            self.set_viewport_layout("1x1")
        self.focus_object("member", member_id)

    def _on_case_combo_changed(self) -> None:
        if self._updating_controls:
            return
        case_name = str(self.case_combo.currentData() or self.case_combo.currentText() or "")
        self.set_case(case_name)

    def _on_component_combo_changed(self) -> None:
        if self._updating_controls:
            return
        comp = self.component_combo.currentData()
        if comp:
            try:
                self.set_force_component(ForceComponent(comp))
            except ValueError:
                pass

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

    def _refresh_active_view(self, *, preserve_camera: bool = True) -> None:
        cam = None
        if preserve_camera:
            try:
                cam = self.plotter.camera_position
            except Exception:
                cam = None
        vtu_path = getattr(self, "_vtu_active_path", None)
        if vtu_path is not None and Path(vtu_path).is_file():
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(vtu_path, scalar=scalar)
        elif self._model is not None:
            self.refresh_scene(reset_camera=not preserve_camera)
            return
        else:
            return
        if preserve_camera and cam is not None:
            try:
                self.plotter.camera_position = cam
                self.plotter.render()
            except Exception:
                pass

    def _on_cmap_controls_changed(self) -> None:
        if self._updating_controls:
            return
        self._options.cmap_override = str(self.cmap_combo.currentData() or "")
        self._options.cmap_reverse = bool(self.cmap_reverse_check.isChecked())
        self._options.n_colors = int(self.n_colors_spin.value())
        self._options.clim_locked = bool(self.clim_lock_check.isChecked())
        self._options.clim_min = float(self.clim_min_spin.value())
        self._options.clim_max = float(self.clim_max_spin.value())
        self._refresh_active_view(preserve_camera=True)

    def _on_fill_clim_from_scene(self) -> None:
        rng: tuple[float, float] | None = None
        if self._vtu_active_path is not None and self._vtu_last_range is not None:
            rng = self._vtu_last_range
        elif self._scene is not None:
            rng = self._scene.scalar_range
        if rng is None:
            return
        lo, hi = float(rng[0]), float(rng[1])
        if not (math.isfinite(lo) and math.isfinite(hi)):
            return
        if hi <= lo:
            hi = lo + max(abs(lo) * 1e-3, 1e-6)
        self._updating_controls = True
        try:
            self.clim_min_spin.setValue(lo)
            self.clim_max_spin.setValue(hi)
            self.clim_lock_check.setChecked(True)
        finally:
            self._updating_controls = False
        self._on_cmap_controls_changed()

    def _update_anim_bar_state(self) -> None:
        if not hasattr(self, "anim_bar"):
            return
        can_anim = (
            self._model is not None
            and self._vtu_active_path is None
            and self._options.mode in (ViewerMode.DEFORMED, ViewerMode.MODAL)
        )
        self.anim_bar.setEnabled(can_anim)
        if not can_anim and self._anim_playing:
            self.stop_animation(refresh=False)

    def set_animation_frame(self, k: int) -> None:
        """Advance or scrub the deformation/modal animation to frame ``k``."""
        n = max(1, int(self._anim_frames))
        frame = int(k) % n
        self._anim_frame = frame
        if self._options.mode == ViewerMode.MODAL:
            factor = math.sin(2.0 * math.pi * frame / n)
        else:
            factor = 0.5 * (1.0 - math.cos(2.0 * math.pi * frame / n))
        self._options.animation_factor = float(max(-1.0, min(1.0, factor)))

        if hasattr(self, "anim_slider"):
            was_updating = self._updating_controls
            self._updating_controls = True
            try:
                self.anim_slider.setValue(frame)
                self.anim_frame_label.setText(f"帧 {frame}/{n}")
            finally:
                self._updating_controls = was_updating

        if self._model is not None and self._vtu_active_path is None:
            self._refresh_active_view(preserve_camera=True)

    def start_animation(self) -> None:
        """Start periodic playback for deformed/modal animation."""
        if self._model is None or self._options.mode not in (ViewerMode.DEFORMED, ViewerMode.MODAL):
            return
        self._anim_playing = True
        if hasattr(self, "anim_play_btn"):
            self.anim_play_btn.setText("暂停")
            self.anim_play_btn.setIcon(
                self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPause)
            )
        speed = float(self.anim_speed_combo.currentData() or 1.0) if hasattr(self, "anim_speed_combo") else 1.0
        interval = max(20, int(round(80.0 / max(speed, 0.25))))
        self._anim_timer.start(interval)

    def stop_animation(self, *, refresh: bool = True) -> None:
        """Stop animation playback and restore ``animation_factor = 1.0``."""
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        self._anim_playing = False
        self._anim_frame = 0
        if hasattr(self, "anim_play_btn"):
            self.anim_play_btn.setText("播放")
            self.anim_play_btn.setIcon(
                self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay)
            )
            was_updating = self._updating_controls
            self._updating_controls = True
            try:
                self.anim_slider.setValue(0)
                self.anim_frame_label.setText(f"帧 0/{self._anim_frames}")
            finally:
                self._updating_controls = was_updating

        needs_reset = abs(float(self._options.animation_factor) - 1.0) > 1e-9
        self._options.animation_factor = 1.0
        if refresh and needs_reset and self._model is not None and self._vtu_active_path is None:
            self._refresh_active_view(preserve_camera=True)

    def _on_anim_toggle_clicked(self) -> None:
        if self._anim_playing:
            self.stop_animation(refresh=True)
        else:
            self.start_animation()

    def _on_anim_slider_changed(self, value: int) -> None:
        if self._updating_controls:
            return
        self.set_animation_frame(value)

    def _on_anim_speed_changed(self) -> None:
        if self._anim_playing:
            speed = float(self.anim_speed_combo.currentData() or 1.0)
            self._anim_timer.setInterval(max(20, int(round(80.0 / max(speed, 0.25)))))

    def _on_anim_tick(self) -> None:
        if not self._anim_playing:
            return
        self.set_animation_frame((self._anim_frame + 1) % self._anim_frames)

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
        if hasattr(self, "model_tree_panel"):
            self.model_tree_panel.sync_from_model(self._model, set())

    # ------------------------------------------------------------------
    # Dialog Actions & VTK Picking
    # ------------------------------------------------------------------

    def _recent_files_list(self) -> list[str]:
        settings = QSettings("StructAI", "VTKWorkbench")
        raw = settings.value("recent_files", [])
        if isinstance(raw, str):
            items = [raw] if raw else []
        elif isinstance(raw, (list, tuple)):
            items = [str(x) for x in raw if x]
        else:
            items = []
        return items[:10]

    def _add_recent_file(self, path: str | Path) -> None:
        resolved = str(Path(path).resolve())
        items = [p for p in self._recent_files_list() if p.lower() != resolved.lower()]
        items.insert(0, resolved)
        settings = QSettings("StructAI", "VTKWorkbench")
        settings.setValue("recent_files", items[:10])
        self._rebuild_recent_menu()

    def _clear_recent_files(self) -> None:
        settings = QSettings("StructAI", "VTKWorkbench")
        settings.setValue("recent_files", [])
        self._rebuild_recent_menu()

    def _rebuild_recent_menu(self) -> None:
        if not hasattr(self, "recent_menu"):
            return
        self.recent_menu.clear()
        items = self._recent_files_list()
        if not items:
            empty_act = QAction("(暂无最近工程)", self.recent_menu)
            empty_act.setEnabled(False)
            self.recent_menu.addAction(empty_act)
            return
        for idx, file_path in enumerate(items, start=1):
            p = Path(file_path)
            label = f"{idx}. {p.name}   [{p.parent}]"
            act = QAction(label, self.recent_menu)
            act.setToolTip(file_path)
            act.triggered.connect(lambda _checked=False, fp=file_path: self._open_recent_file(fp))
            self.recent_menu.addAction(act)
        self.recent_menu.addSeparator()
        clear_act = QAction("清空最近记录 / Clear Recent", self.recent_menu)
        clear_act.triggered.connect(self._clear_recent_files)
        self.recent_menu.addAction(clear_act)

    def _open_recent_file(self, file_path: str) -> None:
        p = Path(file_path)
        if not p.is_file():
            self.log_message(f"最近文件不存在: {file_path}")
            items = [x for x in self._recent_files_list() if x.lower() != file_path.lower()]
            QSettings("StructAI", "VTKWorkbench").setValue("recent_files", items)
            self._rebuild_recent_menu()
            return
        try:
            if p.suffix.lower() == ".vtu":
                scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
                self.load_vtu_file(p, scalar=scalar)
            else:
                self.load_model(load_usm(p), path=p)
        except Exception as exc:
            QMessageBox.critical(self, "打开失败", str(exc))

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

    def _get_vtk_event_pos(self, obj: Any) -> tuple[int, int] | None:
        iren = getattr(self.plotter, "iren", None)
        if iren is not None:
            try:
                pos = iren.get_event_position()
                return int(pos[0]), int(pos[1])
            except Exception:
                pass
        for candidate in (obj, getattr(obj, "GetInteractor", lambda: None)()):
            if candidate is not None and hasattr(candidate, "GetEventPosition"):
                try:
                    pos = candidate.GetEventPosition()
                    return int(pos[0]), int(pos[1])
                except Exception:
                    pass
        return None

    def _on_vtk_left_press(self, obj: Any, _event: str) -> None:
        self._press_pos = self._get_vtk_event_pos(obj)

    def _on_vtk_left_release(self, obj: Any, _event: str) -> None:
        if self._press_pos is None or self._model is None or self._scene is None:
            return
        pos = self._get_vtk_event_pos(obj)
        if pos is None:
            return
        x, y = pos
        if abs(x - self._press_pos[0]) > 6 or abs(y - self._press_pos[1]) > 6:
            return
        self._pick_at_display_pos(x, y)

    def _pick_at_display_pos(self, x: float, y: float) -> PickEvent | None:
        """Priority-pick node -> member -> area at VTK display coordinates ``(x, y)``."""
        if self._model is None or self._scene is None:
            return None
        picking_mod = _import_optional("structai.viewer.picking")
        if picking_mod is None or not hasattr(picking_mod, "resolve_pick_from_cell"):
            return None

        from vtkmodules.vtkRenderingCore import vtkCellPicker, vtkPointPicker

        renderer = self.plotter.renderer
        actors = getattr(renderer, "actors", {}) or {}

        def _try_pick(
            actor_names: tuple[str, ...],
            *,
            use_point_picker: bool = False,
            tolerance: float = 0.015,
        ) -> tuple[str, int, tuple[float, float, float]] | None:
            candidates = [(name, actors[name]) for name in actor_names if name in actors]
            if not candidates:
                return None
            picker = vtkPointPicker() if use_point_picker else vtkCellPicker()
            picker.SetTolerance(tolerance)
            picker.PickFromListOn()
            for _name, act in candidates:
                picker.AddPickList(act)
            if not picker.Pick(float(x), float(y), 0.0, renderer):
                return None
            hit_actor = picker.GetActor()
            if hit_actor is None:
                return None
            matched_name = ""
            for name, act in candidates:
                if act is hit_actor or act == hit_actor:
                    matched_name = name
                    break
            if not matched_name:
                matched_name = candidates[0][0]
            kind = _infer_actor_kind(matched_name)
            idx = picker.GetPointId() if (use_point_picker or kind == "node") else picker.GetCellId()
            if idx is None or int(idx) < 0:
                return None
            world_pt = tuple(float(v) for v in picker.GetPickPosition())
            return kind, int(idx), world_pt

        # Priority 1: Nodes (when visible via show_nodes or pick-to-connect)
        hit = _try_pick(("nodes_cloud",), use_point_picker=True, tolerance=0.025)
        # Priority 2: Members (never blocked by semi-transparent floor slabs)
        if hit is None:
            hit = _try_pick(("member_primary", "diagram_mesh"), use_point_picker=False, tolerance=0.015)
        # Priority 3: Areas (slabs / walls)
        if hit is None:
            hit = _try_pick(("area_surface",), use_point_picker=False, tolerance=0.01)

        if hit is None:
            return None

        actor_kind, cell_or_point, world_pt = hit
        evt = picking_mod.resolve_pick_from_cell(
            self._model,
            self._scene,
            actor_kind,
            cell_or_point,
            world_point=world_pt,
            case_name=self._options.case_name,
        )
        self.handle_pick_event(evt)
        if evt.object_type != "none" and evt.object_id:
            self._render_focus_highlight(evt.object_type, evt.object_id, move_camera=False)
            try:
                self.plotter.render()
            except Exception:
                pass
        return evt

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
        if hasattr(self, "model_tree_panel"):
            self.model_tree_panel.sync_from_model(self._model, set(self._filter.hidden_member_ids))
        if hasattr(self, "plan_elev_panel"):
            self.plan_elev_panel.sync_from_model(self._model)
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.populate(self._model, self._options.case_name)
        self._sync_filter_widgets()
        self._sync_controls_from_options()
        self._update_window_title()
        self.refresh_scene(reset_camera=False)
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
        section_map = {s.id: s for s in self._model.sections}
        span = model_characteristic_span(compute_model_bounds(self._model))
        center: tuple[float, float, float] | None = None
        highlight_mesh: pv.PolyData | None = None
        is_extruded_view = bool(
            self._scene is not None and getattr(self._scene, "member_solids", None) is not None
        )
        mesh_kwargs: dict[str, Any] = {
            "color": "#fde047",
            "line_width": 9.0,
            "pickable": False,
            "name": "focus_highlight",
        }

        def _sec_max_dim(sec_id: str) -> float:
            sec = section_map.get(sec_id)
            if sec is None or not sec.dims:
                return 0.35
            vals = [float(v) for v in sec.dims.values() if isinstance(v, (int, float)) and v > 0]
            return max(vals) if vals else 0.35

        if object_type == "member":
            mem = next((m for m in self._model.members if m.id == object_id), None)
            if mem is not None and mem.i_node in node_map and mem.j_node in node_map:
                p1 = np.asarray(node_map[mem.i_node].xyz, dtype=np.float64)
                p2 = np.asarray(node_map[mem.j_node].xyz, dtype=np.float64)
                mid = 0.5 * (p1 + p2)
                center = (float(mid[0]), float(mid[1]), float(mid[2]))
                line_mesh = pv.PolyData(
                    np.vstack([p1, p2]), lines=np.array([2, 0, 1], dtype=np.int64)
                )
                if is_extruded_view:
                    # Wrap extruded solid with a bright translucent sleeve so highlight is never occluded.
                    radius = max(0.65 * _sec_max_dim(mem.section_id), 0.14)
                    highlight_mesh = line_mesh.tube(radius=radius, n_sides=12)
                    mesh_kwargs.update(
                        {"opacity": 0.65, "show_edges": True, "edge_color": "#f59e0b"}
                    )
                else:
                    highlight_mesh = line_mesh
        elif object_type == "node":
            node = node_map.get(object_id)
            if node is not None:
                center = node.xyz
                base_r = min(max(0.012 * span, 0.22), 0.75)
                if is_extruded_view:
                    inc_dims = [
                        _sec_max_dim(m.section_id)
                        for m in self._model.members
                        if m.i_node == object_id or m.j_node == object_id
                    ]
                    if inc_dims:
                        base_r = max(base_r, 0.72 * max(inc_dims))
                highlight_mesh = pv.Sphere(radius=float(base_r), center=center)
                mesh_kwargs.update({"opacity": 0.85, "show_edges": False})
        elif object_type == "area":
            area = next((a for a in self._model.areas if a.id == object_id), None)
            if area is not None:
                pts = [
                    np.asarray(node_map[nid].xyz, dtype=np.float64)
                    for nid in area.node_ids
                    if nid in node_map
                ]
                if len(pts) >= 3:
                    cen = np.mean(pts, axis=0)
                    center = (float(cen[0]), float(cen[1]), float(cen[2]))
                    arr = np.asarray(pts, dtype=np.float64)
                    faces = np.hstack([[len(pts)], np.arange(len(pts), dtype=np.int64)])
                    highlight_mesh = pv.PolyData(arr, faces)
                    mesh_kwargs.update(
                        {"opacity": 0.45, "show_edges": True, "edge_color": "#f59e0b"}
                    )

        if highlight_mesh is not None:
            self.plotter.add_mesh(highlight_mesh, **mesh_kwargs)
            if move_camera and center is not None:
                try:
                    self.plotter.camera.focal_point = center
                    self.plotter.render()
                except Exception:
                    pass
        return center







    def set_clip_box(
        self,
        clip_box: tuple[float, float, float, float, float, float] | None,
    ) -> SceneBuildResult | None:
        """Set or clear the 3D clipping bounding box (in meters) and rebuild scene."""
        self._filter = self._filter.model_copy(update={"clip_box": clip_box})
        return self.refresh_scene()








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
        self._apply_plotter_background(bg_hex)

        chosen_scalar = scalar
        if chosen_scalar not in mesh_disp.cell_data and chosen_scalar not in mesh_disp.point_data:
            for cand in ("Mises_MPa", "U_mag_mm", "PEEQ"):
                if cand in mesh_disp.cell_data or cand in mesh_disp.point_data:
                    chosen_scalar = cand
                    break
            else:
                chosen_scalar = ""

        if chosen_scalar:
            cmap: Any = (
                "turbo"
                if chosen_scalar == "Mises_MPa"
                else ("plasma" if chosen_scalar == "PEEQ" else "viridis")
            )
            cmap_override = str(getattr(self._options, "cmap_override", "") or "").strip()
            if cmap_override:
                cmap = cmap_override
            if getattr(self._options, "cmap_reverse", False) and isinstance(cmap, str):
                cmap = cmap[:-2] if cmap.endswith("_r") else f"{cmap}_r"

            try:
                raw_lo, raw_hi = mesh_disp.get_data_range(chosen_scalar)
            except Exception:  # pragma: no cover - defensive
                raw_lo, raw_hi = 0.0, 1.0
            self._vtu_last_range = (float(raw_lo), float(raw_hi))
            lo, hi = float(raw_lo), float(raw_hi)
            clim_arg: tuple[float, float] | None = None
            if getattr(self._options, "clim_locked", False):
                c_lo = float(getattr(self._options, "clim_min", 0.0))
                c_hi = float(getattr(self._options, "clim_max", 1.0))
                if math.isfinite(c_lo) and math.isfinite(c_hi) and c_hi > c_lo:
                    lo, hi = c_lo, c_hi
                    clim_arg = (lo, hi)

            n_colors = max(2, min(256, int(getattr(self._options, "n_colors", 256))))
            mesh_kwargs: dict[str, Any] = {
                "scalars": chosen_scalar,
                "cmap": cmap,
                "n_colors": n_colors,
                "show_edges": True,
                "edge_color": "#64748b" if light_bg else "#1e293b",
                "show_scalar_bar": False,
                "name": "vtu_submodel",
            }
            if clim_arg is not None:
                mesh_kwargs["clim"] = clim_arg
            self.plotter.add_mesh(mesh_disp, **mesh_kwargs)
            legend_mod = _import_optional("structai.viewer.legend")
            if legend_mod is not None and hasattr(legend_mod, "build_continuous_spec"):
                title, unit = _VTU_SCALAR_LABELS.get(chosen_scalar, (chosen_scalar, ""))
                self._vtu_legend_spec = legend_mod.build_continuous_spec(
                    title=title,
                    unit=unit,
                    vmin=lo,
                    vmax=hi,
                    cmap=cmap,
                )
        else:
            self._vtu_last_range = None
            self.plotter.add_mesh(mesh_disp, show_edges=True, name="vtu_submodel")
            self._vtu_legend_spec = None

        if self._orient_widget is None:
            self.plotter.add_axes()
        self.plotter.reset_camera()
        self._vtu_active_path = Path(vtu_path)
        self._add_recent_file(self._vtu_active_path)
        self.workbench_panel.exit_vtu_btn.setEnabled(True)
        self._update_anim_bar_state()
        self._update_legend_overlay()
        self.log_message(f"Loaded Abaqus VTU '{self._vtu_active_path.name}' ({chosen_scalar or 'geometry'}).")
        return True

    def exit_vtu_mode(self) -> None:
        """Return from local Abaqus VTU view back to the global USM structural scene."""
        self._vtu_active_path = None
        self._vtu_last_range = None
        self._vtu_legend_spec = None
        self.workbench_panel.exit_vtu_btn.setEnabled(False)
        self._update_anim_bar_state()
        self.refresh_scene()
        self.log_message("Returned to global USM model view.")

    # Workbench UI slots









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
