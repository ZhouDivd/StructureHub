"""QSS themes and static UI option specs for the StructAI VTK Workbench."""

from __future__ import annotations

from structai.viewer.state import ViewerMode, VisualStyle

_DARK_ENGINEERING_QSS = """
QMainWindow, QWidget {
    background-color: #0f141c;
    color: #e6edf3;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 12px;
}
QMenuBar {
    background-color: #131924;
    color: #e6edf3;
    border-bottom: 1px solid #1c2636;
}
QMenuBar::item:selected, QMenu::item:selected {
    background-color: #1c2636;
}
QMenu {
    background-color: #131924;
    border: 1px solid #1c2636;
    color: #e6edf3;
}
QToolBar {
    background-color: #131924;
    border: none;
    border-bottom: 1px solid #1c2636;
    spacing: 4px;
    padding: 4px;
}
QToolButton {
    background-color: #1c2636;
    color: #dbe4ef;
    border: 1px solid #283548;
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
    background-color: #131924;
    padding: 6px;
    border-bottom: 1px solid #1c2636;
    font-weight: 600;
}
QGroupBox {
    background-color: #131924;
    border: 1px solid #1c2636;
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
    background-color: #131924;
    border-bottom: 1px solid #1c2636;
}
QFrame#animationBar {
    background-color: #131924;
    border-top: 1px solid #1c2636;
}
QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QLineEdit, QPlainTextEdit, QTableWidget {
    background-color: #0f141c;
    color: #e6edf3;
    border: 1px solid #283548;
    border-radius: 5px;
    padding: 2px 6px;
}
QComboBox, QSpinBox, QDoubleSpinBox {
    min-height: 22px;
}
QHeaderView::section {
    background-color: #1c2636;
    color: #dbe4ef;
    border: 1px solid #1c2636;
    padding: 4px;
}
QTabWidget#documentTabs::pane {
    border: 1px solid #1c2636;
}
QTabWidget#documentTabs QTabBar::tab {
    background-color: #131924;
    color: #94a3b8;
    padding: 6px 12px;
    border: 1px solid #1c2636;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}
QTabWidget#documentTabs QTabBar::tab:selected {
    background-color: #1c2636;
    color: #ffffff;
    border-bottom-color: #38bdf8;
}
QPushButton {
    background-color: #1c2636;
    color: #e6edf3;
    border: 1px solid #283548;
    border-radius: 6px;
    padding: 4px 10px;
}
QPushButton:hover {
    background-color: #26354a;
    border-color: #38bdf8;
}
QSlider::groove:horizontal {
    height: 4px;
    border-radius: 2px;
    background-color: #1c2636;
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
    background-color: #131924;
    color: #94a3b8;
    border-top: 1px solid #1c2636;
}

/* B+C Components Dedicated Selectors */
QFrame#workflowHeader {
    background-color: #131924;
    border-bottom: 1px solid #1c2636;
    min-height: 42px;
    max-height: 42px;
}
QPushButton#workflowPillBtn {
    background-color: #1c2636;
    color: #94a3b8;
    border: 1px solid #283548;
    border-radius: 14px;
    padding: 4px 12px;
}
QPushButton#workflowPillBtn:hover {
    color: #e6edf3;
    border-color: #38bdf8;
}
QPushButton#workflowPillBtn[active="true"], QPushButton#workflowPillBtn:checked {
    background-color: #1e3a5f;
    color: #38bdf8;
    border-color: #38bdf8;
    font-weight: 600;
}
QFrame#activityRail {
    background-color: #131924;
    border-right: 1px solid #1c2636;
    min-width: 48px;
    max-width: 48px;
}
QToolButton#railBtn {
    background-color: transparent;
    color: #94a3b8;
    border: none;
    border-left: 2.5px solid transparent;
    border-radius: 0px;
    padding: 10px;
}
QToolButton#railBtn:hover {
    background-color: #1c2636;
    color: #38bdf8;
}
QToolButton#railBtn:checked {
    background-color: #1c2636;
    color: #38bdf8;
    border-left: 2.5px solid #38bdf8;
}
QFrame#sideDrawer {
    background-color: #161e2b;
    border-right: 1px solid #1c2636;
}
QSplitter::handle:horizontal {
    background-color: #1c2636;
    width: 7px;
}
QSplitter::handle:horizontal:hover {
    background-color: #38bdf8;
}
QFrame#viewportHudPill, QFrame#floatingInspectorCard, QFrame#floatingAnimPill {
    background-color: rgba(17, 24, 39, 232);
    border: 1px solid #283548;
    border-radius: 10px;
}
QFrame#bottomDrawerBar {
    background-color: #131924;
    border-top: 1px solid #1c2636;
    min-height: 32px;
}
QFrame#bottomDrawerBody {
    background-color: #161e2b;
    border-top: 1px solid #1c2636;
}
QPushButton[chip="true"] {
    background-color: #1c2636;
    color: #94a3b8;
    border: 1px solid #283548;
    border-radius: 12px;
    padding: 3px 10px;
}
QPushButton[chip="true"]:hover {
    color: #e6edf3;
    border-color: #38bdf8;
}
QPushButton[chip="true"]:checked {
    background-color: #1e3a5f;
    color: #38bdf8;
    border-color: #38bdf8;
    font-weight: 600;
}
QFrame#collapsibleSection {
    background-color: #131a26;
    border: none;
    border-radius: 8px;
}
QPushButton#sectionHeaderBtn {
    background-color: transparent;
    color: #7dd3fc;
    border: none;
    border-radius: 6px;
    padding: 5px 8px;
    text-align: left;
    font-weight: 600;
}
QPushButton#sectionHeaderBtn:hover {
    background-color: #1c2636;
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
    background-color: #ffffff;
    color: #0f172a;
    border-bottom: 1px solid #e2e8f0;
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
    background-color: #ffffff;
    border: none;
    border-bottom: 1px solid #e2e8f0;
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
    background-color: #ffffff;
    padding: 6px;
    border-bottom: 1px solid #e2e8f0;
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
    background-color: #ffffff;
    border-bottom: 1px solid #e2e8f0;
}
QFrame#animationBar {
    background-color: #ffffff;
    border-top: 1px solid #e2e8f0;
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
QTabWidget#documentTabs::pane {
    border: 1px solid #cbd5e1;
}
QTabWidget#documentTabs QTabBar::tab {
    background-color: #f1f5f9;
    color: #475569;
    padding: 6px 12px;
    border: 1px solid #cbd5e1;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}
QTabWidget#documentTabs QTabBar::tab:selected {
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
    background-color: #ffffff;
    color: #475569;
    border-top: 1px solid #e2e8f0;
}

/* B+C Components Dedicated Selectors */
QFrame#workflowHeader {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e8f0;
    min-height: 42px;
    max-height: 42px;
}
QPushButton#workflowPillBtn {
    background-color: #f1f5f9;
    color: #475569;
    border: 1px solid #cbd5e1;
    border-radius: 14px;
    padding: 4px 12px;
}
QPushButton#workflowPillBtn:hover {
    color: #0f172a;
    border-color: #0284c7;
}
QPushButton#workflowPillBtn[active="true"], QPushButton#workflowPillBtn:checked {
    background-color: #e0f2fe;
    color: #0284c7;
    border-color: #0284c7;
    font-weight: 600;
}
QFrame#activityRail {
    background-color: #ffffff;
    border-right: 1px solid #e2e8f0;
    min-width: 48px;
    max-width: 48px;
}
QToolButton#railBtn {
    background-color: transparent;
    color: #475569;
    border: none;
    border-left: 2.5px solid transparent;
    border-radius: 0px;
    padding: 10px;
}
QToolButton#railBtn:hover {
    background-color: #f1f5f9;
    color: #0284c7;
}
QToolButton#railBtn:checked {
    background-color: #f1f5f9;
    color: #0284c7;
    border-left: 2.5px solid #0284c7;
}
QFrame#sideDrawer {
    background-color: #f8fafc;
    border-right: 1px solid #e2e8f0;
}
QSplitter::handle:horizontal {
    background-color: #e2e8f0;
    width: 7px;
}
QSplitter::handle:horizontal:hover {
    background-color: #0284c7;
}
QFrame#viewportHudPill, QFrame#floatingInspectorCard, QFrame#floatingAnimPill {
    background-color: rgba(255, 255, 255, 238);
    border: 1px solid #cbd5e1;
    border-radius: 10px;
}
QFrame#bottomDrawerBar {
    background-color: #ffffff;
    border-top: 1px solid #e2e8f0;
    min-height: 32px;
}
QFrame#bottomDrawerBody {
    background-color: #f8fafc;
    border-top: 1px solid #e2e8f0;
}
QPushButton[chip="true"] {
    background-color: #f1f5f9;
    color: #475569;
    border: 1px solid #cbd5e1;
    border-radius: 12px;
    padding: 3px 10px;
}
QPushButton[chip="true"]:hover {
    color: #0f172a;
    border-color: #0284c7;
}
QPushButton[chip="true"]:checked {
    background-color: #e0f2fe;
    color: #0284c7;
    border-color: #0284c7;
    font-weight: 600;
}
QFrame#collapsibleSection {
    background-color: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
}
QPushButton#sectionHeaderBtn {
    background-color: transparent;
    color: #0284c7;
    border: none;
    border-radius: 6px;
    padding: 5px 8px;
    text-align: left;
    font-weight: 600;
}
QPushButton#sectionHeaderBtn:hover {
    background-color: #f1f5f9;
}
"""

