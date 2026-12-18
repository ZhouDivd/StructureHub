"""QSS themes and static UI option specs for the StructAI VTK Workbench."""

from __future__ import annotations

from pathlib import Path

from structai.viewer.state import ViewerMode, VisualStyle

_CHECK_WHITE_SVG_URL = (
    Path(__file__).resolve().parent / "assets" / "check_white.svg"
).as_posix()


def build_indicator_qss(*, light: bool = False) -> str:
    """Return explicit QRadioButton / QCheckBox / checkable QListWidget indicator QSS.

    Qt 6's ``windows11`` native style drops checked indicator contrast whenever a
    parent stylesheet sets ``QWidget { background-color: ... }`` or button text
    colors, making checked radio circles disappear. Explicit indicator rules
    guarantee crisp, high-contrast circles and checkmarks in both themes.
    """
    if light:
        bg_surface = "#ffffff"
        bg_disabled = "#f1f5f9"
        border = "#94a3b8"
        border_disabled = "#cbd5e1"
        accent = "#0284c7"
        text = "#0f172a"
        text_disabled = "#94a3b8"
    else:
        bg_surface = "#0f141c"
        bg_disabled = "#131924"
        border = "#475569"
        border_disabled = "#283548"
        accent = "#38bdf8"
        text = "#e6edf3"
        text_disabled = "#64748b"

    return f"""
QCheckBox, QRadioButton {{
    background-color: transparent;
    color: {text};
    spacing: 6px;
    padding: 2px 4px;
}}
QCheckBox:disabled, QRadioButton:disabled {{
    color: {text_disabled};
}}
QRadioButton::indicator {{
    width: 12px;
    height: 12px;
    border-radius: 8px;
    border: 2px solid {border};
    background-color: {bg_surface};
}}
QRadioButton::indicator:hover {{
    border-color: {accent};
}}
QRadioButton::indicator:checked {{
    width: 8px;
    height: 8px;
    border-radius: 8px;
    border: 4px solid {accent};
    background-color: {bg_surface};
}}
QRadioButton::indicator:disabled {{
    border-color: {border_disabled};
    background-color: {bg_disabled};
}}
QCheckBox::indicator, QListWidget::indicator {{
    width: 13px;
    height: 13px;
    border-radius: 4px;
    border: 1.5px solid {border};
    background-color: {bg_surface};
}}
QCheckBox::indicator:hover, QListWidget::indicator:hover {{
    border-color: {accent};
}}
QCheckBox::indicator:checked, QListWidget::indicator:checked {{
    border: 1.5px solid {accent};
    background-color: {accent};
    image: url("{_CHECK_WHITE_SVG_URL}");
}}
QCheckBox::indicator:disabled, QListWidget::indicator:disabled {{
    border-color: {border_disabled};
    background-color: {bg_disabled};
}}
"""

