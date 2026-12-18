"""Floating viewport HUD overlays for the 3D structural viewer."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from structai.viewer.state import ColorBy, ForceComponent
from structai.viewer.themes import _BG_PRESET_ITEMS, _MODE_LABELS, _VISUAL_STYLE_LABELS


def _make_role_dot_icon(color_hex: str, size: int = 10) -> QIcon:
    """Create a subtle circular colored dot icon for role filter chips."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color_hex))
        margin = 1
        painter.drawEllipse(margin, margin, size - 2 * margin, size - 2 * margin)
    finally:
        painter.end()
    return QIcon(pixmap)


class _FlowLayout(QLayout):
    """Compact wrapping flow layout that skips explicitly hidden child widgets."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        margins: tuple[int, int, int, int] = (8, 5, 8, 5),
        h_spacing: int = 6,
        v_spacing: int = 4,
    ) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
        self.setContentsMargins(*margins)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def _visible_items(self) -> list[QLayoutItem]:
        visible: list[QLayoutItem] = []
        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            visible.append(item)
        return visible

    def sizeHint(self) -> QSize:
        margins = self.contentsMargins()
        items = self._visible_items()
        if not items:
            return QSize(
                margins.left() + margins.right(),
                margins.top() + margins.bottom(),
            )
        total_w = margins.left() + margins.right()
        max_h = 0
        for idx, item in enumerate(items):
            sz = item.sizeHint()
            if idx > 0:
                total_w += self._h_spacing
            total_w += sz.width()
            max_h = max(max_h, sz.height())
        return QSize(total_w, max_h + margins.top() + margins.bottom())

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._visible_items():
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x = effective.x()
        y = effective.y()
        line_height = 0

        for item in self._visible_items():
            sz = item.sizeHint()
            next_x = x + sz.width() + self._h_spacing
            if next_x - self._h_spacing > effective.right() + 1 and line_height > 0:
                x = effective.x()
                y += line_height + self._v_spacing
                next_x = x + sz.width() + self._h_spacing
                line_height = 0

            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), sz))

            x = next_x
            line_height = max(line_height, sz.height())

        return y + line_height - rect.y() + margins.bottom()


class ViewportHudBar(QFrame):
    """Translucent top floating control pill parented to the 3D viewport container."""

    storyQuickSelected = Signal(object)
    elevationQuickSelected = Signal(str, float)
    pickMaskChanged = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("viewportHudPill")
        sp = QSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)

        layout = _FlowLayout(self, margins=(10, 5, 10, 5), h_spacing=6, v_spacing=4)

        self.mode_combo = QComboBox(self)
        for mode_enum, label in _MODE_LABELS:
            self.mode_combo.addItem(label, mode_enum.value)
        self.mode_combo.setToolTip("显示模式")
        layout.addWidget(self.mode_combo)

        self.color_by_combo = QComboBox(self)
        for cb_enum, cb_label in (
            (ColorBy.ROLE, "角色"),
            (ColorBy.SECTION, "截面"),
            (ColorBy.MATERIAL, "材料"),
            (ColorBy.STORY, "楼层"),
            (ColorBy.DC_BAND, "应力比"),
        ):
            self.color_by_combo.addItem(cb_label, cb_enum.value)
        self.color_by_combo.setToolTip("着色方式")
        layout.addWidget(self.color_by_combo)

        self.visual_style_combo = QComboBox(self)
        for style_enum, style_label in _VISUAL_STYLE_LABELS:
            self.visual_style_combo.addItem(style_label, style_enum.value)
        self.visual_style_combo.setToolTip("视觉样式 (Revit 风格：线框 / 白模 / 着色 / 真实 PBR)")
        layout.addWidget(self.visual_style_combo)

        self.case_combo = QComboBox(self)
        self.case_combo.setMinimumWidth(85)
        self.case_combo.setMaximumWidth(165)
        self.case_combo.setToolTip("荷载工况 / 组合")
        layout.addWidget(self.case_combo)

        self.component_label = QLabel("分量:", self)
        layout.addWidget(self.component_label)

        self.component_combo = QComboBox(self)
        for comp in ForceComponent:
            self.component_combo.addItem(comp.value.upper(), comp.value)
        self.component_combo.setToolTip("内力分量")
        layout.addWidget(self.component_combo)

        self.scale_label = QLabel("缩放:", self)
        layout.addWidget(self.scale_label)

        self.auto_scale_check = QCheckBox("自动", self)
        self.auto_scale_check.setChecked(True)
        layout.addWidget(self.auto_scale_check)

        self.scale_spin = QDoubleSpinBox(self)
        self.scale_spin.setRange(0.0, 100000.0)
        self.scale_spin.setDecimals(2)
        self.scale_spin.setSingleStep(5.0)
        self.scale_spin.setSpecialValueText("Auto")
        self.scale_spin.setValue(0.0)
        layout.addWidget(self.scale_spin)

        self.modal_label = QLabel("振型:", self)
        layout.addWidget(self.modal_label)

        self.mode_spin = QSpinBox(self)
        self.mode_spin.setRange(1, 99)
        self.mode_spin.setValue(1)
        layout.addWidget(self.mode_spin)

        self.modal_info_label = QLabel("", self)
        self.modal_info_label.hide()
        layout.addWidget(self.modal_info_label)

        cam_cluster = QWidget(self)
        cam_layout = QHBoxLayout(cam_cluster)
        cam_layout.setContentsMargins(0, 0, 0, 0)
        cam_layout.setSpacing(2)
        self.camera_buttons: dict[str, QToolButton] = {}
        for cam_key, cam_text, cam_tip in (
            ("iso", "ISO", "等轴测视图"),
            ("top", "TOP", "顶视图"),
            ("front", "前", "前视图"),
            ("right", "右", "右视图"),
        ):
            btn = QToolButton(cam_cluster)
            btn.setText(cam_text)
            btn.setToolTip(cam_tip)
            cam_layout.addWidget(btn)
            self.camera_buttons[cam_key] = btn
        layout.addWidget(cam_cluster)

        self.display_menu_btn = QToolButton(self)
        self.display_menu_btn.setText("显示 ▾")
        self.display_menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.display_menu = QMenu(self.display_menu_btn)
        self.display_menu_btn.setMenu(self.display_menu)

        bg_row = QWidget(self.display_menu)
        bg_row.setStyleSheet("background: transparent;")
        bg_layout = QHBoxLayout(bg_row)
        bg_layout.setContentsMargins(8, 4, 8, 4)
        bg_layout.setSpacing(6)

        bg_label = QLabel("背景:", bg_row)
        bg_label.setStyleSheet("background: transparent;")
        bg_layout.addWidget(bg_label)

        self.bg_combo = QComboBox(bg_row)
        for label, hex_val in _BG_PRESET_ITEMS:
            self.bg_combo.addItem(label, hex_val)
        self.bg_combo.addItem("自定义...", "__custom__")
        self.bg_combo.setToolTip("背景预设")
        bg_layout.addWidget(self.bg_combo)

        self.bg_color_btn = QPushButton("选色", bg_row)
        self.bg_color_btn.setToolTip("选择自定义背景颜色")
        bg_layout.addWidget(self.bg_color_btn)

        self.bg_menu_action = QWidgetAction(self.display_menu)
        self.bg_menu_action.setDefaultWidget(bg_row)
        self.display_menu.addAction(self.bg_menu_action)
        self.display_menu.addSeparator()

        layout.addWidget(self.display_menu_btn)

        story_cluster = QWidget(self)
        story_layout = QHBoxLayout(story_cluster)
        story_layout.setContentsMargins(0, 0, 0, 0)
        story_layout.setSpacing(2)

        self.story_prev_btn = QToolButton(self)
        self.story_prev_btn.setText("◀")
        self.story_prev_btn.setToolTip("上一/下一楼层")
        story_layout.addWidget(self.story_prev_btn)

        self.story_quick_combo = QComboBox(self)
        self.story_quick_combo.addItem("3D 全楼", None)
        self.story_quick_combo.setMinimumWidth(96)
        self.story_quick_combo.setToolTip("快速切换楼层平面 / 3D 全楼")
        story_layout.addWidget(self.story_quick_combo)

        self.story_next_btn = QToolButton(self)
        self.story_next_btn.setText("▶")
        self.story_next_btn.setToolTip("切换楼层")
        story_layout.addWidget(self.story_next_btn)
        layout.addWidget(story_cluster)

        self.elev_quick_combo = QComboBox(self)
        self.elev_quick_combo.addItem("立面 ▾", None)
        self.elev_quick_combo.setToolTip("快速切换轴线立面")
        layout.addWidget(self.elev_quick_combo)

        self.pick_mask_combo = QComboBox(self)
        for mask_label, mask_val in (
            ("拾取: 全部", "all"),
            ("仅楼板", "slab"),
            ("仅梁", "beam"),
            ("仅柱", "column"),
            ("仅板/墙", "area"),
            ("仅节点", "node"),
            ("仅场景体块", "scene_asset"),
        ):
            self.pick_mask_combo.addItem(mask_label, mask_val)
        self.pick_mask_combo.setToolTip("拾取/框选过滤掩码")
        layout.addWidget(self.pick_mask_combo)

        self.story_prev_btn.clicked.connect(lambda: self._step_story(-1))
        self.story_next_btn.clicked.connect(lambda: self._step_story(1))
        # Use activated so clicking "3D 全楼" (index 0) works even when index 0 is already active
        self.story_quick_combo.activated.connect(self._on_story_combo_changed)
        self.elev_quick_combo.activated.connect(self._on_elev_combo_changed)
        self.pick_mask_combo.currentIndexChanged.connect(self._on_pick_mask_changed)

    def _step_story(self, delta: int) -> None:
        count = self.story_quick_combo.count()
        if count <= 0:
            return
        nxt = max(0, min(count - 1, self.story_quick_combo.currentIndex() + delta))
        if nxt != self.story_quick_combo.currentIndex():
            self.story_quick_combo.blockSignals(True)
            try:
                self.story_quick_combo.setCurrentIndex(nxt)
            finally:
                self.story_quick_combo.blockSignals(False)
            self._on_story_combo_changed(nxt)

    def _on_story_combo_changed(self, idx: int) -> None:
        self.storyQuickSelected.emit(self.story_quick_combo.itemData(idx))

    def _on_elev_combo_changed(self, idx: int) -> None:
        data = self.elev_quick_combo.itemData(idx)
        if isinstance(data, tuple) and len(data) == 2:
            self.elevationQuickSelected.emit(str(data[0]), float(data[1]))

    def _on_pick_mask_changed(self, idx: int) -> None:
        mask = self.pick_mask_combo.itemData(idx)
        self.pickMaskChanged.emit(str(mask or "all"))

    def sync_story_elevation_choices(
        self,
        stories: list[tuple[str, float]],
        xs: list[float],
        ys: list[float],
    ) -> None:
        """Populate story plan and grid elevation quick-switchers without firing signals."""
        self.story_quick_combo.blockSignals(True)
        self.elev_quick_combo.blockSignals(True)
        try:
            self.story_quick_combo.clear()
            self.story_quick_combo.addItem("3D 全楼", None)
            for name, elev_z in stories:
                self.story_quick_combo.addItem(
                    f"{name} ({float(elev_z):.2f}m)", (str(name), float(elev_z))
                )

            self.elev_quick_combo.clear()
            self.elev_quick_combo.addItem("立面 ▾", None)
            for xv in xs:
                self.elev_quick_combo.addItem(f"X={float(xv):.2f}m", ("X", float(xv)))
            for yv in ys:
                self.elev_quick_combo.addItem(f"Y={float(yv):.2f}m", ("Y", float(yv)))
        finally:
            self.story_quick_combo.blockSignals(False)
            self.elev_quick_combo.blockSignals(False)
        self.reposition_in_host()

    def set_active_story(self, name: str | None) -> None:
        """Sync active story selection in combo without emitting signals."""
        self.story_quick_combo.blockSignals(True)
        try:
            if name is None or not str(name).strip():
                self.story_quick_combo.setCurrentIndex(0)
                return
            target = str(name).strip()
            for idx in range(1, self.story_quick_combo.count()):
                data = self.story_quick_combo.itemData(idx)
                if isinstance(data, tuple) and len(data) >= 1 and str(data[0]) == target:
                    self.story_quick_combo.setCurrentIndex(idx)
                    return
        finally:
            self.story_quick_combo.blockSignals(False)

    def set_active_elevation(self, active: tuple[str, float] | None) -> None:
        """Sync active elevation selection in combo without emitting signals."""
        self.elev_quick_combo.blockSignals(True)
        try:
            if active is None:
                self.elev_quick_combo.setCurrentIndex(0)
                return
            axis, coord = str(active[0]).strip().upper(), float(active[1])
            for idx in range(1, self.elev_quick_combo.count()):
                data = self.elev_quick_combo.itemData(idx)
                if (
                    isinstance(data, tuple)
                    and len(data) == 2
                    and str(data[0]).strip().upper() == axis
                    and abs(float(data[1]) - coord) <= 1e-3
                ):
                    self.elev_quick_combo.setCurrentIndex(idx)
                    return
        finally:
            self.elev_quick_combo.blockSignals(False)

    def reposition_in_host(self) -> None:
        """Clamp width to the host viewport, adjust wrapping height, and center at top."""
        host = self.parentWidget()
        if host is None:
            return
        max_w = max(320, host.width() - 24)
        self.setMaximumWidth(max_w)
        self.adjustSize()
        target_w = min(max_w, self.width())
        wrapped_h = self.heightForWidth(target_w)
        if wrapped_h > 0:
            self.resize(target_w, wrapped_h)
        x = max(8, (host.width() - self.width()) // 2)
        y = 10
        self.move(x, y)
        self.raise_()


class SelectionFilterBar(QFrame):
    """Floating selection breakdown and role/section filter pill below the top HUD bar."""

    filterRoleRequested = Signal(str, bool)
    filterSectionRequested = Signal(str)
    clearSelectionRequested = Signal()

    _ROLE_ITEMS: tuple[tuple[str, str], ...] = (
        ("column", "柱"),
        ("beam", "梁"),
        ("brace", "撑"),
        ("slab", "板"),
        ("wall", "墙"),
        ("node", "节点"),
        ("other", "其他"),
    )
    _ROLE_LABELS: dict[str, str] = dict(_ROLE_ITEMS)
    _ROLE_COLORS: dict[str, str] = {
        "column": "#3b82f6",
        "beam": "#f59e0b",
        "brace": "#10b981",
        "slab": "#06b6d4",
        "wall": "#94a3b8",
        "node": "#a855f7",
        "other": "#64748b",
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("viewportHudPill")
        self._last_top_y: int = 56
        sp = QSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)

        layout = _FlowLayout(self, margins=(10, 4, 10, 4), h_spacing=5, v_spacing=4)

        self.summary_label = QLabel("已选: 0", self)
        layout.addWidget(self.summary_label)

        self.role_buttons: dict[str, QPushButton] = {}
        for role_key, role_label in self._ROLE_ITEMS:
            btn = QPushButton(role_label, self)
            btn.setProperty("chip", True)
            btn.setToolTip(f"仅保留{role_label} (按住 Ctrl 可叠加)")
            color_hex = self._ROLE_COLORS.get(role_key)
            if color_hex:
                btn.setIcon(_make_role_dot_icon(color_hex))
                btn.setIconSize(QSize(10, 10))
            btn.hide()
            btn.clicked.connect(lambda _chk=False, k=role_key: self._on_role_clicked(k))
            layout.addWidget(btn)
            self.role_buttons[role_key] = btn

        self.section_filter_combo = QComboBox(self)
        self.section_filter_combo.addItem("按截面筛选 ▾", "")
        self.section_filter_combo.setToolTip("按截面/板厚过滤当前选择")
        self.section_filter_combo.currentIndexChanged.connect(self._on_section_combo_changed)
        layout.addWidget(self.section_filter_combo)

        self.clear_btn = QToolButton(self)
        self.clear_btn.setText("清空")
        self.clear_btn.setToolTip("清空当前选择")
        self.clear_btn.clicked.connect(self.clearSelectionRequested)
        layout.addWidget(self.clear_btn)

        self.hide()

    def _on_role_clicked(self, role_key: str) -> None:
        ctrl = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
        self.filterRoleRequested.emit(role_key, ctrl)

    def _on_section_combo_changed(self, idx: int) -> None:
        sec = self.section_filter_combo.itemData(idx)
        if sec:
            self.filterSectionRequested.emit(str(sec))
            self.section_filter_combo.blockSignals(True)
            try:
                self.section_filter_combo.setCurrentIndex(0)
            finally:
                self.section_filter_combo.blockSignals(False)

    def update_breakdown(self, breakdown: dict[str, Any]) -> None:
        """Update role chips and section dropdown from selection breakdown; hide if empty."""
        total = int(breakdown.get("total", 0) or 0)
        if total <= 0:
            self.hide()
            return

        self.summary_label.setText(f"已选: {total}")
        counts = breakdown.get("counts", {}) or {}
        for key, btn in self.role_buttons.items():
            cnt = int(counts.get(key, 0) or 0)
            label = self._ROLE_LABELS.get(key, key)
            if cnt > 0:
                btn.setText(f"{label} {cnt}")
                btn.show()
            else:
                btn.hide()

        sections = breakdown.get("sections", {}) or {}
        self.section_filter_combo.blockSignals(True)
        try:
            self.section_filter_combo.clear()
            self.section_filter_combo.addItem("按截面筛选 ▾", "")
            for sec, cnt in sorted(
                sections.items(),
                key=lambda kv: (-int(kv[1]), str(kv[0])),
            ):
                self.section_filter_combo.addItem(f"{sec} ({int(cnt)})", str(sec))
            self.section_filter_combo.setVisible(bool(sections))
        finally:
            self.section_filter_combo.blockSignals(False)

        self.show()
        self.reposition_in_host()

    def reposition_in_host(self, top_y: int | None = None) -> None:
        """Clamp width to host, adjust wrapping height, and center at ``y = top_y``."""
        if top_y is not None:
            self._last_top_y = int(top_y)
        host = self.parentWidget()
        if host is None:
            return
        max_w = max(240, host.width() - 24)
        self.setMaximumWidth(max_w)
        self.adjustSize()
        target_w = min(max_w, self.width())
        wrapped_h = self.heightForWidth(target_w)
        if wrapped_h > 0:
            self.resize(target_w, wrapped_h)
        x = max(8, (host.width() - self.width()) // 2)
        self.move(x, self._last_top_y)
        self.raise_()


class FloatingInspectorCard(QFrame):
    """Floating top-right pick inspector card parented to the 3D viewport container."""

    closeRequested = Signal()
    visibilityChanged = Signal(bool)

    _PICK_FIELDS: tuple[tuple[str, str], ...] = (
        ("id", "ID:"),
        ("role", "角色:"),
        ("story", "楼层:"),
        ("section", "截面:"),
        ("material", "材料:"),
        ("coords", "坐标:"),
        ("metrics", "指标:"),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("floatingInspectorCard")
        self.setFixedWidth(256)

        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(10, 8, 10, 10)
        self._root_layout.setSpacing(6)

        self._header_widget = QWidget(self)
        header = QHBoxLayout(self._header_widget)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        self.title_label = QLabel("对象检视", self._header_widget)
        self.title_label.setStyleSheet("font-weight: 600;")
        header.addWidget(self.title_label, stretch=1)

        self.close_btn = QToolButton(self._header_widget)
        self.close_btn.setText("×")
        self.close_btn.setAutoRaise(True)
        self.close_btn.setToolTip("关闭检视卡片")
        self.close_btn.clicked.connect(self._on_close_clicked)
        header.addWidget(self.close_btn)
        self._root_layout.addWidget(self._header_widget)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(4)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)

        self.pick_labels: dict[str, QLabel] = {}
        self.pick_field_labels: dict[str, QLabel] = {}
        for key, title in self._PICK_FIELDS:
            title_lbl = QLabel(title, self)
            lbl = QLabel("-", self)
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.pick_field_labels[key] = title_lbl
            self.pick_labels[key] = lbl
            form.addRow(title_lbl, lbl)
        root_layout = self._root_layout
        root_layout.addLayout(form)

        self.member_actions_widget = QWidget(self)
        member_layout = QHBoxLayout(self.member_actions_widget)
        member_layout.setContentsMargins(0, 2, 0, 0)
        member_layout.setSpacing(6)
        self.inspect_force_btn = QPushButton("内力图", self.member_actions_widget)
        self.pmm_btn = QPushButton("PMM 曲线", self.member_actions_widget)
        member_layout.addWidget(self.inspect_force_btn)
        member_layout.addWidget(self.pmm_btn)
        root_layout.addWidget(self.member_actions_widget)

        self.node_actions_widget = QWidget(self)
        node_layout = QHBoxLayout(self.node_actions_widget)
        node_layout.setContentsMargins(0, 2, 0, 0)
        node_layout.setSpacing(6)
        self.handoff_quick_btn = QPushButton("节点下传", self.node_actions_widget)
        self.abaqus_quick_btn = QPushButton("Abaqus 求解", self.node_actions_widget)
        node_layout.addWidget(self.handoff_quick_btn)
        node_layout.addWidget(self.abaqus_quick_btn)
        root_layout.addWidget(self.node_actions_widget)

        self.set_context_kind("none")
        self.hide()

    def set_story_mode(self, has_stories: bool) -> None:
        """Update the story/group field label to match structural system semantics."""
        lbl = self.pick_field_labels.get("story")
        if lbl is not None:
            lbl.setText("楼层:" if has_stories else "分组:")

    def _on_close_clicked(self) -> None:
        self.hide()
        self.closeRequested.emit()
        self.visibilityChanged.emit(False)

    def _sync_embedded_mode(self) -> bool:
        embedded = bool(self.property("embedded"))
        self._header_widget.setVisible(not embedded)
        if embedded:
            self.setMinimumWidth(0)
            self.setMaximumWidth(320)
            self._root_layout.setContentsMargins(2, 2, 2, 2)
        else:
            self.setFixedWidth(256)
            self._root_layout.setContentsMargins(10, 8, 10, 10)
        return embedded

    def set_embedded(self, embedded: bool) -> None:
        """Toggle embedded InspectorPanel presentation vs standalone viewport overlay."""
        self.setProperty("embedded", bool(embedded))
        self.style().unpolish(self)
        self.style().polish(self)
        self._sync_embedded_mode()

    def set_context_kind(self, object_type: str) -> None:
        """Toggle contextual action buttons according to picked object type."""
        kind = (object_type or "").strip().lower()
        self.member_actions_widget.setVisible(kind == "member")
        self.node_actions_widget.setVisible(kind == "node")
        self.adjustSize()
        if self.isVisible() and not bool(self.property("embedded")):
            self.reposition_in_host()

    def show_card(self) -> None:
        """Show the card, fit contents, anchor top-right below HUD pill, and notify listeners."""
        embedded = self._sync_embedded_mode()
        self.show()
        self.adjustSize()
        if not embedded:
            self.reposition_in_host()
            self.raise_()
        self.visibilityChanged.emit(True)

    def hide_card(self) -> None:
        """Hide the card and notify listeners."""
        embedded = self._sync_embedded_mode()
        self.hide()
        self.adjustSize()
        if not embedded:
            self.reposition_in_host()
            self.raise_()
        self.visibilityChanged.emit(False)

    def reposition_in_host(self) -> None:
        """Position top-right below the floating HUD pill within the host viewport."""
        if bool(self.property("embedded")):
            return
        host = self.parentWidget()
        if host is None:
            return
        x = max(8, host.width() - self.width() - 12)
        y = 56
        self.move(x, y)
        self.raise_()


class FloatingAnimBar(QFrame):
    """Floating bottom-center animation pill shown in deformed/modal modes."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("floatingAnimPill")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 5, 10, 5)
        layout.setSpacing(8)

        self.anim_play_btn = QPushButton("播放", self)
        layout.addWidget(self.anim_play_btn)

        self.anim_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.anim_slider.setRange(0, 23)
        self.anim_slider.setMinimumWidth(140)
        layout.addWidget(self.anim_slider)

        self.anim_speed_combo = QComboBox(self)
        self.anim_speed_combo.addItem("0.5×", 0.5)
        self.anim_speed_combo.addItem("1×", 1.0)
        self.anim_speed_combo.addItem("2×", 2.0)
        self.anim_speed_combo.setCurrentIndex(1)
        layout.addWidget(self.anim_speed_combo)

        self.anim_frame_label = QLabel("帧 0/24", self)
        layout.addWidget(self.anim_frame_label)

        self.hide()

    def reposition_in_host(self) -> None:
        """Resize to fit contents and anchor centered near the bottom of the host."""
        host = self.parentWidget()
        if host is None:
            return
        self.adjustSize()
        x = max(8, (host.width() - self.width()) // 2)
        y = max(8, host.height() - self.height() - 12)
        self.move(x, y)
        self.raise_()


FlowLayout = _FlowLayout


__all__ = [
    "FlowLayout",
    "ViewportHudBar",
    "SelectionFilterBar",
    "FloatingInspectorCard",
    "FloatingAnimBar",
]
