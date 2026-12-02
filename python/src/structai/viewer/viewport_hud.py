"""Floating viewport HUD overlays for the 3D structural viewer."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import (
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
)

from structai.viewer.state import ColorBy, ForceComponent
from structai.viewer.themes import _BG_PRESET_ITEMS, _MODE_LABELS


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

        self.case_combo = QComboBox(self)
        self.case_combo.setMinimumWidth(110)
        self.case_combo.setMaximumWidth(220)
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

        self.bg_combo = QComboBox(self)
        for label, hex_val in _BG_PRESET_ITEMS:
            self.bg_combo.addItem(label, hex_val)
        self.bg_combo.addItem("自定义...", "__custom__")
        self.bg_combo.setToolTip("背景预设")
        layout.addWidget(self.bg_combo)

        self.bg_color_btn = QPushButton("选色", self)
        self.bg_color_btn.setToolTip("选择自定义背景颜色")
        layout.addWidget(self.bg_color_btn)

        self.display_menu_btn = QToolButton(self)
        self.display_menu_btn.setText("显示 ▾")
        self.display_menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.display_menu = QMenu(self.display_menu_btn)
        self.display_menu_btn.setMenu(self.display_menu)
        layout.addWidget(self.display_menu_btn)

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

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 8, 10, 10)
        root_layout.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        self.title_label = QLabel("对象检视", self)
        self.title_label.setStyleSheet("font-weight: 600;")
        header.addWidget(self.title_label, stretch=1)

        self.close_btn = QToolButton(self)
        self.close_btn.setText("×")
        self.close_btn.setAutoRaise(True)
        self.close_btn.setToolTip("关闭检视卡片")
        self.close_btn.clicked.connect(self._on_close_clicked)
        header.addWidget(self.close_btn)
        root_layout.addLayout(header)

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

    def set_context_kind(self, object_type: str) -> None:
        """Toggle contextual action buttons according to picked object type."""
        kind = (object_type or "").strip().lower()
        self.member_actions_widget.setVisible(kind == "member")
        self.node_actions_widget.setVisible(kind == "node")
        self.adjustSize()
        if self.isVisible():
            self.reposition_in_host()

    def show_card(self) -> None:
        """Show the card, fit contents, anchor top-right below HUD pill, and notify listeners."""
        self.show()
        self.adjustSize()
        self.reposition_in_host()
        self.raise_()
        self.visibilityChanged.emit(True)

    def hide_card(self) -> None:
        """Hide the card and notify listeners."""
        self.hide()
        self.adjustSize()
        self.reposition_in_host()
        self.raise_()
        self.visibilityChanged.emit(False)

    def reposition_in_host(self) -> None:
        """Position top-right below the floating HUD pill within the host viewport."""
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
    "FloatingInspectorCard",
    "FloatingAnimBar",
]