_DARK_ENGINEERING_QSS = """
QMainWindow, QWidget {
    background-color: #0e131b;
    color: #e6edf5;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 12px;
}
QLabel {
    background-color: transparent;
}
QMenuBar {
    background-color: #151c26;
    color: #e6edf5;
    border-bottom: 1px solid #232e3f;
}
QMenuBar::item:selected, QMenu::item:selected {
    background-color: #1d2736;
}
QMenu {
    background-color: #151c26;
    border: 1px solid #232e3f;
    color: #e6edf5;
}
QToolBar {
    background-color: #151c26;
    border: none;
    border-bottom: 1px solid #232e3f;
    spacing: 4px;
    padding: 4px;
}
QToolButton {
    background-color: #1a2230;
    color: #a9b8c8;
    border: 1px solid #232e3f;
    border-radius: 6px;
    padding: 4px 8px;
}
QToolButton:hover {
    background-color: rgba(91, 157, 255, 0.18);
    border-color: #5b9dff;
}
QToolButton:checked {
    background-color: #1d3050;
    border-color: #5b9dff;
    color: #ffffff;
}
QDockWidget {
    titlebar-close-icon: none;
    color: #e6edf5;
}
QDockWidget::title {
    background-color: #151c26;
    padding: 6px;
    border-bottom: 1px solid #232e3f;
    font-weight: 600;
}
QGroupBox {
    background-color: #151c26;
    border: 1px solid #232e3f;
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
    color: #8abcff;
    font-weight: 600;
}
QFrame#analysisStrip {
    background-color: #151c26;
    border-bottom: 1px solid #232e3f;
}
QFrame#animationBar {
    background-color: #151c26;
    border-top: 1px solid #232e3f;
}
QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QLineEdit, QPlainTextEdit, QTableWidget {
    background-color: #10161f;
    color: #e6edf5;
    border: 1px solid #232e3f;
    border-radius: 5px;
    padding: 2px 6px;
}
QComboBox, QSpinBox, QDoubleSpinBox {
    min-height: 22px;
}
QDoubleSpinBox#compactCoordSpin {
    padding: 2px 4px;
}
QDoubleSpinBox#compactCoordSpin::up-button,
QDoubleSpinBox#compactCoordSpin::down-button {
    width: 0px;
    border: none;
}
QHeaderView::section {
    background-color: #1a2230;
    color: #a9b8c8;
    border: 1px solid #232e3f;
    padding: 4px;
}
QTabWidget#documentTabs::pane {
    border: none;
    background-color: #0e131b;
}
QTabWidget#documentTabs QTabBar {
    background-color: #151c26;
    border-bottom: 1px solid #232e3f;
}
QTabWidget#documentTabs QTabBar::tab {
    background-color: transparent;
    color: #74869a;
    padding: 6px 14px;
    border: none;
    border-bottom: 2px solid transparent;
    font-size: 12px;
}
QTabWidget#documentTabs QTabBar::tab:hover {
    color: #a9b8c8;
    background-color: #1a2230;
}
QTabWidget#documentTabs QTabBar::tab:selected {
    background-color: #10161f;
    color: #e6edf5;
    font-weight: 600;
    border-bottom: 2px solid #5b9dff;
}
QPushButton {
    background-color: #1a2230;
    color: #e6edf5;
    border: 1px solid #232e3f;
    border-radius: 6px;
    padding: 4px 10px;
}
QPushButton:hover {
    background-color: #1d2736;
    border-color: #5b9dff;
}
QSlider::groove:horizontal {
    height: 4px;
    border-radius: 2px;
    background-color: #1a2230;
}
QSlider::sub-page:horizontal {
    background-color: #5b9dff;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    width: 14px;
    margin: -6px 0;
    border-radius: 7px;
    background-color: #5b9dff;
}
QStatusBar {
    background-color: #151c26;
    color: #74869a;
    border-top: 1px solid #232e3f;
    min-height: 24px;
    max-height: 24px;
    font-size: 11px;
}
QLabel#statusSolveLabel {
    color: #4ade80;
    background-color: #14301f;
    border-radius: 9px;
    padding: 1px 8px;
    font-weight: 600;
    font-size: 11px;
}
QPushButton#statusAiBtn {
    background-color: transparent;
    color: #22d3ee;
    border: none;
    border-radius: 4px;
    padding: 1px 8px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#statusAiBtn:hover {
    background-color: #102a33;
}

/* B+C Components Dedicated Selectors (Dark) */
QFrame#workflowHeader {
    background-color: #151c26;
    border-bottom: 1px solid #232e3f;
    min-height: 40px;
    max-height: 40px;
}
QToolButton#headerAppMenuBtn {
    background-color: transparent;
    color: #e6edf5;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px 8px;
    font-weight: 600;
    font-size: 13px;
}
QToolButton#headerAppMenuBtn:hover {
    background-color: #1d2736;
}
QToolButton#headerAppMenuBtn::menu-indicator {
    image: none;
    width: 0px;
}
QLabel#headerProjectLabel {
    background-color: transparent;
    color: #a9b8c8;
    font-size: 12px;
    font-weight: 500;
    padding: 0 2px;
}
QLabel#headerDirtyDot {
    color: #fbbf24;
    font-size: 12px;
    font-weight: 700;
}
QToolButton#headerSaveBtn,
QToolButton#headerUndoBtn,
QToolButton#headerRedoBtn,
QToolButton#headerTreeToggleBtn,
QToolButton#headerInspToggleBtn,
QToolButton#headerThemeBtn {
    background-color: transparent;
    color: #a9b8c8;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px;
}
QToolButton#headerSaveBtn:hover,
QToolButton#headerUndoBtn:hover,
QToolButton#headerRedoBtn:hover,
QToolButton#headerTreeToggleBtn:hover,
QToolButton#headerInspToggleBtn:hover,
QToolButton#headerThemeBtn:hover {
    background-color: #1d2736;
    color: #5b9dff;
}
QToolButton#headerTreeToggleBtn:checked,
QToolButton#headerInspToggleBtn:checked {
    background-color: #1d3050;
    color: #5b9dff;
}
QPushButton#headerVpLayoutBtn {
    background-color: #1a2230;
    color: #a9b8c8;
    border: 1px solid #232e3f;
    border-radius: 11px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#headerVpLayoutBtn:hover {
    border-color: #5b9dff;
    color: #e6edf5;
}
QToolButton#headerExportBtn {
    background-color: #5b9dff;
    color: #0e131b;
    border: none;
    border-radius: 6px;
    padding: 4px 12px;
    font-size: 12px;
    font-weight: 600;
}
QToolButton#headerExportBtn:hover {
    background-color: #8abcff;
}
QToolButton#headerExportBtn::menu-indicator {
    image: none;
    width: 0px;
}
QPushButton#workflowPillBtn {
    background-color: #1a2230;
    color: #74869a;
    border: 1px solid #232e3f;
    border-radius: 14px;
    padding: 4px 12px;
}
QPushButton#workflowPillBtn:hover {
    color: #e6edf5;
    border-color: #5b9dff;
}
QPushButton#workflowPillBtn[active="true"], QPushButton#workflowPillBtn:checked {
    background-color: #1d3050;
    color: #5b9dff;
    border-color: #5b9dff;
    font-weight: 600;
}
/* Ribbon (context toolbar) */
QFrame#ribbonBar, QToolBar#ribbonBar {
    background-color: #151c26;
    border-bottom: 1px solid #232e3f;
}
QFrame#ribbonTabRow {
    background-color: #151c26;
    border-bottom: 1px solid #1e2736;
}
QPushButton#ribbonTabBtn {
    background-color: transparent;
    color: #74869a;
    border: none;
    border-bottom: 2.5px solid transparent;
    border-radius: 0px;
    padding: 5px 12px 4px 12px;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#ribbonTabBtn:hover {
    color: #a9b8c8;
    background-color: #1a2230;
}
QPushButton#ribbonTabBtn:checked {
    color: #5b9dff;
    font-weight: 600;
    border-bottom: 2.5px solid #5b9dff;
}
QToolButton#ribbonCollapseBtn {
    background-color: transparent;
    color: #74869a;
    border: none;
    border-radius: 5px;
    padding: 3px;
}
QToolButton#ribbonCollapseBtn:hover {
    background-color: #1d2736;
    color: #5b9dff;
}
QFrame#ribbonBody {
    background-color: #151c26;
}
QFrame#ribbonGroup {
    background-color: transparent;
    border-right: 1px solid #232e3f;
}
QFrame#ribbonGroup[last="true"] {
    border-right: none;
}
QToolButton#ribbonBtn {
    background-color: transparent;
    color: #a9b8c8;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px 5px;
    font-size: 11px;
}
QToolButton#ribbonBtn:hover {
    background-color: #1d2736;
    color: #5b9dff;
}
QToolButton#ribbonBtn:checked, QToolButton#ribbonBtn[on="true"] {
    background-color: #1d3050;
    color: #5b9dff;
    border: 1px solid #355687;
}
QLabel#ribbonGroupCaption {
    color: #74869a;
    font-size: 10px;
}
QFrame#activityRail {
    background-color: #151c26;
    border-right: 1px solid #232e3f;
    min-width: 52px;
    max-width: 52px;
}
QToolButton#railBtn {
    background-color: transparent;
    color: #74869a;
    border: none;
    border-left: 2.5px solid transparent;
    border-radius: 6px;
    padding: 6px;
    margin: 2px 6px;
}
QToolButton#railBtn:hover {
    background-color: #1d2736;
    color: #5b9dff;
}
QToolButton#railBtn:checked {
    background-color: #1d3050;
    color: #5b9dff;
    border-left: 2.5px solid #5b9dff;
}
QFrame#sideDrawer {
    background-color: #151c26;
    border-right: 1px solid #232e3f;
}
QFrame#sideFooterBar {
    background-color: #10161f;
    border-top: 1px solid #232e3f;
    min-height: 28px;
}
QToolButton#sideCollapsedHandle, QFrame#sideCollapsedHandle {
    background-color: #151c26;
    color: #a9b8c8;
    border: none;
    border-right: 1px solid #232e3f;
    border-radius: 0px;
    padding: 8px 2px;
    font-size: 11px;
}
QToolButton#sideCollapsedHandle:hover {
    background-color: #1d2736;
    color: #5b9dff;
}
QToolButton#inspectorCollapsedHandle, QFrame#inspectorCollapsedHandle {
    background-color: #151c26;
    color: #a9b8c8;
    border: none;
    border-left: 1px solid #232e3f;
    border-radius: 0px;
    padding: 8px 2px;
    font-size: 11px;
}
QToolButton#inspectorCollapsedHandle:hover {
    background-color: #1d2736;
    color: #5b9dff;
}
QToolButton#inspectorClearButton, QToolButton#inspectorCollapseButton {
    background-color: transparent;
    color: #a9b8c8;
    border: none;
    border-radius: 5px;
    padding: 2px;
}
QToolButton#inspectorClearButton:hover, QToolButton#inspectorCollapseButton:hover {
    background-color: #1d2736;
    color: #5b9dff;
}
QToolButton#collapsedHandleBtn {
    background-color: transparent;
    color: #74869a;
    border: none;
    border-radius: 4px;
    padding: 2px;
}
QToolButton#collapsedHandleBtn:hover {
    background-color: #1d2736;
    color: #5b9dff;
}
QFrame#inspectorPanel {
    background-color: #151c26;
    border-left: 1px solid #232e3f;
}
QFrame#inspectorHeaderBar {
    background-color: #151c26;
    border-bottom: 1px solid #232e3f;
}
QFrame#inspectorSummaryCard {
    background-color: #1a2230;
    border: 1px solid #232e3f;
    border-radius: 8px;
}
QFrame#inspectorVerdictCard[status="pass"] {
    background-color: #14301f;
    border: 1px solid #1e4d30;
    border-radius: 8px;
}
QFrame#inspectorVerdictCard[status="fail"] {
    background-color: #3a1b1d;
    border: 1px solid #63282b;
    border-radius: 8px;
}
QFrame#inspectorVerdictCard[status="neutral"] {
    background-color: #1a2230;
    border: 1px solid #232e3f;
    border-radius: 8px;
}
QProgressBar#inspectorDcBar {
    background-color: #10161f;
    border: none;
    border-radius: 3px;
    max-height: 6px;
    min-height: 6px;
    text-align: center;
}
QProgressBar#inspectorDcBar::chunk {
    background-color: #5b9dff;
    border-radius: 3px;
}
QSplitter::handle:horizontal {
    background-color: #232e3f;
    width: 1px;
}
QSplitter::handle:horizontal:hover {
    background-color: #5b9dff;
}
QFrame#viewportHudPill, QFrame#floatingAnimPill {
    background-color: rgba(21, 28, 38, 228);
    border: 1px solid #2f3e54;
    border-radius: 10px;
}
QLabel#hudSelectionChip {
    background-color: rgba(29, 48, 80, 232);
    color: #8abcff;
    border: 1px solid #3b639b;
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}
QFrame#floatingInspectorCard {
    background-color: rgba(21, 28, 38, 235);
    border: 1px solid #334155;
    border-radius: 10px;
}
QFrame#floatingInspectorCard[embedded="true"] {
    background-color: transparent;
    border: none;
    border-radius: 0px;
}
QFrame#bottomDrawer {
    background-color: #151c26;
    border-top: 1px solid #232e3f;
}
QFrame#bottomDrawerBar {
    background-color: #151c26;
    border-bottom: 1px solid #232e3f;
    min-height: 32px;
    max-height: 32px;
}
QPushButton#bottomDrawerToggleBtn {
    background-color: transparent;
    color: #a9b8c8;
    border: none;
    border-radius: 4px;
    padding: 2px 6px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#bottomDrawerToggleBtn:hover {
    background-color: #1a2230;
    color: #e6edf5;
}
QPushButton#bottomDrawerClearBtn {
    background-color: transparent;
    color: #74869a;
    border: none;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 11px;
}
QPushButton#bottomDrawerClearBtn:hover {
    background-color: #1d2736;
    color: #e6edf5;
}
QPushButton#treeActionBtn {
    padding: 3px 5px;
    font-size: 11px;
    min-width: 0px;
}
QPushButton#resultCenterTabButton {
    background-color: transparent;
    color: #74869a;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 0px;
    padding: 4px 10px;
    font-size: 12px;
}
QPushButton#resultCenterTabButton:hover {
    color: #e6edf5;
    background-color: #1a2230;
}
QPushButton#resultCenterTabButton:checked {
    color: #5b9dff;
    font-weight: 600;
    border-bottom: 2px solid #5b9dff;
}
QLabel#resultMsgCountBadge {
    background-color: #1d3050;
    color: #8abcff;
    border-radius: 8px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 600;
}
QToolButton#resultExpandBtn {
    background-color: transparent;
    color: #74869a;
    border: none;
    border-radius: 4px;
    padding: 3px;
}
QToolButton#resultExpandBtn:hover {
    background-color: #1d2736;
    color: #5b9dff;
}
QFrame#bottomDrawerBody {
    background-color: #10161f;
    border: none;
}
QPushButton[chip="true"] {
    background-color: #1a2230;
    color: #74869a;
    border: 1px solid #232e3f;
    border-radius: 12px;
    padding: 3px 10px;
}
QPushButton[chip="true"]:hover {
    color: #e6edf5;
    border-color: #5b9dff;
}
QPushButton[chip="true"]:checked {
    background-color: #1d3050;
    color: #5b9dff;
    border-color: #5b9dff;
    font-weight: 600;
}
QFrame#collapsibleSection {
    background-color: #1a2230;
    border: none;
    border-radius: 8px;
}
QPushButton#sectionHeaderBtn {
    background-color: transparent;
    color: #8abcff;
    border: none;
    border-radius: 6px;
    padding: 5px 8px;
    text-align: left;
    font-weight: 600;
}
QPushButton#sectionHeaderBtn:hover {
    background-color: #1d2736;
}
"""

