"""QSS themes and static UI option specs for the StructAI VTK Workbench."""

from __future__ import annotations

from structai.viewer.state import ViewerMode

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
    ("深蓝 / Dark", "#11161f"),
    ("纯白 / White", "#ffffff"),
    ("浅灰 / Light", "#f8fafc"),
    ("青灰 / Slate", "#1e293b"),
    ("纯黑 / Black", "#000000"),
    ("CAD蓝 / CAD", "#1a2332"),
]

_MODE_LABELS: list[tuple[ViewerMode, str]] = [
    (ViewerMode.MODEL, "模型几何 / Model"),
    (ViewerMode.DEFORMED, "变形云图 / Deformed"),
    (ViewerMode.FORCE_DIAGRAM, "内力图 / Force Diagram"),
    (ViewerMode.MODAL, "模态振型 / Modal"),
    (ViewerMode.UTILIZATION, "应力比 / Utilization"),
]

_ROLE_OPTIONS: list[tuple[str, str]] = [
    ("column", "柱 / Column"),
    ("beam", "梁 / Beam"),
    ("brace", "斜撑 / Brace"),
    ("wall", "剪力墙 / Wall"),
    ("slab", "楼板 / Slab"),
]

_VTU_SCALAR_LABELS: dict[str, tuple[str, str]] = {
    "Mises_MPa": ("Mises Stress", "MPa"),
    "U_mag_mm": ("Displacement", "mm"),
    "PEEQ": ("PEEQ", ""),
}

_TOGGLE_SPECS: list[tuple[str, str]] = [
    ("show_extruded_sections", "截面拉伸"),
    ("single_line_contours", "云图单线图"),
    ("show_undeformed_ghost", "未变形虚线"),
    ("show_nodes", "节点"),
    ("show_supports", "支座"),
    ("show_loads", "荷载"),
    ("show_local_axes", "局部坐标轴"),
    ("show_areas", "楼板/墙面"),
    ("show_value_labels", "数值标注"),
]

__all__ = [
    "_BG_PRESET_ITEMS",
    "_DARK_ENGINEERING_QSS",
    "_LIGHT_ENGINEERING_QSS",
    "_MODE_LABELS",
    "_ROLE_OPTIONS",
    "_TOGGLE_SPECS",
    "_VTU_SCALAR_LABELS",
]
