"""Reusable B+C viewer chrome widgets: workflow header, activity rail, and bottom drawer."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QAction, QFontMetrics, QIcon, QResizeEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


def _try_load_svg_icon(name: str, *, light: bool) -> QIcon:
    """Lazily resolve an icon from ``structai.viewer.svg_icons`` if available."""
    try:
        from structai.viewer import svg_icons  # type: ignore[attr-defined]
    except Exception:
        return QIcon()

    color = "#1e293b" if light else "#dbe4ef"
    for fn_name in ("get_icon", "load_icon", "svg_icon", "make_icon"):
        fn = getattr(svg_icons, fn_name, None)
        if not callable(fn):
            continue
        for kwargs in (
            {"light": light},
            {"color": color},
            {},
        ):
            try:
                icon = fn(name, **kwargs)
            except TypeError:
                continue
            except Exception:
                return QIcon()
            if isinstance(icon, QIcon) and not icon.isNull():
                return icon
    return QIcon()


class WorkflowHeaderBar(QFrame):
    """Compact top chrome bar with menu/quick actions, segmented workflow pills, and viewport controls."""

    workflowSelected = Signal(str)

    WORKFLOW_ITEMS: tuple[tuple[str, str], ...] = (
        ("modeling", "建模"),
        ("analysis", "分析"),
        ("results", "云图"),
        ("detail", "节点FEA"),
        ("code", "校核"),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("workflowHeader")
        self.setFixedHeight(42)

        self._updating = False
        self.workflow_buttons: dict[str, QPushButton] = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(6)

        # Left cluster: menu, brand, quick actions
        self.menu_btn = QToolButton(self)
        self.menu_btn.setObjectName("headerMenuBtn")
        self.menu_btn.setText("≡")
        self.menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_btn.setToolTip("主菜单")
        self.menu_btn.setAutoRaise(True)
        layout.addWidget(self.menu_btn)

        self.brand_icon_label = QLabel(self)
        self.brand_icon_label.setObjectName("headerBrandIcon")
        self.brand_icon_label.setFixedSize(22, 22)
        from pathlib import Path as _Path

        _icon_file = _Path(__file__).resolve().parent / "assets" / "structai_icon.png"
        if _icon_file.is_file():
            _pm = QIcon(str(_icon_file)).pixmap(22, 22)
            self.brand_icon_label.setPixmap(_pm)
            layout.addWidget(self.brand_icon_label)
        else:
            self.brand_icon_label.hide()

        self.brand_label = QLabel("StructAI-Hub", self)
        self.brand_label.setObjectName("headerBrandLabel")
        self.brand_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.brand_label)

        self.new_btn = self._make_quick_btn(
            "headerNewBtn", "新建", "新建空白结构模型 (Ctrl+N)", layout
        )
        self.open_btn = self._make_quick_btn("headerOpenBtn", "打开", "打开模型 / 结果", layout)
        self.save_btn = self._make_quick_btn("headerSaveBtn", "保存", "保存工程", layout)
        self.undo_btn = self._make_quick_btn("headerUndoBtn", "撤销", "撤销", layout)
        self.redo_btn = self._make_quick_btn("headerRedoBtn", "重做", "重做", layout)

        # Center cluster: exclusive segmented workflow pills
        layout.addStretch(1)

        self.workflow_group = QFrame(self)
        self.workflow_group.setObjectName("workflowPillGroup")
        pill_layout = QHBoxLayout(self.workflow_group)
        pill_layout.setContentsMargins(2, 2, 2, 2)
        pill_layout.setSpacing(2)

        self._btn_group = QButtonGroup(self)
        self._btn_group.setExclusive(True)

        for key, label in self.WORKFLOW_ITEMS:
            btn = QPushButton(label, self.workflow_group)
            btn.setObjectName("workflowPillBtn")
            btn.setCheckable(True)
            btn.setMinimumWidth(0)
            btn.clicked.connect(lambda _checked=False, k=key: self._on_workflow_clicked(k))
            self._btn_group.addButton(btn)
            pill_layout.addWidget(btn)
            self.workflow_buttons[key] = btn

        layout.addWidget(self.workflow_group)
        layout.addStretch(1)

        # Right cluster: viewport layout selector, background theme toggle, export menu
        self.split_combo = QComboBox(self)
        self.split_combo.setObjectName("headerSplitCombo")
        self.split_combo.addItem("单视口 1×1", "1x1")
        self.split_combo.addItem("左右分屏 1×2", "1x2")
        self.split_combo.addItem("四分屏 2×2", "2x2")
        self.split_combo.setToolTip("视口分屏布局")
        layout.addWidget(self.split_combo)

        self.theme_toggle_btn = QToolButton(self)
        self.theme_toggle_btn.setObjectName("headerThemeBtn")
        self.theme_toggle_btn.setText("◐")
        self.theme_toggle_btn.setToolTip("切换深色/纯白背景")
        self.theme_toggle_btn.setAutoRaise(True)
        layout.addWidget(self.theme_toggle_btn)

        self.export_menu_btn = QToolButton(self)
        self.export_menu_btn.setObjectName("headerExportBtn")
        self.export_menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.export_menu_btn.setText("导出 ▾")
        self.export_menu_btn.setToolTip("导出截图 / 四视图 / 动画 / YJK / ETABS")
        self.export_menu_btn.setAutoRaise(True)
        layout.addWidget(self.export_menu_btn)

        self.set_active_workflow("modeling")
        self.apply_icon_theme(False)

    def _make_quick_btn(
        self,
        object_name: str,
        text: str,
        tooltip: str,
        parent_layout: QHBoxLayout,
    ) -> QToolButton:
        btn = QToolButton(self)
        btn.setObjectName(object_name)
        btn.setText(text)
        btn.setToolTip(tooltip)
        btn.setAutoRaise(True)
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        parent_layout.addWidget(btn)
        return btn

    def _on_workflow_clicked(self, key: str) -> None:
        if self._updating:
            return
        self.set_active_workflow(key)
        self.workflowSelected.emit(key)

    def set_active_workflow(self, key: str) -> None:
        """Select a workflow pill programmatically without emitting ``workflowSelected``."""
        if key not in self.workflow_buttons:
            return
        self._updating = True
        try:
            with QSignalBlocker(self._btn_group):
                for btn_key, btn in self.workflow_buttons.items():
                    with QSignalBlocker(btn):
                        btn.setChecked(btn_key == key)
        finally:
            self._updating = False

    def active_workflow(self) -> str:
        """Return the currently checked workflow key."""
        for key, btn in self.workflow_buttons.items():
            if btn.isChecked():
                return key
        return "modeling"

    def apply_icon_theme(self, light: bool) -> None:
        """Refresh optional SVG icons and brand accent styling for light/dark themes."""
        accent = "#0284c7" if light else "#38bdf8"
        self.brand_label.setStyleSheet(
            f"font-weight: 700; color: {accent}; padding: 0 4px; background: transparent;"
        )

        theme_icon_name = "theme_dark" if light else "theme_light"
        icon_targets: tuple[tuple[QToolButton, str, str], ...] = (
            (self.menu_btn, "menu", "≡"),
            (self.new_btn, "new_file", "新建"),
            (self.open_btn, "open", "打开"),
            (self.save_btn, "save", "保存"),
            (self.undo_btn, "undo", "撤销"),
            (self.redo_btn, "redo", "重做"),
            (self.theme_toggle_btn, theme_icon_name, "◐"),
            (self.export_menu_btn, "export", "导出 ▾"),
        )
        for btn, icon_name, fallback_text in icon_targets:
            icon = _try_load_svg_icon(icon_name, light=light)
            btn.setIcon(icon)
            if not icon.isNull():
                btn.setIconSize(QSize(16, 16))
                if btn in (self.menu_btn, self.theme_toggle_btn):
                    btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            btn.setText(fallback_text)


class ActivityRail(QFrame):
    """48px vertical activity rail that controls the left drawer page and collapse state."""

    pageToggled = Signal(str, bool)
    copilotToggled = Signal(bool)
    preferencesRequested = Signal()

    RAIL_ITEMS: tuple[tuple[str, str, str], ...] = (
        ("pipeline", "流程", "流程树 / 模型树 (Pipeline & Model Tree)"),
        ("filter", "过滤", "切面与过滤 (Slice & Filter)"),
        ("edit", "建模", "手工建模与编辑 (Manual Modeling & Edit)"),
        ("vtu", "节点", "Abaqus 节点与剖切 (Node FEA & View Cut)"),
        ("solve", "求解", "分析求解与规范校核 (Analysis & Code Check)"),
        ("style", "样式", "色阶与显示样式 (Colormap & Display Style)"),
        ("scene", "场景", "游戏场景与建筑配景 (Rhino 3DM / GLB / OBJ / STL)"),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("activityRail")
        self.setFixedWidth(48)

        self._active_key: str = "pipeline"
        self._drawer_open: bool = True
        self.buttons: dict[str, QToolButton] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 8, 4, 8)
        layout.setSpacing(6)

        for key, fallback_text, tooltip in self.RAIL_ITEMS:
            btn = QToolButton(self)
            btn.setObjectName("railBtn")
            btn.setFixedSize(40, 40)
            btn.setCheckable(True)
            btn.setText(fallback_text)
            btn.setToolTip(tooltip)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            btn.clicked.connect(lambda _checked=False, k=key: self._on_rail_clicked(k))
            layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
            self.buttons[key] = btn

        layout.addStretch(1)

        self.copilot_btn = QToolButton(self)
        self.copilot_btn.setObjectName("railBtn")
        self.copilot_btn.setFixedSize(40, 40)
        self.copilot_btn.setCheckable(True)
        self.copilot_btn.setText("AI")
        self.copilot_btn.setToolTip("AI Copilot (Ctrl+L)")
        self.copilot_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.copilot_btn.toggled.connect(self.copilotToggled.emit)
        layout.addWidget(self.copilot_btn, 0, Qt.AlignmentFlag.AlignHCenter)

        self.prefs_btn = QToolButton(self)
        self.prefs_btn.setObjectName("railBtn")
        self.prefs_btn.setFixedSize(40, 40)
        self.prefs_btn.setText("设置")
        self.prefs_btn.setToolTip("图形首选项 (Ctrl+,)")
        self.prefs_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.prefs_btn.clicked.connect(self.preferencesRequested.emit)
        layout.addWidget(self.prefs_btn, 0, Qt.AlignmentFlag.AlignHCenter)

        self.set_active_page("pipeline", True)
        self.apply_icon_theme(False)

    def _on_rail_clicked(self, key: str) -> None:
        if key == self._active_key and self._drawer_open:
            self.set_active_page(key, False)
            self.pageToggled.emit(key, False)
            return
        self.set_active_page(key, True)
        self.pageToggled.emit(key, True)

    def set_active_page(self, key: str, drawer_open: bool = True) -> None:
        """Update active page and button checked states without emitting ``pageToggled``."""
        if key not in self.buttons:
            return
        self._active_key = key
        self._drawer_open = bool(drawer_open)
        for btn_key, btn in self.buttons.items():
            with QSignalBlocker(btn):
                btn.setChecked(self._drawer_open and btn_key == key)

    def active_page(self) -> str:
        """Return the active rail page key."""
        return self._active_key

    def is_drawer_open(self) -> bool:
        """Return whether the associated side drawer is currently open."""
        return self._drawer_open

    def apply_icon_theme(self, light: bool) -> None:
        """Refresh optional SVG icons on rail buttons, falling back to 2-char labels."""
        for key, fallback_text, _tooltip in self.RAIL_ITEMS:
            btn = self.buttons[key]
            icon = _try_load_svg_icon(f"rail_{key}", light=light)
            if icon.isNull():
                icon = _try_load_svg_icon(key, light=light)
            if not icon.isNull():
                btn.setIcon(icon)
                btn.setIconSize(QSize(20, 20))
                btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            else:
                btn.setIcon(QIcon())
                btn.setText(fallback_text)
                btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

        copilot_icon = _try_load_svg_icon("copilot", light=light)
        if not copilot_icon.isNull():
            self.copilot_btn.setIcon(copilot_icon)
            self.copilot_btn.setIconSize(QSize(20, 20))
            self.copilot_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        else:
            self.copilot_btn.setIcon(QIcon())
            self.copilot_btn.setText("AI")
            self.copilot_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

        prefs_icon = _try_load_svg_icon("preferences", light=light)
        if prefs_icon.isNull():
            prefs_icon = _try_load_svg_icon("settings", light=light)
        if not prefs_icon.isNull():
            self.prefs_btn.setIcon(prefs_icon)
            self.prefs_btn.setIconSize(QSize(20, 20))
            self.prefs_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        else:
            self.prefs_btn.setIcon(QIcon())
            self.prefs_btn.setText("设置")
            self.prefs_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)


class CollapsibleBottomDrawer(QFrame):
    """Collapsible bottom console drawer with single-line latest log preview."""

    toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("bottomDrawer")

        self._expanded: bool = False
        self._latest_full_text: str = "就绪"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Header bar
        self.header_bar = QFrame(self)
        self.header_bar.setObjectName("bottomDrawerBar")
        self.header_bar.setFixedHeight(28)

        bar_layout = QHBoxLayout(self.header_bar)
        bar_layout.setContentsMargins(8, 2, 8, 2)
        bar_layout.setSpacing(6)

        self.toggle_btn = QPushButton("▸ 控制台日志", self.header_bar)
        self.toggle_btn.setObjectName("bottomDrawerToggleBtn")
        self.toggle_btn.setFlat(True)
        self.toggle_btn.clicked.connect(self.toggle)
        bar_layout.addWidget(self.toggle_btn)

        self.latest_label = QLabel(self._latest_full_text, self.header_bar)
        self.latest_label.setObjectName("bottomDrawerLatestLabel")
        self.latest_label.setStyleSheet("color: #94a3b8; background: transparent;")
        self.latest_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar_layout.addWidget(self.latest_label, 1)

        self.clear_btn = QPushButton("清空", self.header_bar)
        self.clear_btn.setObjectName("bottomDrawerClearBtn")
        self.clear_btn.clicked.connect(self.clear_logs)
        bar_layout.addWidget(self.clear_btn)

        layout.addWidget(self.header_bar)

        # Collapsible body
        self.body = QFrame(self)
        self.body.setObjectName("bottomDrawerBody")
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(6, 4, 6, 6)
        body_layout.setSpacing(0)

        self.log_view = QPlainTextEdit(self.body)
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(140)
        body_layout.addWidget(self.log_view)

        self.body.setVisible(False)
        layout.addWidget(self.body)

        self._toggle_action = QAction("控制台日志", self)
        self._toggle_action.setCheckable(True)
        self._toggle_action.setChecked(False)
        self._toggle_action.toggled.connect(self._on_toggle_action)

    def _on_toggle_action(self, checked: bool) -> None:
        if checked and not self.isVisible():
            self.setVisible(True)
        self.set_expanded(checked)

    def _update_latest_elide(self) -> None:
        metrics = QFontMetrics(self.latest_label.font())
        avail = max(40, self.latest_label.width())
        elided = metrics.elidedText(self._latest_full_text, Qt.TextElideMode.ElideRight, avail)
        self.latest_label.setText(elided)
        self.latest_label.setToolTip(self._latest_full_text)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_latest_elide()

    def set_expanded(self, expanded: bool) -> None:
        """Expand or collapse the log drawer body."""
        target = bool(expanded)
        changed = target != self._expanded
        self._expanded = target
        self.body.setVisible(target)
        self.toggle_btn.setText("▾ 控制台日志" if target else "▸ 控制台日志")
        with QSignalBlocker(self._toggle_action):
            self._toggle_action.setChecked(target)
        if changed:
            self.toggled.emit(target)

    def is_expanded(self) -> bool:
        """Return whether the drawer body is currently expanded."""
        return self._expanded

    def toggle(self) -> None:
        """Toggle between collapsed and expanded states."""
        self.set_expanded(not self._expanded)

    def append_log(self, message: str) -> None:
        """Append a message to ``log_view`` and refresh the single-line header preview."""
        text = str(message).rstrip("\r\n")
        self.log_view.appendPlainText(text)
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if lines:
            self._latest_full_text = " ".join(lines[-1].split())
        self._update_latest_elide()

    def clear_logs(self) -> None:
        """Clear all log entries and reset the preview label."""
        self.log_view.clear()
        self._latest_full_text = "就绪"
        self._update_latest_elide()

    def widget(self) -> QPlainTextEdit:
        """Compatibility helper mirroring ``QDockWidget.widget()``."""
        return self.log_view

    def toggleViewAction(self) -> QAction:
        """Compatibility helper mirroring ``QDockWidget.toggleViewAction()``."""
        return self._toggle_action

    def setFloating(self, floating: bool) -> None:
        """Compatibility no-op mirroring ``QDockWidget.setFloating()``."""
        _ = floating


__all__ = ["WorkflowHeaderBar", "ActivityRail", "CollapsibleBottomDrawer"]