_BG_PRESET_ITEMS: list[tuple[str, str]] = [
    ("深蓝", "#11161f"),
    ("纯白", "#ffffff"),
    ("浅灰", "#f8fafc"),
    ("青灰", "#1e293b"),
    ("纯黑", "#000000"),
    ("CAD蓝", "#1a2332"),
    ("Revit 建筑灰白", "#eef2f6"),
]

_VISUAL_STYLE_LABELS: tuple[tuple[VisualStyle, str], ...] = (
    (VisualStyle.WIREFRAME, "线框"),
    (VisualStyle.HIDDEN_LINE, "白模 (隐藏线)"),
    (VisualStyle.SHADED, "着色 (Revit)"),
    (VisualStyle.REALISTIC, "真实 (PBR)"),
)

ARCHITECTURAL_PALETTE: dict[str, str] = {
    "concrete": "#c5cad0",
    "steel": "#5e7791",
    "other": "#6f889e",
    "slab": "#d8dde3",
    "wall": "#b5bcc4",
    "white_clay": "#f3f4f6",
    "white_slab": "#e5e7eb",
    "edge_dark": "#334155",
    "edge_soft": "#475569",
    "edge_slab": "#64748b",
}

_MODE_LABELS: list[tuple[ViewerMode, str]] = [
    (ViewerMode.MODEL, "模型"),
    (ViewerMode.DEFORMED, "变形"),
    (ViewerMode.FORCE_DIAGRAM, "内力"),
    (ViewerMode.MODAL, "振型"),
    (ViewerMode.UTILIZATION, "应力比"),
]

