"""PySide6 desktop 3D engineering viewer for StructAI USM models."""

from __future__ import annotations

import inspect
import os
import sys
from pathlib import Path
from typing import Any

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
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStatusBar,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel, UsmResults, load_usm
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
    resolve_background_color,
    resolve_default_case,
)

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
QComboBox, QSpinBox, QDoubleSpinBox, QListWidget {
    background-color: #0f141c;
    color: #e6edf3;
    border: 1px solid #2b384d;
    border-radius: 4px;
    padding: 3px 6px;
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
QComboBox, QSpinBox, QDoubleSpinBox, QListWidget {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    padding: 3px 6px;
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

        self.camera_actions: dict[CameraPreset, QAction] = {}
        self.toggle_actions: dict[str, QAction] = {}
        self.role_checks: dict[str, QCheckBox] = {}
        self.summary_labels: dict[str, QLabel] = {}
        self.pick_labels: dict[str, QLabel] = {}

        self.setWindowTitle("StructAI 3D Viewer")
        self.resize(1360, 840)
        self.setStyleSheet(_DARK_ENGINEERING_QSS)

        self._build_menus_and_toolbar()
        self._build_central_area()
        self._build_filter_dock()
        self._build_inspector_dock()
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
        view_menu = menu_bar.addMenu("视图 / View")
        export_menu = menu_bar.addMenu("导出 / Export")

        self.action_open = QAction("打开 USM", self)
        self.action_open.setShortcut("Ctrl+O")
        self.action_open.triggered.connect(self._on_open_dialog)
        file_menu.addAction(self.action_open)

        self.action_screenshot = QAction("导出截图", self)
        self.action_screenshot.setShortcut("Ctrl+S")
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
        self.inspector_dock = QDockWidget("构件检视 / Inspector", self)
        self.inspector_dock.setMinimumWidth(260)

        scroll = QScrollArea(self.inspector_dock)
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
        self.inspector_dock.setWidget(scroll)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.inspector_dock)

    # ------------------------------------------------------------------
    # Public Programmatic API
    # ------------------------------------------------------------------

    def load_model(
        self,
        model: UsmModel,
        path: str | Path | None = None,
        *,
        reset_filter: bool = True,
    ) -> SceneBuildResult | None:
        """Load a ``UsmModel`` into the viewer, sync UI controls, and rebuild scene."""
        self._model = model
        if path is not None:
            self._model_path = Path(path)
        if reset_filter:
            self._filter = ViewerFilter()

        self._story_elevations = _safe_story_elevations(model)
        cases = _safe_available_cases(model)
        if not self._options.case_name or (cases and self._options.case_name not in cases):
            self._options.case_name = _safe_resolve_default_case(model, self._options.case_name)

        self._populate_model_controls(cases)
        self._sync_filter_widgets()
        self._sync_controls_from_options()
        self.handle_pick_event(PickEvent())

        project = model.meta.project or (self._model_path.name if self._model_path else "USM")
        self.setWindowTitle(f"StructAI 3D Viewer - {project}")
        return self.refresh_scene()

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
            for lbl in self.pick_labels.values():
                lbl.setText("-")
            return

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
        """Cleanly shut down timers, optional IPC bridge, and VTK plotter."""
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

        self._filter = ViewerFilter(
            stories=stories,
            roles=roles,
            section_ids=section_ids,
        )
        self.refresh_scene()

    def _on_reset_filter(self) -> None:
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