_LIGHT_ENGINEERING_QSS = """
QMainWindow, QWidget {
    background-color: #eef1f6;
    color: #17222e;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 12px;
}
QLabel {
    background-color: transparent;
}
QMenuBar {
    background-color: #ffffff;
    color: #17222e;
    border-bottom: 1px solid #e2e7ef;
}
QMenuBar::item:selected, QMenu::item:selected {
    background-color: #eef3fa;
}
QMenu {
    background-color: #ffffff;
    color: #17222e;
    border: 1px solid #cfd8e4;
}
QToolBar {
    background-color: #ffffff;
    border: none;
    border-bottom: 1px solid #e2e7ef;
    spacing: 4px;
    padding: 4px;
}
QToolButton {
    background-color: #ffffff;
    color: #4b5b6c;
    border: 1px solid #cfd8e4;
    border-radius: 6px;
    padding: 4px 8px;
}
QToolButton:hover {
    background-color: rgba(36, 99, 212, 0.12);
    border-color: #2463d4;
}
QToolButton:checked {
    background-color: #2463d4;
    border-color: #1a4faf;
    color: #ffffff;
}
QDockWidget {
    titlebar-close-icon: none;
    color: #17222e;
}
QDockWidget::title {
    background-color: #ffffff;
    padding: 6px;
    border-bottom: 1px solid #e2e7ef;
    font-weight: 600;
}
QGroupBox {
    background-color: #ffffff;
    border: 1px solid #cfd8e4;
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
    color: #1a4faf;
    font-weight: 600;
}
QFrame#analysisStrip {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e7ef;
}
QFrame#animationBar {
    background-color: #ffffff;
    border-top: 1px solid #e2e7ef;
}
QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QLineEdit, QPlainTextEdit, QTableWidget {
    background-color: #ffffff;
    color: #17222e;
    border: 1px solid #cfd8e4;
    border-radius: 5px;
    padding: 2px 6px;
}
QComboBox, QSpinBox, QDoubleSpinBox {
    min-height: 22px;
}
QDoubleSpinBox#compactCoordSpin {
    padding: 2px 4px;
}
QDoubleSpinBox#compactCoordSpin::up-button,
QDoubleSpinBox#compactCoordSpin::down-button {
    width: 0px;
    border: none;
}
QHeaderView::section {
    background-color: #f7f9fc;
    color: #17222e;
    border: 1px solid #cfd8e4;
    padding: 4px;
}
QTabWidget#documentTabs::pane {
    border: none;
    background-color: #eef1f6;
}
QTabWidget#documentTabs QTabBar {
    background-color: #f7f9fc;
    border-bottom: 1px solid #e2e7ef;
}
QTabWidget#documentTabs QTabBar::tab {
    background-color: transparent;
    color: #8593a3;
    padding: 6px 14px;
    border: none;
    border-bottom: 2px solid transparent;
    font-size: 12px;
}
QTabWidget#documentTabs QTabBar::tab:hover {
    color: #4b5b6c;
    background-color: #eef3fa;
}
QTabWidget#documentTabs QTabBar::tab:selected {
    background-color: #ffffff;
    color: #17222e;
    font-weight: 600;
    border-bottom: 2px solid #2463d4;
}
QPushButton {
    background-color: #ffffff;
    color: #17222e;
    border: 1px solid #cfd8e4;
    border-radius: 6px;
    padding: 4px 10px;
}
QPushButton:hover {
    background-color: #eef3fa;
    border-color: #2463d4;
}
QSlider::groove:horizontal {
    height: 4px;
    border-radius: 2px;
    background-color: #cfd8e4;
}
QSlider::sub-page:horizontal {
    background-color: #2463d4;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    width: 14px;
    margin: -6px 0;
    border-radius: 7px;
    background-color: #2463d4;
}
QStatusBar {
    background-color: #ffffff;
    color: #8593a3;
    border-top: 1px solid #e2e7ef;
    min-height: 24px;
    max-height: 24px;
    font-size: 11px;
}
QLabel#statusSolveLabel {
    color: #15803d;
    background-color: #e7f6ec;
    border-radius: 9px;
    padding: 1px 8px;
    font-weight: 600;
    font-size: 11px;
}
QPushButton#statusAiBtn {
    background-color: transparent;
    color: #0e9bb5;
    border: none;
    border-radius: 4px;
    padding: 1px 8px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#statusAiBtn:hover {
    background-color: #e6f7fa;
}

/* B+C Components Dedicated Selectors (Light) */
QFrame#workflowHeader {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e7ef;
    min-height: 40px;
    max-height: 40px;
}
QToolButton#headerAppMenuBtn {
    background-color: transparent;
    color: #17222e;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px 8px;
    font-weight: 600;
    font-size: 13px;
}
QToolButton#headerAppMenuBtn:hover {
    background-color: #eef3fa;
}
QToolButton#headerAppMenuBtn::menu-indicator {
    image: none;
    width: 0px;
}
QLabel#headerProjectLabel {
    background-color: transparent;
    color: #4b5b6c;
    font-size: 12px;
    font-weight: 500;
    padding: 0 2px;
}
QLabel#headerDirtyDot {
    color: #b45309;
    font-size: 12px;
    font-weight: 700;
}
QToolButton#headerSaveBtn,
QToolButton#headerUndoBtn,
QToolButton#headerRedoBtn,
QToolButton#headerTreeToggleBtn,
QToolButton#headerInspToggleBtn,
QToolButton#headerThemeBtn {
    background-color: transparent;
    color: #4b5b6c;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px;
}
QToolButton#headerSaveBtn:hover,
QToolButton#headerUndoBtn:hover,
QToolButton#headerRedoBtn:hover,
QToolButton#headerTreeToggleBtn:hover,
QToolButton#headerInspToggleBtn:hover,
QToolButton#headerThemeBtn:hover {
    background-color: #eef3fa;
    color: #2463d4;
}
QToolButton#headerTreeToggleBtn:checked,
QToolButton#headerInspToggleBtn:checked {
    background-color: #e8f0fe;
    color: #2463d4;
}
QPushButton#headerVpLayoutBtn {
    background-color: #f1f4f9;
    color: #4b5b6c;
    border: 1px solid #cfd8e4;
    border-radius: 11px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#headerVpLayoutBtn:hover {
    border-color: #2463d4;
    color: #2463d4;
}
QToolButton#headerExportBtn {
    background-color: #2463d4;
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 4px 12px;
    font-size: 12px;
    font-weight: 600;
}
QToolButton#headerExportBtn:hover {
    background-color: #1a4faf;
}
QToolButton#headerExportBtn::menu-indicator {
    image: none;
    width: 0px;
}
QPushButton#workflowPillBtn {
    background-color: #f1f4f9;
    color: #8593a3;
    border: 1px solid #cfd8e4;
    border-radius: 14px;
    padding: 4px 12px;
}
QPushButton#workflowPillBtn:hover {
    color: #17222e;
    border-color: #2463d4;
}
QPushButton#workflowPillBtn[active="true"], QPushButton#workflowPillBtn:checked {
    background-color: #e8f0fe;
    color: #2463d4;
    border-color: #2463d4;
    font-weight: 600;
}
/* Ribbon (context toolbar) */
QFrame#ribbonBar, QToolBar#ribbonBar {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e7ef;
}
QFrame#ribbonTabRow {
    background-color: #f7f9fc;
    border-bottom: 1px solid #e2e7ef;
}
QPushButton#ribbonTabBtn {
    background-color: transparent;
    color: #8593a3;
    border: none;
    border-bottom: 2.5px solid transparent;
    border-radius: 0px;
    padding: 5px 12px 4px 12px;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#ribbonTabBtn:hover {
    color: #4b5b6c;
    background-color: #eef3fa;
}
QPushButton#ribbonTabBtn:checked {
    color: #2463d4;
    font-weight: 600;
    border-bottom: 2.5px solid #2463d4;
}
QToolButton#ribbonCollapseBtn {
    background-color: transparent;
    color: #8593a3;
    border: none;
    border-radius: 5px;
    padding: 3px;
}
QToolButton#ribbonCollapseBtn:hover {
    background-color: #eef3fa;
    color: #2463d4;
}
QFrame#ribbonBody {
    background-color: #ffffff;
}
QFrame#ribbonGroup {
    background-color: transparent;
    border-right: 1px solid #e2e7ef;
}
QFrame#ribbonGroup[last="true"] {
    border-right: none;
}
QToolButton#ribbonBtn {
    background-color: transparent;
    color: #4b5b6c;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px 5px;
    font-size: 11px;
}
QToolButton#ribbonBtn:hover {
    background-color: #eef3fa;
    color: #2463d4;
}
QToolButton#ribbonBtn:checked, QToolButton#ribbonBtn[on="true"] {
    background-color: #e8f0fe;
    color: #2463d4;
    border: 1px solid #c5d9fb;
}
QLabel#ribbonGroupCaption {
    color: #8593a3;
    font-size: 10px;
}
QFrame#activityRail {
    background-color: #ffffff;
    border-right: 1px solid #e2e7ef;
    min-width: 52px;
    max-width: 52px;
}
QToolButton#railBtn {
    background-color: transparent;
    color: #8593a3;
    border: none;
    border-left: 2.5px solid transparent;
    border-radius: 6px;
    padding: 6px;
    margin: 2px 6px;
}
QToolButton#railBtn:hover {
    background-color: #eef3fa;
    color: #2463d4;
}
QToolButton#railBtn:checked {
    background-color: #e8f0fe;
    color: #2463d4;
    border-left: 2.5px solid #2463d4;
}
QFrame#sideDrawer {
    background-color: #ffffff;
    border-right: 1px solid #e2e7ef;
}
QFrame#sideFooterBar {
    background-color: #f7f9fc;
    border-top: 1px solid #e2e7ef;
    min-height: 28px;
}
QToolButton#sideCollapsedHandle, QFrame#sideCollapsedHandle {
    background-color: #ffffff;
    color: #4b5b6c;
    border: none;
    border-right: 1px solid #e2e7ef;
    border-radius: 0px;
    padding: 8px 2px;
    font-size: 11px;
}
QToolButton#sideCollapsedHandle:hover {
    background-color: #eef3fa;
    color: #2463d4;
}
QToolButton#inspectorCollapsedHandle, QFrame#inspectorCollapsedHandle {
    background-color: #ffffff;
    color: #4b5b6c;
    border: none;
    border-left: 1px solid #e2e7ef;
    border-radius: 0px;
    padding: 8px 2px;
    font-size: 11px;
}
QToolButton#inspectorCollapsedHandle:hover {
    background-color: #eef3fa;
    color: #2463d4;
}
QToolButton#inspectorClearButton, QToolButton#inspectorCollapseButton {
    background-color: transparent;
    color: #4b5b6c;
    border: none;
    border-radius: 5px;
    padding: 2px;
}
QToolButton#inspectorClearButton:hover, QToolButton#inspectorCollapseButton:hover {
    background-color: #eef3fa;
    color: #2463d4;
}
QToolButton#collapsedHandleBtn {
    background-color: transparent;
    color: #8593a3;
    border: none;
    border-radius: 4px;
    padding: 2px;
}
QToolButton#collapsedHandleBtn:hover {
    background-color: #eef3fa;
    color: #2463d4;
}
QFrame#inspectorPanel {
    background-color: #ffffff;
    border-left: 1px solid #e2e7ef;
}
QFrame#inspectorHeaderBar {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e7ef;
}
QFrame#inspectorSummaryCard {
    background-color: #f7f9fc;
    border: 1px solid #e2e7ef;
    border-radius: 8px;
}
QFrame#inspectorVerdictCard[status="pass"] {
    background-color: #e7f6ec;
    border: 1px solid #b7e3c5;
    border-radius: 8px;
}
QFrame#inspectorVerdictCard[status="fail"] {
    background-color: #fdecec;
    border: 1px solid #f5bcbc;
    border-radius: 8px;
}
QFrame#inspectorVerdictCard[status="neutral"] {
    background-color: #f7f9fc;
    border: 1px solid #e2e7ef;
    border-radius: 8px;
}
QProgressBar#inspectorDcBar {
    background-color: #e2e7ef;
    border: none;
    border-radius: 3px;
    max-height: 6px;
    min-height: 6px;
    text-align: center;
}
QProgressBar#inspectorDcBar::chunk {
    background-color: #2463d4;
    border-radius: 3px;
}
QSplitter::handle:horizontal {
    background-color: #e2e7ef;
    width: 1px;
}
QSplitter::handle:horizontal:hover {
    background-color: #2463d4;
}
QFrame#viewportHudPill, QFrame#floatingAnimPill {
    background-color: rgba(255, 255, 255, 238);
    border: 1px solid #cfd8e4;
    border-radius: 10px;
}
QLabel#hudSelectionChip {
    background-color: rgba(232, 240, 254, 242);
    color: #1a4faf;
    border: 1px solid #aec9f7;
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}
QFrame#floatingInspectorCard {
    background-color: rgba(255, 255, 255, 242);
    border: 1px solid #cfd8e4;
    border-radius: 10px;
}
QFrame#floatingInspectorCard[embedded="true"] {
    background-color: transparent;
    border: none;
    border-radius: 0px;
}
QFrame#bottomDrawer {
    background-color: #ffffff;
    border-top: 1px solid #e2e7ef;
}
QFrame#bottomDrawerBar {
    background-color: #f7f9fc;
    border-bottom: 1px solid #e2e7ef;
    min-height: 32px;
    max-height: 32px;
}
QPushButton#bottomDrawerToggleBtn {
    background-color: transparent;
    color: #4b5b6c;
    border: none;
    border-radius: 4px;
    padding: 2px 6px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#bottomDrawerToggleBtn:hover {
    background-color: #eef3fa;
    color: #17222e;
}
QPushButton#bottomDrawerClearBtn {
    background-color: transparent;
    color: #8593a3;
    border: none;
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 11px;
}
QPushButton#bottomDrawerClearBtn:hover {
    background-color: #eef3fa;
    color: #17222e;
}
QPushButton#treeActionBtn {
    padding: 3px 5px;
    font-size: 11px;
    min-width: 0px;
}
QPushButton#resultCenterTabButton {
    background-color: transparent;
    color: #8593a3;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 0px;
    padding: 4px 10px;
    font-size: 12px;
}
QPushButton#resultCenterTabButton:hover {
    color: #17222e;
    background-color: #eef3fa;
}
QPushButton#resultCenterTabButton:checked {
    color: #2463d4;
    font-weight: 600;
    border-bottom: 2px solid #2463d4;
}
QLabel#resultMsgCountBadge {
    background-color: #e8f0fe;
    color: #2463d4;
    border-radius: 8px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 600;
}
QToolButton#resultExpandBtn {
    background-color: transparent;
    color: #8593a3;
    border: none;
    border-radius: 4px;
    padding: 3px;
}
QToolButton#resultExpandBtn:hover {
    background-color: #eef3fa;
    color: #2463d4;
}
QFrame#bottomDrawerBody {
    background-color: #ffffff;
    border: none;
}
QPushButton[chip="true"] {
    background-color: #f1f4f9;
    color: #8593a3;
    border: 1px solid #cfd8e4;
    border-radius: 12px;
    padding: 3px 10px;
}
QPushButton[chip="true"]:hover {
    color: #17222e;
    border-color: #2463d4;
}
QPushButton[chip="true"]:checked {
    background-color: #e8f0fe;
    color: #2463d4;
    border-color: #2463d4;
    font-weight: 600;
}
QFrame#collapsibleSection {
    background-color: #ffffff;
    border: 1px solid #e2e7ef;
    border-radius: 8px;
}
QPushButton#sectionHeaderBtn {
    background-color: transparent;
    color: #2463d4;
    border: none;
    border-radius: 6px;
    padding: 5px 8px;
    text-align: left;
    font-weight: 600;
}
QPushButton#sectionHeaderBtn:hover {
    background-color: #eef3fa;
}
"""

