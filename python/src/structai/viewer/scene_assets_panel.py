"""Left-drawer panel for managing imported 3D architectural scene assets (3DM/GLB/OBJ/STL)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from structai.usm.schema import SceneAsset, UsmModel

SCENE_CATEGORY_OPTIONS: tuple[tuple[str, str], ...] = (
    ("建筑表皮", "facade"),
    ("玻璃幕墙", "curtain_wall"),
    ("室内装饰", "interior"),
    ("室外地形", "terrain"),
    ("楼梯坡道", "stairs"),
    ("道具配景", "prop"),
    ("自定义", "custom"),
)

SCENE_COLLISION_OPTIONS: tuple[tuple[str, str], ...] = (
    ("可穿透", "none"),
    ("阻挡碰撞", "solid"),
    ("可踩踏地面", "floor"),
)

_CATEGORY_ZH_MAP: dict[str, str] = {key: label for label, key in SCENE_CATEGORY_OPTIONS}


def _configure_form_field(widget: QWidget) -> None:
    """Ensure every QFormLayout field expands horizontally and never collapses to zero width."""
    widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    widget.setMinimumWidth(0)


def _format_asset_item_text(asset: SceneAsset) -> str:
    cat_zh = _CATEGORY_ZH_MAP.get(asset.category, asset.category)
    src = str(asset.source_format or "glb").upper()
    tri_k = float(asset.triangle_count) / 1000.0
    return f"{asset.name} [{cat_zh} | {src} | {tri_k:.1f}k 面]"


class SceneAssetsPanel(QWidget):
    """Left-drawer manager for architectural scene assets, transforms, collision, and walkthrough."""

    importFileRequested = Signal()
    importRhinoRequested = Signal()
    assetRemoved = Signal(str)
    assetUpdated = Signal(str, dict)
    assetSelected = Signal(str)
    dragMoveToggled = Signal(bool)
    clearGeneratedRequested = Signal()
    overlayToggled = Signal(bool)
    openWalkthroughRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sceneAssetsPanel")
        self._assets_by_id: dict[str, SceneAsset] = {}
        self._syncing: bool = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(self.scroll_area)

        content = QWidget(self.scroll_area)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(8)

        # Top action buttons
        actions_group = QGroupBox("建筑配景与游戏场景", content)
        actions_layout = QVBoxLayout(actions_group)
        actions_layout.setContentsMargins(6, 8, 6, 6)
        actions_layout.setSpacing(6)

        self.import_file_btn = QPushButton("导入场景 (.3dm / .glb / .obj / .stl)...", actions_group)
        self.import_file_btn.setToolTip(
            "导入 Rhino .3dm、glTF .glb、Wavefront .obj 或 .stl 建筑配景模型"
        )
        self.import_file_btn.clicked.connect(self.importFileRequested.emit)
        actions_layout.addWidget(self.import_file_btn)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(6)

        self.import_rhino_btn = QPushButton("从 Rhino 9 导入...", actions_group)
        self.import_rhino_btn.setToolTip("生成 Rhino 9 实时网格导出脚本并挂载生成的 GLB")
        self.import_rhino_btn.clicked.connect(self.importRhinoRequested.emit)
        btn_row.addWidget(self.import_rhino_btn, stretch=1)

        self.remove_btn = QPushButton("删除选中", actions_group)
        self.remove_btn.setToolTip("删除当前选中的体块/场景资产 (快捷键 Delete)")
        self.remove_btn.setEnabled(False)
        self.remove_btn.clicked.connect(self._on_remove_clicked)
        btn_row.addWidget(self.remove_btn)

        self.clear_env_btn = QPushButton("清空环境", actions_group)
        self.clear_env_btn.setToolTip("一键清除 AI 生成的 [环境] / [配景] 体块（保留手动导入模型）")
        self.clear_env_btn.setEnabled(False)
        self.clear_env_btn.clicked.connect(self.clearGeneratedRequested.emit)
        btn_row.addWidget(self.clear_env_btn)
        actions_layout.addLayout(btn_row)

        self.drag_move_btn = QPushButton("3D 拖拽移动体块 (或 Shift+左键拖动)", actions_group)
        self.drag_move_btn.setCheckable(True)
        self.drag_move_btn.setToolTip(
            "开启后可在 3D 视口左键按住任意场景体块沿水平面拖动（按住 Ctrl 垂直上下调高），"
            "方向键 / PageUp / PageDown 可微调"
        )
        self.drag_move_btn.toggled.connect(self.dragMoveToggled.emit)
        actions_layout.addWidget(self.drag_move_btn)

        self.overlay_check = QCheckBox("在 3D 视口叠加显示建筑配景", actions_group)
        self.overlay_check.setChecked(True)
        self.overlay_check.toggled.connect(self.overlayToggled.emit)
        actions_layout.addWidget(self.overlay_check)

        layout.addWidget(actions_group)

        # Asset checklist
        list_group = QGroupBox("已挂载场景列表", content)
        list_layout = QVBoxLayout(list_group)
        list_layout.setContentsMargins(6, 8, 6, 6)
        list_layout.setSpacing(4)

        self.empty_hint_label = QLabel(
            "暂无建筑配景，可点击上方按钮或直接拖入 .3dm / .glb / .obj / .stl 文件。",
            list_group,
        )
        self.empty_hint_label.setWordWrap(True)
        self.empty_hint_label.setStyleSheet("color: #94a3b8; font-size: 11px;")
        list_layout.addWidget(self.empty_hint_label)

        self.asset_list = QListWidget(list_group)
        self.asset_list.setMinimumHeight(110)
        self.asset_list.setMaximumHeight(200)
        self.asset_list.itemChanged.connect(self._on_list_item_changed)
        self.asset_list.currentItemChanged.connect(self._on_current_item_changed)
        self._install_list_delete_filter()
        list_layout.addWidget(self.asset_list)

        layout.addWidget(list_group)

        # Inspector group for selected scene asset
        self.inspector_group = QGroupBox("选中场景属性", content)
        self.inspector_group.setEnabled(False)
        insp_vbox = QVBoxLayout(self.inspector_group)
        insp_vbox.setContentsMargins(6, 8, 6, 6)
        insp_vbox.setSpacing(6)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)

        self.name_edit = QLineEdit(self.inspector_group)
        _configure_form_field(self.name_edit)
        form.addRow("名称:", self.name_edit)

        self.category_combo = QComboBox(self.inspector_group)
        for label, key in SCENE_CATEGORY_OPTIONS:
            self.category_combo.addItem(label, key)
        _configure_form_field(self.category_combo)
        form.addRow("分类:", self.category_combo)

        self.collision_combo = QComboBox(self.inspector_group)
        for label, key in SCENE_COLLISION_OPTIONS:
            self.collision_combo.addItem(label, key)
        _configure_form_field(self.collision_combo)
        form.addRow("碰撞属性:", self.collision_combo)

        self.opacity_spin = QDoubleSpinBox(self.inspector_group)
        self.opacity_spin.setRange(0.05, 1.00)
        self.opacity_spin.setSingleStep(0.05)
        self.opacity_spin.setDecimals(2)
        self.opacity_spin.setValue(1.0)
        _configure_form_field(self.opacity_spin)
        form.addRow("透明度:", self.opacity_spin)

        self.offset_x_spin = self._make_offset_spin(self.inspector_group)
        form.addRow("偏移 X (m):", self.offset_x_spin)

        self.offset_y_spin = self._make_offset_spin(self.inspector_group)
        form.addRow("偏移 Y (m):", self.offset_y_spin)

        self.offset_z_spin = self._make_offset_spin(self.inspector_group)
        form.addRow("偏移 Z (m):", self.offset_z_spin)

        self.rotation_z_spin = QDoubleSpinBox(self.inspector_group)
        self.rotation_z_spin.setRange(-360.0, 360.0)
        self.rotation_z_spin.setSingleStep(5.0)
        self.rotation_z_spin.setDecimals(1)
        self.rotation_z_spin.setValue(0.0)
        _configure_form_field(self.rotation_z_spin)
        form.addRow("Z 轴旋转 (°):", self.rotation_z_spin)

        self.scale_spin = QDoubleSpinBox(self.inspector_group)
        self.scale_spin.setRange(0.001, 1000.0)
        self.scale_spin.setSingleStep(0.1)
        self.scale_spin.setDecimals(3)
        self.scale_spin.setValue(1.0)
        _configure_form_field(self.scale_spin)
        form.addRow("缩放比例:", self.scale_spin)

        insp_vbox.addLayout(form)

        # Quick nudge / rotate bar (immediately moves the selected block)
        nudge_header = QHBoxLayout()
        nudge_header.setContentsMargins(0, 2, 0, 0)
        nudge_header.setSpacing(4)
        nudge_lbl = QLabel("快速微调步长 (m):", self.inspector_group)
        self.nudge_step_spin = QDoubleSpinBox(self.inspector_group)
        self.nudge_step_spin.setRange(0.1, 50.0)
        self.nudge_step_spin.setSingleStep(0.5)
        self.nudge_step_spin.setDecimals(1)
        self.nudge_step_spin.setValue(1.0)
        self.nudge_step_spin.setMaximumWidth(78)
        nudge_header.addWidget(nudge_lbl)
        nudge_header.addWidget(self.nudge_step_spin)
        nudge_header.addStretch(1)
        insp_vbox.addLayout(nudge_header)

        nudge_row_1 = QHBoxLayout()
        nudge_row_1.setContentsMargins(0, 0, 0, 0)
        nudge_row_1.setSpacing(4)
        self.nudge_buttons: dict[str, QToolButton] = {}
        for key, label, axis, sign in (
            ("x_minus", "-X", "x", -1.0),
            ("x_plus", "+X", "x", 1.0),
            ("y_minus", "-Y", "y", -1.0),
            ("y_plus", "+Y", "y", 1.0),
            ("z_minus", "-Z", "z", -1.0),
            ("z_plus", "+Z", "z", 1.0),
        ):
            btn = QToolButton(self.inspector_group)
            btn.setText(label)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(
                lambda _checked=False, ax=axis, sgn=sign: self._on_nudge_axis(ax, sgn)
            )
            nudge_row_1.addWidget(btn)
            self.nudge_buttons[key] = btn
        insp_vbox.addLayout(nudge_row_1)

        nudge_row_2 = QHBoxLayout()
        nudge_row_2.setContentsMargins(0, 0, 0, 0)
        nudge_row_2.setSpacing(4)
        for key, label, deg in (
            ("rot_cw", "右转 -15°", -15.0),
            ("rot_ccw", "左转 +15°", 15.0),
        ):
            btn = QToolButton(self.inspector_group)
            btn.setText(label)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(
                lambda _checked=False, d=deg: self._on_nudge_rotate(d)
            )
            nudge_row_2.addWidget(btn)
            self.nudge_buttons[key] = btn
        insp_vbox.addLayout(nudge_row_2)

        self.apply_btn = QPushButton("应用属性更改", self.inspector_group)
        self.apply_btn.clicked.connect(self._on_apply_clicked)
        insp_vbox.addWidget(self.apply_btn)

        # Live-apply property edits immediately without needing to click Apply
        self.name_edit.editingFinished.connect(self._on_live_property_changed)
        self.category_combo.currentIndexChanged.connect(self._on_live_property_changed)
        self.collision_combo.currentIndexChanged.connect(self._on_live_property_changed)
        self.opacity_spin.valueChanged.connect(self._on_live_property_changed)
        self.offset_x_spin.valueChanged.connect(self._on_live_property_changed)
        self.offset_y_spin.valueChanged.connect(self._on_live_property_changed)
        self.offset_z_spin.valueChanged.connect(self._on_live_property_changed)
        self.rotation_z_spin.valueChanged.connect(self._on_live_property_changed)
        self.scale_spin.valueChanged.connect(self._on_live_property_changed)

        layout.addWidget(self.inspector_group)

        self.walkthrough_btn = QPushButton("进入游戏漫游", content)
        self.walkthrough_btn.setToolTip("切换到“游戏漫游”标签页进行第一人称 3D 沉浸巡检")
        self.walkthrough_btn.clicked.connect(self.openWalkthroughRequested.emit)
        layout.addWidget(self.walkthrough_btn)

        layout.addStretch(1)
        self.scroll_area.setWidget(content)

    @staticmethod
    def _make_offset_spin(parent: QWidget) -> QDoubleSpinBox:
        spin = QDoubleSpinBox(parent)
        spin.setRange(-100000.0, 100000.0)
        spin.setSingleStep(0.5)
        spin.setDecimals(2)
        spin.setValue(0.0)
        _configure_form_field(spin)
        return spin

    def _install_list_delete_filter(self) -> None:
        class _DeleteKeyFilter(QObject):
            def __init__(self, panel: SceneAssetsPanel) -> None:
                super().__init__(panel.asset_list)
                self._panel = panel

            def eventFilter(self, _obj: Any, event: Any) -> bool:  # noqa: N802
                if event.type() == QEvent.Type.KeyPress and event.key() in (
                    Qt.Key.Key_Delete,
                    Qt.Key.Key_Backspace,
                ):
                    self._panel._on_remove_clicked()
                    return True
                return False

        self._list_key_filter = _DeleteKeyFilter(self)
        self.asset_list.installEventFilter(self._list_key_filter)

    def set_drag_move_checked(self, enabled: bool) -> None:
        """Synchronize the 3D drag-move toggle button without re-emitting ``dragMoveToggled``."""
        with QSignalBlocker(self.drag_move_btn):
            self.drag_move_btn.setChecked(bool(enabled))

    def selected_asset_id(self) -> str | None:
        """Return the currently selected ``SceneAsset.id`` or ``None``."""
        item = self.asset_list.currentItem()
        if item is None:
            return None
        raw = item.data(Qt.ItemDataRole.UserRole)
        return str(raw) if raw else None

    def select_asset(self, asset_id: str | None, *, emit_signal: bool = False) -> bool:
        """Programmatically select a scene asset item by ID."""
        was_syncing = self._syncing
        if not emit_signal:
            self._syncing = True
        try:
            if not asset_id:
                self.asset_list.setCurrentRow(-1)
                self._populate_inspector(None)
                return False
            for row in range(self.asset_list.count()):
                item = self.asset_list.item(row)
                if item is not None and str(item.data(Qt.ItemDataRole.UserRole) or "") == asset_id:
                    self.asset_list.setCurrentRow(row)
                    self._populate_inspector(self._assets_by_id.get(asset_id))
                    return True
            return False
        finally:
            self._syncing = was_syncing

    def sync_from_model(
        self,
        model: UsmModel | None,
        *,
        select_id: str | None = None,
    ) -> None:
        """Refresh list and inspector widgets from ``model.scene_assets``, preserving selection."""
        prev_selected = select_id if select_id is not None else self.selected_asset_id()
        assets = list(model.scene_assets) if model is not None else []
        self._assets_by_id = {asset.id: asset for asset in assets}
        has_generated = any(
            a.name.startswith("[环境]") or a.name.startswith("[配景]") for a in assets
        )
        self.clear_env_btn.setEnabled(has_generated)

        self._syncing = True
        try:
            with QSignalBlocker(self.asset_list):
                existing_ids = [
                    str(self.asset_list.item(r).data(Qt.ItemDataRole.UserRole) or "")
                    for r in range(self.asset_list.count())
                ]
                new_ids = [a.id for a in assets]
                selected_row = -1
                if existing_ids == new_ids:
                    for idx, asset in enumerate(assets):
                        item = self.asset_list.item(idx)
                        if item is not None:
                            item.setText(_format_asset_item_text(asset))
                            item.setCheckState(
                                Qt.CheckState.Checked if asset.visible else Qt.CheckState.Unchecked
                            )
                            item.setToolTip(f"{asset.id} | {asset.asset_path}")
                        if prev_selected and asset.id == prev_selected:
                            selected_row = idx
                else:
                    self.asset_list.clear()
                    for idx, asset in enumerate(assets):
                        item = QListWidgetItem(_format_asset_item_text(asset))
                        item.setData(Qt.ItemDataRole.UserRole, asset.id)
                        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        item.setCheckState(
                            Qt.CheckState.Checked if asset.visible else Qt.CheckState.Unchecked
                        )
                        item.setToolTip(f"{asset.id} | {asset.asset_path}")
                        self.asset_list.addItem(item)
                        if prev_selected and asset.id == prev_selected:
                            selected_row = idx

                if selected_row < 0 and assets:
                    selected_row = 0

                if selected_row >= 0:
                    self.asset_list.setCurrentRow(selected_row)
                else:
                    self.asset_list.setCurrentRow(-1)

            self.empty_hint_label.setVisible(len(assets) == 0)
            active_id = self.selected_asset_id()
            self._populate_inspector(self._assets_by_id.get(active_id) if active_id else None)
        finally:
            self._syncing = False

    def _populate_inspector(self, asset: SceneAsset | None) -> None:
        has_asset = asset is not None
        self.inspector_group.setEnabled(has_asset)
        self.remove_btn.setEnabled(has_asset)

        widgets = (
            self.name_edit,
            self.category_combo,
            self.collision_combo,
            self.opacity_spin,
            self.offset_x_spin,
            self.offset_y_spin,
            self.offset_z_spin,
            self.rotation_z_spin,
            self.scale_spin,
        )
        blockers = [QSignalBlocker(w) for w in widgets]
        try:
            if asset is None:
                self.name_edit.clear()
                self.category_combo.setCurrentIndex(0)
                self.collision_combo.setCurrentIndex(0)
                self.opacity_spin.setValue(1.0)
                self.offset_x_spin.setValue(0.0)
                self.offset_y_spin.setValue(0.0)
                self.offset_z_spin.setValue(0.0)
                self.rotation_z_spin.setValue(0.0)
                self.scale_spin.setValue(1.0)
                return

            if not (self.name_edit.hasFocus() and self.name_edit.text() == asset.name):
                self.name_edit.setText(asset.name)
            cat_idx = self.category_combo.findData(asset.category)
            self.category_combo.setCurrentIndex(cat_idx if cat_idx >= 0 else 0)
            col_idx = self.collision_combo.findData(asset.collision)
            self.collision_combo.setCurrentIndex(col_idx if col_idx >= 0 else 0)
            for spin, val in (
                (self.opacity_spin, float(asset.opacity)),
                (self.offset_x_spin, float(asset.offset_xyz[0])),
                (self.offset_y_spin, float(asset.offset_xyz[1])),
                (self.offset_z_spin, float(asset.offset_xyz[2])),
                (self.rotation_z_spin, float(asset.rotation_z_deg)),
                (self.scale_spin, float(asset.scale)),
            ):
                if spin.hasFocus() and abs(float(spin.value()) - val) < 1e-6:
                    continue
                spin.setValue(val)
        finally:
            del blockers

    def _on_current_item_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        if self._syncing:
            return
        asset_id = str(current.data(Qt.ItemDataRole.UserRole) or "") if current is not None else ""
        self._populate_inspector(self._assets_by_id.get(asset_id) if asset_id else None)
        if asset_id:
            self.assetSelected.emit(asset_id)

    def _on_list_item_changed(self, item: QListWidgetItem) -> None:
        if self._syncing or item is None:
            return
        asset_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not asset_id:
            return
        visible = item.checkState() == Qt.CheckState.Checked
        existing = self._assets_by_id.get(asset_id)
        if existing is not None and bool(existing.visible) == visible:
            return
        self.assetUpdated.emit(asset_id, {"visible": visible})

    def _collect_inspector_updates(self, asset_id: str) -> dict[str, Any]:
        name = self.name_edit.text().strip() or asset_id
        return {
            "name": name,
            "category": str(self.category_combo.currentData() or "facade"),
            "collision": str(self.collision_combo.currentData() or "none"),
            "opacity": round(float(self.opacity_spin.value()), 4),
            "offset_xyz": (
                round(float(self.offset_x_spin.value()), 4),
                round(float(self.offset_y_spin.value()), 4),
                round(float(self.offset_z_spin.value()), 4),
            ),
            "rotation_z_deg": round(float(self.rotation_z_spin.value()), 3),
            "scale": round(float(self.scale_spin.value()), 6),
        }

    def _on_live_property_changed(self, *_args: Any) -> None:
        if self._syncing:
            return
        asset_id = self.selected_asset_id()
        if not asset_id:
            return
        updates = self._collect_inspector_updates(asset_id)
        self.assetUpdated.emit(asset_id, updates)

    def _on_nudge_axis(self, axis: str, sign: float) -> None:
        if not self.selected_asset_id():
            return
        step = float(self.nudge_step_spin.value()) * float(sign)
        if axis == "x":
            self.offset_x_spin.setValue(float(self.offset_x_spin.value()) + step)
        elif axis == "y":
            self.offset_y_spin.setValue(float(self.offset_y_spin.value()) + step)
        elif axis == "z":
            self.offset_z_spin.setValue(float(self.offset_z_spin.value()) + step)

    def _on_nudge_rotate(self, delta_deg: float) -> None:
        if not self.selected_asset_id():
            return
        raw = (float(self.rotation_z_spin.value()) + float(delta_deg)) % 360.0
        if raw > 180.0:
            raw -= 360.0
        self.rotation_z_spin.setValue(raw)

    def _on_apply_clicked(self) -> None:
        asset_id = self.selected_asset_id()
        if not asset_id:
            return
        self.assetUpdated.emit(asset_id, self._collect_inspector_updates(asset_id))

    def _on_remove_clicked(self) -> None:
        asset_id = self.selected_asset_id()
        if asset_id:
            self.assetRemoved.emit(asset_id)


__all__ = [
    "SCENE_CATEGORY_OPTIONS",
    "SCENE_COLLISION_OPTIONS",
    "SceneAssetsPanel",
]
