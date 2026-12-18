"""Reusable B+C viewer chrome widgets: workflow header, ribbon bar, activity rail, and bottom drawer."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QAction, QFontMetrics, QIcon, QResizeEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.svg_icons import (
    ICON_PATHS,
    brand_logo_icon,
    stateful_svg_icon,
    svg_icon,
)
from structai.viewer.themes import get_theme_tokens


class WorkflowHeaderBar(QFrame):
    """40px compact header bar with brand menu, project breadcrumb, QAT, and viewport controls."""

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
        self.setFixedHeight(40)

        self._light: bool = False
        self._updating: bool = False
        self.workflow_buttons: dict[str, QPushButton] = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(5)

        # Hidden compatibility menu button retained for legacy wiring & tests.
        self.menu_btn = QToolButton(self)
        self.menu_btn.setObjectName("headerMenuBtn")
        self.menu_btn.setText("≡")
        self.menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_btn.setToolTip("主菜单")
        self.menu_btn.setAutoRaise(True)
        self.menu_btn.hide()

        # Unified clickable brand + application menu button.
        self.app_menu_btn = QToolButton(self)
        self.app_menu_btn.setObjectName("headerAppMenuBtn")
        self.app_menu_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.app_menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.app_menu_btn.setIcon(brand_logo_icon(22))
        self.app_menu_btn.setIconSize(QSize(22, 22))
        self.app_menu_btn.setText("StructAI-Hub")
        self.app_menu_btn.setToolTip("主菜单 (文件 / 编辑 / 视图 / 选项 / 导出)")
        self.app_menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.app_menu_btn.setAutoRaise(True)
        self.app_menu_btn.pressed.connect(self._sync_app_menu_from_legacy)
        self.app_menu_btn.clicked.connect(self._open_app_menu_if_needed)
        layout.addWidget(self.app_menu_btn)

        # Project breadcrumb + unsaved dirty dot.
        self._crumb_divider = QLabel("/", self)
        self._crumb_divider.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._crumb_divider)

        self.project_label = QLabel("未命名工程", self)
        self.project_label.setObjectName("headerProjectLabel")
        self.project_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.project_label)

        self.dirty_dot = QLabel("●", self)
        self.dirty_dot.setObjectName("headerDirtyDot")
        self.dirty_dot.setToolTip("未保存的修改")
        self.dirty_dot.hide()
        layout.addWidget(self.dirty_dot)

        # Subtle 1px vertical separator before quick access toolbar.
        self._qat_sep = QFrame(self)
        self._qat_sep.setFixedSize(1, 16)
        layout.addSpacing(3)
        layout.addWidget(self._qat_sep)
        layout.addSpacing(3)

        # Visible QAT icon-only buttons (28x28, 16x16 icons).
        self.save_btn = self._make_qat_btn("headerSaveBtn", "保存", "保存 (Ctrl+S)", layout)
        self.undo_btn = self._make_qat_btn("headerUndoBtn", "撤销", "撤销 (Ctrl+Z)", layout)
        self.redo_btn = self._make_qat_btn("headerRedoBtn", "重做", "重做 (Ctrl+Y)", layout)

        # Legacy quick actions retained as hidden compatibility attributes.
        self.new_btn = self._make_compat_btn("headerNewBtn", "新建", "新建空白结构模型 (Ctrl+N)")
        self.open_btn = self._make_compat_btn("headerOpenBtn", "打开", "打开模型 / 结果")
        self.close_btn = self._make_compat_btn("headerCloseBtn", "关闭", "关闭当前工程 (Ctrl+W)")

        # Hidden compatibility segmented workflow pills.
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
        self.workflow_group.hide()

        # Center stretch.
        layout.addStretch(1)

        # Hidden compatibility split combo synced with visible vp_layout_btn.
        self.split_combo = QComboBox(self)
        self.split_combo.setObjectName("headerSplitCombo")
        self.split_combo.addItem("单视口 1×1", "1x1")
        self.split_combo.addItem("左右分屏 1×2", "1x2")
        self.split_combo.addItem("四分屏 2×2", "2x2")
        self.split_combo.setToolTip("视口分屏布局")
        self.split_combo.currentIndexChanged.connect(self._sync_vp_layout_btn)
        self.split_combo.hide()

        # Right cluster: viewport layout cycle pill, panel toggles, theme toggle, export CTA.
        self.vp_layout_btn = QPushButton("1×1", self)
        self.vp_layout_btn.setObjectName("headerVpLayoutBtn")
        self.vp_layout_btn.setFixedHeight(24)
        self.vp_layout_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.vp_layout_btn.setToolTip("切换视口分屏 (1×1 / 1×2 / 2×2)")
        self.vp_layout_btn.clicked.connect(self._cycle_vp_layout)
        layout.addWidget(self.vp_layout_btn)

        self.tree_toggle_btn = self._make_qat_btn(
            "headerTreeToggleBtn",
            "模型树",
            "模型树与分析状态 (Alt+1)",
            layout,
            checkable=True,
            checked=True,
        )
        self.inspector_toggle_btn = self._make_qat_btn(
            "headerInspToggleBtn",
            "检查器",
            "属性检查器 (Alt+3)",
            layout,
            checkable=True,
            checked=True,
        )
        self.theme_toggle_btn = self._make_qat_btn(
            "headerThemeBtn",
            "主题",
            "切换浅色/深色主题",
            layout,
        )

        self.export_menu_btn = QToolButton(self)
        self.export_menu_btn.setObjectName("headerExportBtn")
        self.export_menu_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.export_menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.export_menu_btn.setFixedHeight(26)
        self.export_menu_btn.setIconSize(QSize(14, 14))
        self.export_menu_btn.setText("导出")
        self.export_menu_btn.setToolTip("导出截图 / 四视图 / 动画 / YJK / ETABS")
        self.export_menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_menu_btn.setAutoRaise(True)
        layout.addWidget(self.export_menu_btn)

        self.set_active_workflow("modeling")
        self.apply_icon_theme(False)

    def _make_qat_btn(
        self,
        object_name: str,
        text: str,
        tooltip: str,
        parent_layout: QHBoxLayout,
        *,
        checkable: bool = False,
        checked: bool = False,
    ) -> QToolButton:
        btn = QToolButton(self)
        btn.setObjectName(object_name)
        btn.setText(text)
        btn.setToolTip(tooltip)
        btn.setAutoRaise(True)
        btn.setFixedSize(28, 28)
        btn.setIconSize(QSize(16, 16))
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if checkable:
            btn.setCheckable(True)
            btn.setChecked(checked)
        parent_layout.addWidget(btn)
        return btn

    def _make_compat_btn(self, object_name: str, text: str, tooltip: str) -> QToolButton:
        btn = QToolButton(self)
        btn.setObjectName(object_name)
        btn.setText(text)
        btn.setToolTip(tooltip)
        btn.setAutoRaise(True)
        btn.hide()
        return btn

    def _sync_app_menu_from_legacy(self) -> None:
        if self.app_menu_btn.menu() is None and self.menu_btn.menu() is not None:
            self.app_menu_btn.setMenu(self.menu_btn.menu())

    def _open_app_menu_if_needed(self) -> None:
        self._sync_app_menu_from_legacy()
        if self.app_menu_btn.menu() is not None:
            self.app_menu_btn.showMenu()

    def _cycle_vp_layout(self) -> None:
        count = self.split_combo.count()
        if count <= 0:
            return
        self.split_combo.setCurrentIndex((self.split_combo.currentIndex() + 1) % count)

    def _sync_vp_layout_btn(self) -> None:
        data = str(self.split_combo.currentData() or "1x1")
        label_map = {"1x1": "1×1", "1x2": "1×2", "2x2": "2×2"}
        self.vp_layout_btn.setText(label_map.get(data, "1×1"))

    def bind_main_menu(self, menu: QMenu) -> None:
        """Attach the main application menu to both ``app_menu_btn`` and legacy ``menu_btn``."""
        self.menu_btn.setMenu(menu)
        self.app_menu_btn.setMenu(menu)

    def bind_export_menu(self, menu: QMenu) -> None:
        """Attach the export popup menu to ``export_menu_btn``."""
        self.export_menu_btn.setMenu(menu)

    def set_project_state(self, name: str, dirty: bool = False) -> None:
        """Update the displayed project name and unsaved indicator dot."""
        clean_name = (name or "").strip() or "未命名工程"
        self.project_label.setText(clean_name)
        self.dirty_dot.setVisible(bool(dirty))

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
        """Refresh header SVG icons and subtle divider colors for light/dark themes."""
        self._light = bool(light)
        tokens = get_theme_tokens(self._light)
        icon_color = tokens["text2"]

        self.app_menu_btn.setIcon(brand_logo_icon(22))
        self.app_menu_btn.setIconSize(QSize(22, 22))

        self._crumb_divider.setStyleSheet(
            f"color: {tokens['text3']}; background: transparent; padding: 0 2px;"
        )
        self._qat_sep.setStyleSheet(f"background-color: {tokens['border']}; border: none;")

        for btn, icon_name in (
            (self.save_btn, "save"),
            (self.undo_btn, "undo"),
            (self.redo_btn, "redo"),
            (self.theme_toggle_btn, "theme_dark" if self._light else "theme_light"),
        ):
            btn.setIcon(svg_icon(icon_name, color=icon_color, size=16))
            btn.setIconSize(QSize(16, 16))

        self.tree_toggle_btn.setIcon(
            stateful_svg_icon("panel_left", light=self._light, size=16)
        )
        self.tree_toggle_btn.setIconSize(QSize(16, 16))
        self.inspector_toggle_btn.setIcon(
            stateful_svg_icon("panel_right", light=self._light, size=16)
        )
        self.inspector_toggle_btn.setIconSize(QSize(16, 16))

        export_fg = "#ffffff" if self._light else "#0e131b"
        self.export_menu_btn.setIcon(svg_icon("export", color=export_fg, size=14))
        self.export_menu_btn.setIconSize(QSize(14, 14))
        self.export_menu_btn.setText("导出")

        for btn, icon_name in (
            (self.menu_btn, "menu"),
            (self.new_btn, "new_file"),
            (self.open_btn, "open"),
            (self.close_btn, "close"),
        ):
            btn.setIcon(svg_icon(icon_name, color=icon_color, size=16))


class ActivityRail(QFrame):
    """52px vertical activity rail that controls the left drawer page and collapse state."""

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
    ITEMS = RAIL_ITEMS

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("activityRail")
        self.setFixedWidth(52)

        self._light: bool = False
        self._active_key: str = "pipeline"
        self._drawer_open: bool = True
        self.buttons: dict[str, QToolButton] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 8, 5, 8)
        layout.setSpacing(4)

        for key, fallback_text, tooltip in self.RAIL_ITEMS:
            btn = QToolButton(self)
            btn.setObjectName("railBtn")
            btn.setFixedSize(42, 42)
            btn.setCheckable(True)
            btn.setText(fallback_text)
            btn.setToolTip(tooltip)
            btn.setIconSize(QSize(19, 19))
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=key: self._on_rail_clicked(k))
            btn.toggled.connect(lambda _checked=False: self._refresh_icons())
            layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
            self.buttons[key] = btn

        layout.addStretch(1)

        self.copilot_btn = QToolButton(self)
        self.copilot_btn.setObjectName("railBtn")
        self.copilot_btn.setFixedSize(42, 42)
        self.copilot_btn.setCheckable(True)
        self.copilot_btn.setText("AI")
        self.copilot_btn.setToolTip("AI Copilot (Ctrl+L)")
        self.copilot_btn.setIconSize(QSize(19, 19))
        self.copilot_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.copilot_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copilot_btn.toggled.connect(self._on_copilot_toggled)
        layout.addWidget(self.copilot_btn, 0, Qt.AlignmentFlag.AlignHCenter)

        self._bottom_divider = QFrame(self)
        self._bottom_divider.setFixedSize(26, 1)
        layout.addWidget(self._bottom_divider, 0, Qt.AlignmentFlag.AlignHCenter)

        self.prefs_btn = QToolButton(self)
        self.prefs_btn.setObjectName("railBtn")
        self.prefs_btn.setFixedSize(42, 42)
        self.prefs_btn.setText("设置")
        self.prefs_btn.setToolTip("图形首选项 (Ctrl+,)")
        self.prefs_btn.setIconSize(QSize(19, 19))
        self.prefs_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.prefs_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prefs_btn.clicked.connect(self.preferencesRequested.emit)
        layout.addWidget(self.prefs_btn, 0, Qt.AlignmentFlag.AlignHCenter)

        self.set_active_page("pipeline", True)
        self.apply_icon_theme(False)

    def _on_copilot_toggled(self, checked: bool) -> None:
        self._refresh_icons()
        self.copilotToggled.emit(checked)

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
        self._refresh_icons()

    def active_page(self) -> str:
        """Return the active rail page key."""
        return self._active_key

    def is_drawer_open(self) -> bool:
        """Return whether the associated side drawer is currently open."""
        return self._drawer_open

    def _refresh_icons(self) -> None:
        tokens = get_theme_tokens(self._light)
        ai_color = tokens["ai"]

        for key, fallback_text, _tooltip in self.RAIL_ITEMS:
            btn = self.buttons[key]
            icon_key = f"rail_{key}" if f"rail_{key}" in ICON_PATHS else key
            icon = stateful_svg_icon(icon_key, light=self._light, size=19)
            if not icon.isNull():
                btn.setIcon(icon)
                btn.setIconSize(QSize(19, 19))
                btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            else:
                btn.setIcon(QIcon())
                btn.setText(fallback_text)
                btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

        copilot_icon = stateful_svg_icon(
            "copilot",
            light=self._light,
            accent_override=ai_color,
            size=19,
        )
        if not copilot_icon.isNull():
            self.copilot_btn.setIcon(copilot_icon)
            self.copilot_btn.setIconSize(QSize(19, 19))
            self.copilot_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        else:
            self.copilot_btn.setIcon(QIcon())
            self.copilot_btn.setText("AI")
            self.copilot_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

        prefs_icon = stateful_svg_icon("preferences", light=self._light, size=19)
        if not prefs_icon.isNull():
            self.prefs_btn.setIcon(prefs_icon)
            self.prefs_btn.setIconSize(QSize(19, 19))
            self.prefs_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        else:
            self.prefs_btn.setIcon(QIcon())
            self.prefs_btn.setText("设置")
            self.prefs_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

    def apply_icon_theme(self, light: bool) -> None:
        """Refresh 1.5px stateful SVG icons and bottom divider for light/dark themes."""
        self._light = bool(light)
        tokens = get_theme_tokens(self._light)
        self._bottom_divider.setStyleSheet(
            f"background-color: {tokens['border']}; border: none; margin: 2px 0;"
        )
        self._refresh_icons()


class RibbonBar(QFrame):
    """Contextual Ribbon strip: a 32px tab row over a 72px action body.

    The body can be minimized so only the tab row remains. Every action button
    emits :attr:`actionRequested` with a stable token; the owning window maps the
    token onto existing business methods via ``MenusToolbarMixin``.
    """

    actionRequested = Signal(str)
    workflowSelected = Signal(str)
    collapsedChanged = Signal(bool)

    TAB_ROW_HEIGHT = 32
    BODY_HEIGHT = 72

    TABS: tuple[tuple[str, str], ...] = (
        ("modeling", "建模"),
        ("loads", "荷载"),
        ("analysis", "分析"),
        ("results", "结果"),
        ("detail", "详图/FEA"),
        ("code", "规范校核"),
    )

    DEFAULT_FIRST_ACTIONS: dict[str, str] = {
        "modeling": "modeling.new",
        "loads": "loads.pattern",
        "analysis": "analysis.run_etabs",
        "results": "results.model",
        "detail": "detail.handoff",
        "code": "code.run",
    }

    RIBBON_ICON_MAP: dict[str, str] = {
        "modeling.new": "new",
        "modeling.open": "open",
        "modeling.import": "import_model",
        "modeling.layout2d": "layout2d",
        "modeling.edit": "edit",
        "modeling.scene": "scene",
        "modeling.filter": "filter",
        "loads.pattern": "load_pattern",
        "loads.apply": "load_apply",
        "loads.clear": "load_clear",
        "loads.toggle_markers": "eye",
        "analysis.run_etabs": "run_etabs",
        "analysis.run_yjk": "run_yjk",
        "analysis.yjk_params": "yjk_params",
        "analysis.settings": "page",
        "results.model": "model_mode",
        "results.deformed": "deformed",
        "results.force_diagram": "force_diagram",
        "results.contour": "contour",
        "results.modal": "modal",
        "results.style": "style_page",
        "results.screenshot": "screenshot",
        "detail.handoff": "handoff",
        "detail.run_abaqus": "run_abaqus",
        "detail.open_vtu": "open_vtu",
        "detail.contour": "vtu",
        "code.run": "run_check",
        "code.report": "report",
        "code.table": "table",
    }

    # tab -> tuple[group caption, tuple[(action token, label, tooltip), ...]]
    GROUPS: dict[str, tuple[tuple[str, tuple[tuple[str, str, str], ...]], ...]] = {
        "modeling": (
            ("工程与输入", (
                ("modeling.new", "新建", "新建空白结构模型 (Ctrl+N)"),
                ("modeling.open", "打开", "打开模型 / 结果 (Ctrl+O)"),
                ("modeling.import", "导入", "导入 YJK / Rhino 模型"),
            )),
            ("建模与布置", (
                ("modeling.layout2d", "2D布置", "切换到 2D 语义布置页"),
                ("modeling.edit", "建模编辑", "打开手工建模 / 编辑面板"),
            )),
            ("场景与显示", (
                ("modeling.scene", "场景配景", "打开游戏场景与建筑配景面板"),
                ("modeling.filter", "切面过滤", "打开楼层切面与构件过滤面板"),
            )),
        ),
        "loads": (
            ("荷载工况", (
                ("loads.pattern", "荷载工况", "打开荷载模式 / 工况配置"),
            )),
            ("荷载施加", (
                ("loads.apply", "施加荷载", "对选中对象施加当前荷载"),
                ("loads.clear", "清空荷载", "清除选中对象上的荷载"),
            )),
            ("显示", (
                ("loads.toggle_markers", "荷载显示", "切换三维视口中的荷载箭头显示"),
            )),
        ),
        "analysis": (
            ("全球求解器", (
                ("analysis.run_etabs", "ETABS", "调用 ETABS 22 求解"),
                ("analysis.run_yjk", "YJK求解", "调用 YJK 8.1 求解"),
                ("analysis.yjk_params", "YJK参数", "配置 YJK 前处理参数"),
            )),
            ("参数与运行", (
                ("analysis.settings", "分析设置", "打开流程 / 分析求解面板"),
            )),
        ),
        "results": (
            ("结果模式", (
                ("results.model", "模型", "切换到模型几何模式"),
                ("results.deformed", "变形", "切换到变形云图模式"),
                ("results.force_diagram", "内力图", "切换到杆件内力图模式"),
                ("results.contour", "应力比", "切换到应力比云图模式"),
                ("results.modal", "振型", "切换到模态振型模式"),
            )),
            ("展示与输出", (
                ("results.style", "显示样式", "打开色阶 / 显示样式面板"),
                ("results.screenshot", "截图", "导出当前视口截图 (Ctrl+Shift+P)"),
            )),
        ),
        "detail": (
            ("子模型传递", (
                ("detail.handoff", "节点传递", "导出节点子模型与边界力 (Handoff)"),
                ("detail.run_abaqus", "Abaqus", "提交 Abaqus 2025 节点有限元求解"),
            )),
            ("节点可视化", (
                ("detail.open_vtu", "打开VTU", "打开 Abaqus VTU 结果文件"),
                ("detail.contour", "节点云图", "打开节点 FEA 云图与剖切面板"),
            )),
        ),
        "code": (
            ("规范验算", (
                ("code.run", "运行校核", "运行 GB 规范校核"),
            )),
            ("输出成果", (
                ("code.report", "计算书", "生成计算书 / 校核报告"),
                ("code.table", "结果表", "打开结果数据表"),
            )),
        ),
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ribbonBar")

        self._light: bool = False
        self._updating: bool = False
        self._collapsed: bool = False
        self.tab_buttons: dict[str, QPushButton] = {}
        self.pages: dict[str, QWidget] = {}
        self.action_buttons: dict[str, QToolButton] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # --- Tab row (32px) ---
        self.tab_row = QFrame(self)
        self.tab_row.setObjectName("ribbonTabRow")
        self.tab_row.setFixedHeight(self.TAB_ROW_HEIGHT)
        row_layout = QHBoxLayout(self.tab_row)
        row_layout.setContentsMargins(8, 0, 8, 0)
        row_layout.setSpacing(2)

        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        for key, label in self.TABS:
            tab_btn = QPushButton(label, self.tab_row)
            tab_btn.setObjectName("ribbonTabBtn")
            tab_btn.setCheckable(True)
            tab_btn.setFlat(True)
            tab_btn.setMinimumHeight(self.TAB_ROW_HEIGHT)
            tab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            tab_btn.clicked.connect(lambda _checked=False, k=key: self._on_tab_clicked(k))
            self._tab_group.addButton(tab_btn)
            row_layout.addWidget(tab_btn)
            self.tab_buttons[key] = tab_btn

        row_layout.addStretch(1)

        self.collapse_btn = QToolButton(self.tab_row)
        self.collapse_btn.setObjectName("ribbonCollapseBtn")
        self.collapse_btn.setFixedSize(24, 24)
        self.collapse_btn.setIconSize(QSize(14, 14))
        self.collapse_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.collapse_btn.setText("▴")
        self.collapse_btn.setToolTip("最小化 / 展开 Ribbon")
        self.collapse_btn.setAutoRaise(True)
        self.collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.collapse_btn.clicked.connect(self.toggle_collapsed)
        row_layout.addWidget(self.collapse_btn)

        outer.addWidget(self.tab_row)

        # --- Action body (72px) ---
        self.body = QStackedWidget(self)
        self.body.setObjectName("ribbonBody")
        self.body.setFixedHeight(self.BODY_HEIGHT)
        for key, _label in self.TABS:
            page = self._build_page(key)
            self.pages[key] = page
            self.body.addWidget(page)
        outer.addWidget(self.body)

        self.set_active_workflow("modeling")
        self.apply_icon_theme(False)

    # ------------------------------------------------------------------
    # Construction helpers
    # ------------------------------------------------------------------
    def _build_page(self, tab_key: str) -> QWidget:
        page = QFrame(self.body)
        page.setObjectName("ribbonPage")
        page_layout = QHBoxLayout(page)
        page_layout.setContentsMargins(10, 4, 10, 4)
        page_layout.setSpacing(8)

        groups = self.GROUPS.get(tab_key, ())
        last_idx = len(groups) - 1
        for idx, (caption, actions) in enumerate(groups):
            is_last = idx == last_idx
            group = QFrame(page)
            group.setObjectName("ribbonGroup")
            group.setProperty("last", "true" if is_last else "false")
            group_layout = QVBoxLayout(group)
            group_layout.setContentsMargins(2, 0, 4 if is_last else 10, 0)
            group_layout.setSpacing(1)

            button_row = QHBoxLayout()
            button_row.setContentsMargins(0, 0, 0, 0)
            button_row.setSpacing(4)
            for token, label, tooltip in actions:
                btn = QToolButton(group)
                btn.setObjectName("ribbonBtn")
                btn.setText(label)
                btn.setToolTip(tooltip)
                btn.setAutoRaise(True)
                btn.setFixedSize(56, 48)
                btn.setIconSize(QSize(18, 18))
                btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _checked=False, t=token: self.actionRequested.emit(t))
                btn.toggled.connect(lambda _checked=False: self._refresh_action_icons())
                button_row.addWidget(btn)
                self.action_buttons[token] = btn

            group_layout.addLayout(button_row)
            cap_label = QLabel(caption, group)
            cap_label.setObjectName("ribbonGroupCaption")
            cap_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            group_layout.addWidget(cap_label)

            page_layout.addWidget(group)

        page_layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Workflow API (mirrors :class:`WorkflowHeaderBar`)
    # ------------------------------------------------------------------
    def _on_tab_clicked(self, key: str) -> None:
        if self._updating:
            return
        self.set_active_workflow(key)
        self.workflowSelected.emit(key)

    def set_active_workflow(self, key: str) -> None:
        """Select a Ribbon tab programmatically without emitting ``workflowSelected``."""
        if key not in self.tab_buttons:
            return
        self._updating = True
        try:
            with QSignalBlocker(self._tab_group):
                for btn_key, btn in self.tab_buttons.items():
                    with QSignalBlocker(btn):
                        btn.setChecked(btn_key == key)
            page = self.pages.get(key)
            if page is not None:
                self.body.setCurrentWidget(page)
        finally:
            self._updating = False

    def active_workflow(self) -> str:
        """Return the currently checked Ribbon tab key."""
        for key, btn in self.tab_buttons.items():
            if btn.isChecked():
                return key
        return "modeling"

    # ------------------------------------------------------------------
    # Collapse API
    # ------------------------------------------------------------------
    def _refresh_collapse_icon(self) -> None:
        tokens = get_theme_tokens(self._light)
        icon_name = "chevron_down" if self._collapsed else "chevron_up"
        self.collapse_btn.setIcon(svg_icon(icon_name, color=tokens["text3"], size=14))
        self.collapse_btn.setIconSize(QSize(14, 14))
        self.collapse_btn.setText("▾" if self._collapsed else "▴")

    def set_collapsed(self, collapsed: bool) -> None:
        """Collapse the action body so only the 32px tab row remains."""
        target = bool(collapsed)
        changed = target != self._collapsed
        self._collapsed = target
        self.body.setVisible(not target)
        self._refresh_collapse_icon()
        if changed:
            self.collapsedChanged.emit(target)

    def is_collapsed(self) -> bool:
        """Return whether the action body is currently minimized."""
        return self._collapsed

    def toggle_collapsed(self) -> None:
        """Toggle between expanded and collapsed states."""
        self.set_collapsed(not self._collapsed)

    def trigger_action(self, token: str) -> None:
        """Emit :attr:`actionRequested` for *token* (used by tests / external wiring)."""
        self.actionRequested.emit(token)

    def _refresh_action_icons(self) -> None:
        tokens = get_theme_tokens(self._light)
        brand_color = tokens["brand"]
        for token, btn in self.action_buttons.items():
            icon_key = self.RIBBON_ICON_MAP.get(token, "")
            if icon_key not in ICON_PATHS:
                btn.setIcon(QIcon())
                continue
            accent_override = brand_color if (btn.isCheckable() and btn.isChecked()) else None
            icon = stateful_svg_icon(
                icon_key,
                light=self._light,
                accent_override=accent_override,
                size=18,
            )
            btn.setIcon(icon)
            btn.setIconSize(QSize(18, 18))

    def apply_icon_theme(self, light: bool) -> None:
        """Refresh 1.5px SVG icons on Ribbon buttons and the collapse chevron."""
        self._light = bool(light)
        self._refresh_action_icons()
        self._refresh_collapse_icon()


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


__all__ = ["WorkflowHeaderBar", "RibbonBar", "ActivityRail", "CollapsibleBottomDrawer"]