_BG_PRESET_ITEMS: list[tuple[str, str]] = [
    ("工程浅灰", "#eef1f6"),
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
    """Return shared dark/light UI & canvas color tokens for viewer submodules.

    The palette follows the StructAI-Hub UI redesign tokens. New design keys
    (``app``/``surface``/``brand``/...) are exposed alongside the legacy keys
    (``bg_window``/``accent``/...) which are kept as compatible aliases.
    """
    if light:
        tokens: dict[str, str] = {
            # --- redesign palette (light modern engineering) ---
            "app": "#eef1f6",
            "surface": "#ffffff",
            "surface2": "#f7f9fc",
            "surface3": "#f1f4f9",
            "hover": "#eef3fa",
            "active": "#e4edfb",
            "border": "#e2e7ef",
            "strong": "#cfd8e4",
            "text": "#17222e",
            "text2": "#4b5b6c",
            "text3": "#8593a3",
            "brand": "#2463d4",
            "brand_strong": "#1a4faf",
            "brand_soft": "#e8f0fe",
            "ok": "#15803d",
            "ok_bg": "#e7f6ec",
            "warn": "#b45309",
            "warn_bg": "#fdf3e3",
            "err": "#d13438",
            "err_bg": "#fdecec",
            "ai": "#0e9bb5",
            # --- canvas / grid ---
            "bg_canvas": "#fbfcfe",
            "grid_minor": "#e2e7ef",
            "grid_major": "#cfd8e4",
            "axis_line": "#8593a3",
        }
    else:
        tokens = {
            # --- redesign palette (dark) ---
            "app": "#0e131b",
            "surface": "#151c26",
            "surface2": "#1a2230",
            "surface3": "#10161f",
            "hover": "#1d2736",
            "active": "#1f3350",
            "border": "#232e3f",
            "strong": "#334155",
            "text": "#e6edf5",
            "text2": "#a9b8c8",
            "text3": "#74869a",
            "brand": "#5b9dff",
            "brand_strong": "#8abcff",
            "brand_soft": "#1d3050",
            "ok": "#4ade80",
            "ok_bg": "#14301f",
            "warn": "#fbbf24",
            "warn_bg": "#33260f",
            "err": "#f87171",
            "err_bg": "#3a1b1d",
            "ai": "#22d3ee",
            # --- canvas / grid ---
            "bg_canvas": "#161e29",
            "grid_minor": "#1a2230",
            "grid_major": "#232e3f",
            "axis_line": "#74869a",
        }

    # Legacy compatible aliases (kept for existing panels / layout2d painters).
    tokens.update(
        {
            "bg_window": tokens["app"],
            "bg_surface": tokens["surface"],
            "bg_elevated": tokens["surface2"],
            "border_subtle": tokens["border"],
            "text_primary": tokens["text"],
            "text_secondary": tokens["text2"],
            "text_muted": tokens["text3"],
            "accent": tokens["brand"],
            "accent_soft": tokens["brand_soft"],
            "status_ok_bg": tokens["ok_bg"],
            "status_ok_fg": tokens["ok"],
            "status_warn_bg": tokens["warn_bg"],
            "status_warn_fg": tokens["warn"],
            "status_err_bg": tokens["err_bg"],
            "status_err_fg": tokens["err"],
        }
    )
    return tokens


def _apply_indicator_qss() -> None:
    global _DARK_ENGINEERING_QSS, _LIGHT_ENGINEERING_QSS
    _DARK_ENGINEERING_QSS = _DARK_ENGINEERING_QSS + build_indicator_qss(light=False)
    _LIGHT_ENGINEERING_QSS = _LIGHT_ENGINEERING_QSS + build_indicator_qss(light=True)


_apply_indicator_qss()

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
    "build_indicator_qss",
    "get_theme_tokens",
]