_ROLE_OPTIONS: list[tuple[str, str]] = [
    ("column", "柱"),
    ("beam", "梁"),
    ("brace", "撑"),
    ("wall", "墙"),
    ("slab", "板"),
]

_VTU_SCALAR_LABELS: dict[str, tuple[str, str]] = {
    "Mises_MPa": ("Mises应力 (包络)", "MPa"),
    "Mises_SNEG_MPa": ("Mises应力 (下端/内侧)", "MPa"),
    "Mises_SPOS_MPa": ("Mises应力 (上端/外侧)", "MPa"),
    "U_mag_mm": ("位移幅值", "mm"),
    "PEEQ": ("塑性应变", ""),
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

def get_theme_tokens(light: bool = False) -> dict[str, str]:
    """Return shared dark/light UI & canvas color tokens for viewer submodules."""
    if light:
        return {
            "bg_window": "#f8fafc",
            "bg_surface": "#ffffff",
            "bg_elevated": "#f1f5f9",
            "bg_canvas": "#f8fafc",
            "border": "#cbd5e1",
            "border_subtle": "#e2e8f0",
            "text_primary": "#0f172a",
            "text_secondary": "#334155",
            "text_muted": "#64748b",
            "accent": "#0284c7",
            "accent_soft": "#e0f2fe",
            "grid_minor": "#e2e8f0",
            "grid_major": "#cbd5e1",
            "axis_line": "#64748b",
            "status_ok_bg": "#dcfce7",
            "status_ok_fg": "#166534",
            "status_warn_bg": "#fef3c7",
            "status_warn_fg": "#92400e",
            "status_err_bg": "#fee2e2",
            "status_err_fg": "#991b1b",
        }
    return {
        "bg_window": "#0f141c",
        "bg_surface": "#131924",
        "bg_elevated": "#1c2636",
        "bg_canvas": "#0b111a",
        "border": "#283548",
        "border_subtle": "#1c2636",
        "text_primary": "#e6edf3",
        "text_secondary": "#cbd5e1",
        "text_muted": "#94a3b8",
        "accent": "#38bdf8",
        "accent_soft": "#1e3a5f",
        "grid_minor": "#152030",
        "grid_major": "#22324a",
        "axis_line": "#64748b",
        "status_ok_bg": "#166534",
        "status_ok_fg": "#ffffff",
        "status_warn_bg": "#92400e",
        "status_warn_fg": "#ffffff",
        "status_err_bg": "#991b1b",
        "status_err_fg": "#ffffff",
    }


__all__ = [
    "ARCHITECTURAL_PALETTE",
    "_BG_PRESET_ITEMS",
    "_DARK_ENGINEERING_QSS",
    "_LIGHT_ENGINEERING_QSS",
    "_MODE_LABELS",
    "_ROLE_OPTIONS",
    "_TOGGLE_SPECS",
    "_VISUAL_STYLE_LABELS",
    "_VTU_SCALAR_LABELS",
    "get_theme_tokens",
]
