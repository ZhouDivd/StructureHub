"""Modal dialogs for story creation, multi-story copy, and YJK-style story assembly."""

from __future__ import annotations

import re
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from structai.usm import StoryDef, UsmModel
from structai.viewer.layout2d.story_ops import StoryAssemblyRow, list_standard_floor_groups
from structai.viewer.themes import build_indicator_qss, get_theme_tokens

_NAME_NUM_RE = re.compile(r"^(?P<prefix>[A-Za-z]*)(?P<num>\d+)(?P<suffix>[A-Za-z]*)$")


def _build_dialog_qss(light_theme: bool) -> str:
    tokens = get_theme_tokens(light_theme)
    return f"""
QDialog {{
    background-color: {tokens['bg_window']};
    color: {tokens['text_primary']};
}}
QGroupBox {{
    background-color: {tokens['bg_surface']};
    border: 1px solid {tokens['border']};
    border-radius: 8px;
    margin-top: 12px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
    color: {tokens['accent']};
}}
QLabel {{
    background-color: transparent;
    color: {tokens['text_primary']};
}}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QListWidget, QTableWidget {{
    background-color: {tokens['bg_surface']};
    color: {tokens['text_primary']};
    border: 1px solid {tokens['border']};
    border-radius: 5px;
    padding: 2px 6px;
}}
QHeaderView::section {{
    background-color: {tokens['bg_elevated']};
    color: {tokens['text_primary']};
    border: 1px solid {tokens['border']};
    padding: 4px 6px;
    font-weight: 600;
}}
QPushButton {{
    background-color: {tokens['bg_elevated']};
    color: {tokens['text_primary']};
    border: 1px solid {tokens['border']};
    border-radius: 6px;
    padding: 5px 12px;
}}
QPushButton:hover {{
    border-color: {tokens['accent']};
    background-color: {tokens['accent_soft']};
}}
""" + build_indicator_qss(light=light_theme)


def _sort_stories(stories: list[StoryDef]) -> list[StoryDef]:
    return sorted(stories, key=lambda s: (float(s.bottom_z), int(s.no)))


def _suggest_next_name(used_names: set[str], stories: list[StoryDef], *, is_basement: bool) -> str:
    idx = sum(1 for s in stories if bool(s.is_basement) == is_basement) + 1
    while True:
        cand = f"B{idx}" if is_basement else f"{idx}F"
        if cand not in used_names:
            return cand
        idx += 1


def _preview_name_range(name: str, repeat_count: int, is_basement: bool) -> str:
    base = name.strip()
    if repeat_count <= 1 or not base:
        return base
    match = _NAME_NUM_RE.match(base)
    if match is None:
        return f"{base}-1 ~ {base}-{repeat_count}"
    prefix = match.group("prefix")
    num = int(match.group("num"))
    suffix = match.group("suffix")
    if is_basement and prefix.upper() == "B" and num - (repeat_count - 1) >= 1:
        end_num = num - (repeat_count - 1)
    else:
        end_num = num + (repeat_count - 1)
    return f"{base} ~ {prefix}{end_num}{suffix}"


class CreateStoryDialog(QDialog):
    """Modal dialog for inserting a new story at top, basement, or relative to a story."""

    def __init__(
        self,
        existing_stories: list[StoryDef],
        active_story_no: int | None = None,
        parent: QWidget | None = None,
        *,
        light_theme: bool = False,
    ) -> None:
        super().__init__(parent)
        self._light_theme = bool(light_theme)
        self._stories = _sort_stories(list(existing_stories))
        self._used_names = {s.name for s in self._stories}
        self._name_edited_by_user = False

        self.setWindowTitle("新建楼层")
        self.setMinimumWidth(420)
        self.setStyleSheet(_build_dialog_qss(self._light_theme))

        root = QVBoxLayout(self)
        root.setSpacing(10)

        tokens = get_theme_tokens(self._light_theme)
        hint = QLabel("在模型中插入新自然层（默认新建独立标准层，支持延续下层柱墙）。", self)
        hint.setStyleSheet(f"color: {tokens['text_muted']}; font-size: 11px;")
        root.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(8)

        self.name_edit = QLineEdit(self)
        self.name_edit.setText(_suggest_next_name(self._used_names, self._stories, is_basement=False))
        self.name_edit.textEdited.connect(self._on_name_edited)

        self.height_spin = QDoubleSpinBox(self)
        self.height_spin.setRange(0.5, 30.0)
        self.height_spin.setDecimals(2)
        self.height_spin.setSingleStep(0.1)
        self.height_spin.setValue(3.6)
        self.height_spin.setSuffix(" m")

        self.position_combo = QComboBox(self)
        for label, key in (
            ("顶层之上", "top"),
            ("指定层之上", "above"),
            ("指定层之下", "below"),
            ("地下室 (最底层之下)", "basement"),
        ):
            self.position_combo.addItem(label, key)
        self.position_combo.currentIndexChanged.connect(self._on_position_changed)

        self.ref_story_combo = QComboBox(self)
        ref_idx = 0
        for idx, st in enumerate(self._stories):
            self.ref_story_combo.addItem(
                f"{st.name} (Z={st.bottom_z:.2f}~{st.top_z:.2f} m)",
                int(st.no),
            )
            if active_story_no is not None and st.no == active_story_no:
                ref_idx = idx
        if self._stories:
            self.ref_story_combo.setCurrentIndex(ref_idx)

        self.copy_verticals_check = QCheckBox("向上/沿邻层延续柱与剪力墙", self)
        self.copy_verticals_check.setChecked(True)

        form.addRow("新楼层名称:", self.name_edit)
        form.addRow("层高 (m):", self.height_spin)
        form.addRow("插入位置:", self.position_combo)
        form.addRow("参考楼层:", self.ref_story_combo)
        form.addRow("", self.copy_verticals_check)
        root.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.ok_btn = QPushButton("确定新建", self)
        self.cancel_btn = QPushButton("取消", self)
        self.ok_btn.clicked.connect(self.accept)
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.ok_btn)
        btn_row.addWidget(self.cancel_btn)
        root.addLayout(btn_row)

        self._on_position_changed()

    def _on_name_edited(self, _text: str) -> None:
        self._name_edited_by_user = True

    def _on_position_changed(self) -> None:
        pos = str(self.position_combo.currentData() or "top")
        needs_ref = pos in ("above", "below") and bool(self._stories)
        self.ref_story_combo.setEnabled(needs_ref)
        if not self._name_edited_by_user:
            self.name_edit.setText(
                _suggest_next_name(self._used_names, self._stories, is_basement=(pos == "basement"))
            )

    def accept(self) -> None:
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "参数提示", "请输入有效的楼层名称。")
            return
        super().accept()

    def values(self) -> dict[str, Any]:
        pos = str(self.position_combo.currentData() or "top")
        ref_no = self.ref_story_combo.currentData() if pos in ("above", "below") else None
        return {
            "name": self.name_edit.text().strip()
            or _suggest_next_name(self._used_names, self._stories, is_basement=(pos == "basement")),
            "height": float(self.height_spin.value()),
            "position": pos,
            "reference_story_no": int(ref_no) if ref_no is not None else None,
            "copy_verticals": bool(self.copy_verticals_check.isChecked()),
            "std_floor_no": None,
        }


class CopyStoryDialog(QDialog):
    """Modal dialog for copying a source story to existing or newly appended stories."""

    def __init__(
        self,
        existing_stories: list[StoryDef],
        active_story_no: int | None = None,
        parent: QWidget | None = None,
        *,
        light_theme: bool = False,
    ) -> None:
        super().__init__(parent)
        self._light_theme = bool(light_theme)
        self._stories = _sort_stories(list(existing_stories))

        self.setWindowTitle("复制楼层（支持标准层关联与选择性复制）")
        self.setMinimumWidth(490)
        self.setStyleSheet(_build_dialog_qss(self._light_theme))

        root = QVBoxLayout(self)
        root.setSpacing(10)

        src_form = QFormLayout()
        self.source_combo = QComboBox(self)
        src_idx = 0
        for idx, st in enumerate(self._stories):
            self.source_combo.addItem(
                f"{st.name} (标准层 {st.std_floor_no}, H={st.height:.2f} m)",
                int(st.no),
            )
            if active_story_no is not None and st.no == active_story_no:
                src_idx = idx
        if self._stories:
            self.source_combo.setCurrentIndex(src_idx)
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        src_form.addRow("源楼层:", self.source_combo)
        root.addLayout(src_form)

        # Target mode group
        target_box = QGroupBox("目标楼层设置", self)
        target_lay = QVBoxLayout(target_box)
        target_lay.setSpacing(6)
        self._target_mode_group = QButtonGroup(self)

        self.mode_existing_radio = QRadioButton("复制到已有楼层", target_box)
        self._target_mode_group.addButton(self.mode_existing_radio)
        target_lay.addWidget(self.mode_existing_radio)

        self.target_list = QListWidget(target_box)
        self.target_list.setMaximumHeight(130)
        target_lay.addWidget(self.target_list)

        self.mode_new_radio = QRadioButton("顶层之上新建并复制", target_box)
        self._target_mode_group.addButton(self.mode_new_radio)
        target_lay.addWidget(self.mode_new_radio)

        new_row = QHBoxLayout()
        new_row.setContentsMargins(20, 0, 0, 0)
        new_row.setSpacing(8)
        new_row.addWidget(QLabel("新建层数:", target_box))
        self.new_count_spin = QSpinBox(target_box)
        self.new_count_spin.setRange(1, 50)
        self.new_count_spin.setValue(1)
        self.new_count_spin.setSuffix(" 层")
        new_row.addWidget(self.new_count_spin)

        self.keep_height_check = QCheckBox("保持源层高", target_box)
        self.keep_height_check.setChecked(True)
        new_row.addWidget(self.keep_height_check)

        self.new_height_spin = QDoubleSpinBox(target_box)
        self.new_height_spin.setRange(0.5, 30.0)
        self.new_height_spin.setDecimals(2)
        self.new_height_spin.setSingleStep(0.1)
        self.new_height_spin.setValue(float(self._stories[src_idx].height) if self._stories else 3.6)
        self.new_height_spin.setSuffix(" m")
        new_row.addWidget(self.new_height_spin)
        new_row.addStretch(1)
        target_lay.addLayout(new_row)
        root.addWidget(target_box)

        # Standard-floor binding mode
        bind_box = QGroupBox("标准层关联模式", self)
        bind_lay = QVBoxLayout(bind_box)
        self._bind_group = QButtonGroup(self)
        self.independent_radio = QRadioButton("独立标准层副本（互不影响）", bind_box)
        self.link_std_radio = QRadioButton(
            "关联同一标准层（YJK 模式：修改标准层自动同步全组）", bind_box
        )
        self._bind_group.addButton(self.independent_radio)
        self._bind_group.addButton(self.link_std_radio)
        self.independent_radio.setChecked(True)
        bind_lay.addWidget(self.independent_radio)
        bind_lay.addWidget(self.link_std_radio)
        root.addWidget(bind_box)

        # Categories to copy
        cat_box = QGroupBox("复制内容筛选", self)
        cat_lay = QVBoxLayout(cat_box)
        row1 = QHBoxLayout()
        self.col_check = QCheckBox("柱 (column)", cat_box)
        self.beam_check = QCheckBox("主梁 (beam)", cat_box)
        self.other_check = QCheckBox("次梁/其它 (other)", cat_box)
        self.brace_check = QCheckBox("斜撑 (brace/truss)", cat_box)
        for cb in (self.col_check, self.beam_check, self.other_check, self.brace_check):
            cb.setChecked(True)
            row1.addWidget(cb)
        row2 = QHBoxLayout()
        self.wall_check = QCheckBox("剪力墙 (wall)", cat_box)
        self.slab_check = QCheckBox("楼板 (slab)", cat_box)
        self.load_check = QCheckBox("荷载 (loads)", cat_box)
        for cb in (self.wall_check, self.slab_check, self.load_check):
            cb.setChecked(True)
            row2.addWidget(cb)
        row2.addStretch(1)
        self.clear_target_check = QCheckBox("清空目标层已有构件", cat_box)
        self.clear_target_check.setChecked(True)
        cat_lay.addLayout(row1)
        cat_lay.addLayout(row2)
        cat_lay.addWidget(self.clear_target_check)
        root.addWidget(cat_box)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.ok_btn = QPushButton("执行复制", self)
        self.cancel_btn = QPushButton("取消", self)
        self.ok_btn.clicked.connect(self.accept)
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.ok_btn)
        btn_row.addWidget(self.cancel_btn)
        root.addLayout(btn_row)

        if len(self._stories) > 1:
            self.mode_existing_radio.setChecked(True)
        else:
            self.mode_new_radio.setChecked(True)
            self.mode_existing_radio.setEnabled(False)

        self.mode_existing_radio.toggled.connect(self._sync_target_mode_enabled)
        self.mode_new_radio.toggled.connect(self._sync_target_mode_enabled)
        self.keep_height_check.toggled.connect(self._sync_target_mode_enabled)
        for cb in (
            self.col_check,
            self.beam_check,
            self.other_check,
            self.brace_check,
            self.wall_check,
            self.slab_check,
            self.load_check,
        ):
            cb.toggled.connect(self._sync_binding_mode_for_filter)

        self._rebuild_target_list()
        self._sync_target_mode_enabled()
        self._sync_binding_mode_for_filter()

    def _current_source_story(self) -> StoryDef | None:
        src_no = self.source_combo.currentData()
        return next((s for s in self._stories if s.no == src_no), None)

    def _on_source_changed(self) -> None:
        src = self._current_source_story()
        if src is not None and self.keep_height_check.isChecked():
            self.new_height_spin.setValue(float(src.height))
        self._rebuild_target_list()

    def _rebuild_target_list(self) -> None:
        checked_nos: set[int] = set()
        for i in range(self.target_list.count()):
            item_i = self.target_list.item(i)
            raw_no = item_i.data(Qt.ItemDataRole.UserRole)
            if raw_no is not None and item_i.checkState() == Qt.CheckState.Checked:
                checked_nos.add(int(raw_no))
        src_no = self.source_combo.currentData()
        self.target_list.clear()
        for st in self._stories:
            if st.no == src_no:
                continue
            item = QListWidgetItem(
                f"{st.name} (标准层 {st.std_floor_no}, Z={st.bottom_z:.2f}~{st.top_z:.2f} m)"
            )
            item.setData(Qt.ItemDataRole.UserRole, int(st.no))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if st.no in checked_nos else Qt.CheckState.Unchecked
            )
            self.target_list.addItem(item)
        if self.target_list.count() == 0:
            hint = QListWidgetItem("（当前仅 1 个楼层，请使用下方「顶层之上新建并复制」）")
            hint.setFlags(Qt.ItemFlag.NoItemFlags)
            hint.setData(Qt.ItemDataRole.UserRole, None)
            self.target_list.addItem(hint)

    def _sync_target_mode_enabled(self) -> None:
        use_existing = self.mode_existing_radio.isChecked()
        self.target_list.setEnabled(use_existing)
        self.new_count_spin.setEnabled(not use_existing)
        self.keep_height_check.setEnabled(not use_existing)
        self.new_height_spin.setEnabled((not use_existing) and (not self.keep_height_check.isChecked()))

    def _is_full_floor_copy(self) -> bool:
        return all(
            cb.isChecked()
            for cb in (
                self.col_check,
                self.beam_check,
                self.other_check,
                self.brace_check,
                self.wall_check,
                self.slab_check,
                self.load_check,
            )
        )

    def _sync_binding_mode_for_filter(self) -> None:
        full_copy = self._is_full_floor_copy()
        self.link_std_radio.setEnabled(full_copy)
        if not full_copy:
            if self.link_std_radio.isChecked():
                self.independent_radio.setChecked(True)
            self.link_std_radio.setToolTip(
                "仅选择复制部分构件类别时，目标层与源层构件不一致，须使用「独立标准层副本」"
            )
        else:
            self.link_std_radio.setToolTip(
                "完整复制全层内容后可绑定为同一标准层，修改任一层自动同步全组"
            )

    def accept(self) -> None:
        if not any(
            cb.isChecked()
            for cb in (
                self.col_check,
                self.beam_check,
                self.other_check,
                self.brace_check,
                self.wall_check,
                self.slab_check,
            )
        ):
            QMessageBox.warning(
                self,
                "未选择复制构件",
                "请至少勾选一种要复制的结构构件或楼板类型。",
            )
            return
        if self.mode_existing_radio.isChecked():
            selected = [
                self.target_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.target_list.count())
                if self.target_list.item(i).data(Qt.ItemDataRole.UserRole) is not None
                and self.target_list.item(i).checkState() == Qt.CheckState.Checked
            ]
            if not selected:
                QMessageBox.warning(
                    self,
                    "目标楼层未选择",
                    "请至少勾选一个目标楼层，或切换到「顶层之上新建并复制」。",
                )
                return
        super().accept()

    def values(self) -> dict[str, Any]:
        all_roles_checked = (
            self.col_check.isChecked()
            and self.beam_check.isChecked()
            and self.other_check.isChecked()
            and self.brace_check.isChecked()
        )
        include_roles: set[str] | None
        if all_roles_checked:
            include_roles = None
        else:
            include_roles = set()
            if self.col_check.isChecked():
                include_roles.add("column")
            if self.beam_check.isChecked() and self.other_check.isChecked():
                include_roles.update({"beam", "other"})
            elif self.beam_check.isChecked():
                include_roles.add("primary_beam")
            elif self.other_check.isChecked():
                include_roles.update({"secondary_beam", "other"})
            if self.brace_check.isChecked():
                include_roles.update({"brace", "truss"})

        use_existing = self.mode_existing_radio.isChecked()
        target_nos = (
            [
                int(self.target_list.item(i).data(Qt.ItemDataRole.UserRole))
                for i in range(self.target_list.count())
                if self.target_list.item(i).data(Qt.ItemDataRole.UserRole) is not None
                and self.target_list.item(i).checkState() == Qt.CheckState.Checked
            ]
            if use_existing
            else None
        )
        return {
            "source_story_no": int(self.source_combo.currentData()),
            "target_story_nos": target_nos,
            "create_new_count": 0 if use_existing else int(self.new_count_spin.value()),
            "new_height": (
                None
                if (use_existing or self.keep_height_check.isChecked())
                else float(self.new_height_spin.value())
            ),
            "include_roles": include_roles,
            "include_slabs": bool(self.slab_check.isChecked()),
            "include_walls": bool(self.wall_check.isChecked()),
            "include_loads": bool(self.load_check.isChecked()),
            "clear_target": bool(self.clear_target_check.isChecked()),
            "link_standard_floor": bool(self.link_std_radio.isChecked()),
        }


class StoryAssemblyDialog(QDialog):
    """YJK-style declarative floor assembly dialog with real-time elevation table."""

    _COL_NAME = 0
    _COL_STD = 1
    _COL_HEIGHT = 2
    _COL_REPEAT = 3
    _COL_BOT_Z = 4
    _COL_TOP_Z = 5
    _COL_BASEMENT = 6

    def __init__(
        self,
        stories: list[StoryDef],
        model: UsmModel | None = None,
        parent: QWidget | None = None,
        *,
        light_theme: bool = False,
    ) -> None:
        super().__init__(parent)
        self._light_theme = bool(light_theme)
        self._model = model
        self._stories = _sort_stories(list(stories))
        self._rebuilding = False
        self._std_floor_labels: dict[int, str] = {}

        for std_no, grp in sorted(list_standard_floor_groups(self._stories).items()):
            rep = grp[0].name
            self._std_floor_labels[int(std_no)] = f"标准层 {std_no} ({rep})"
        if not self._std_floor_labels:
            self._std_floor_labels[1] = "空白标准层 1"

        self.setWindowTitle("楼层组装（YJK 标准层 / 自然层表）")
        self.setMinimumSize(780, 500)
        self.setStyleSheet(_build_dialog_qss(self._light_theme))

        root = QVBoxLayout(self)
        root.setSpacing(8)

        # Top bar: base elevation + live summary badge
        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        top_row.addWidget(QLabel("最底层底标高 (m):", self))
        self.base_elevation_spin = QDoubleSpinBox(self)
        self.base_elevation_spin.setRange(-100.0, 100.0)
        self.base_elevation_spin.setDecimals(3)
        self.base_elevation_spin.setSingleStep(0.1)
        self.base_elevation_spin.setValue(float(self._stories[0].bottom_z) if self._stories else 0.0)
        self.base_elevation_spin.setSuffix(" m")
        self.base_elevation_spin.valueChanged.connect(self._recalculate_elevations)
        top_row.addWidget(self.base_elevation_spin)

        tokens = get_theme_tokens(self._light_theme)
        self.summary_label = QLabel(self)
        self.summary_label.setStyleSheet(
            f"background-color: {tokens['accent_soft']}; color: {tokens['accent']}; "
            f"border: 1px solid {tokens['accent']}; border-radius: 8px; "
            "padding: 3px 10px; font-weight: 600;"
        )
        top_row.addStretch(1)
        top_row.addWidget(self.summary_label)
        root.addLayout(top_row)

        # Standard floor quick bar
        std_bar = QHBoxLayout()
        std_bar.setSpacing(6)
        std_bar.addWidget(QLabel("可用标准层:", self))
        self.std_chips_widget = QWidget(self)
        self.std_chips_layout = QHBoxLayout(self.std_chips_widget)
        self.std_chips_layout.setContentsMargins(0, 0, 0, 0)
        self.std_chips_layout.setSpacing(4)
        std_bar.addWidget(self.std_chips_widget, stretch=1)

        self.new_std_floor_btn = QPushButton("+新建空白标准层", self)
        self.new_std_floor_btn.clicked.connect(self._on_add_blank_std_floor)
        std_bar.addWidget(self.new_std_floor_btn)
        root.addLayout(std_bar)

        # Main 7-column assembly table
        self.table = QTableWidget(0, 7, self)
        self.table.setHorizontalHeaderLabels(
            [
                "层名",
                "引用标准层",
                "层高 (m)",
                "连续层数 (×N)",
                "层底标高 (m)",
                "层顶标高 (m)",
                "地下室",
            ]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(self._COL_NAME, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(self._COL_STD, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(self._COL_HEIGHT, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(self._COL_REPEAT, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(self._COL_BOT_Z, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(self._COL_TOP_Z, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(self._COL_BASEMENT, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemChanged.connect(self._on_table_item_changed)
        root.addWidget(self.table, stretch=1)

        # Row action bar
        action_row = QHBoxLayout()
        action_row.setSpacing(6)
        self.add_row_btn = QPushButton("添加行", self)
        self.delete_row_btn = QPushButton("删除行", self)
        self.move_up_btn = QPushButton("上移", self)
        self.move_down_btn = QPushButton("下移", self)
        self.reset_rows_btn = QPushButton("清空重组", self)

        self.add_row_btn.clicked.connect(self._on_add_row)
        self.delete_row_btn.clicked.connect(self._on_delete_row)
        self.move_up_btn.clicked.connect(self._on_move_up)
        self.move_down_btn.clicked.connect(self._on_move_down)
        self.reset_rows_btn.clicked.connect(self._on_reset_rows)

        for btn in (
            self.add_row_btn,
            self.delete_row_btn,
            self.move_up_btn,
            self.move_down_btn,
            self.reset_rows_btn,
        ):
            action_row.addWidget(btn)
        action_row.addStretch(1)
        self.include_loads_check = QCheckBox("同步复制荷载", self)
        self.include_loads_check.setChecked(True)
        action_row.addWidget(self.include_loads_check)
        root.addLayout(action_row)

        # Bottom dialog buttons
        dlg_btns = QHBoxLayout()
        dlg_btns.addStretch(1)
        self.ok_btn = QPushButton("应用楼层组装", self)
        self.cancel_btn = QPushButton("取消", self)
        self.ok_btn.clicked.connect(self.accept)
        self.cancel_btn.clicked.connect(self.reject)
        dlg_btns.addWidget(self.ok_btn)
        dlg_btns.addWidget(self.cancel_btn)
        root.addLayout(dlg_btns)

        initial_rows = self._compress_stories(self._stories)
        self._populate_rows(initial_rows)
        self._refresh_std_chips()
        self._recalculate_elevations()

    @staticmethod
    def _compress_stories(stories: list[StoryDef]) -> list[StoryAssemblyRow]:
        if not stories:
            return [
                StoryAssemblyRow(
                    name="1F",
                    std_floor_no=1,
                    height=3.6,
                    repeat_count=1,
                    is_basement=False,
                    source_story_no=None,
                )
            ]
        ordered = _sort_stories(stories)
        rows: list[StoryAssemblyRow] = []
        for st in ordered:
            if (
                rows
                and rows[-1].std_floor_no == int(st.std_floor_no)
                and abs(float(rows[-1].height) - float(st.height)) <= 1e-4
                and bool(rows[-1].is_basement) == bool(st.is_basement)
            ):
                rows[-1].repeat_count += 1
            else:
                rows.append(
                    StoryAssemblyRow(
                        name=st.name,
                        std_floor_no=int(st.std_floor_no),
                        height=float(st.height),
                        repeat_count=1,
                        is_basement=bool(st.is_basement),
                        source_story_no=int(st.no),
                    )
                )
        return rows

    def _populate_rows(self, rows: list[StoryAssemblyRow]) -> None:
        self._rebuilding = True
        try:
            self.table.setRowCount(0)
            for row in rows:
                self._append_row_widgets(row)
        finally:
            self._rebuilding = False

    def _append_row_widgets(self, row: StoryAssemblyRow) -> int:
        r = self.table.rowCount()
        self.table.insertRow(r)

        if int(row.std_floor_no) not in self._std_floor_labels:
            self._std_floor_labels[int(row.std_floor_no)] = f"空白标准层 {int(row.std_floor_no)}"

        name_item = QTableWidgetItem(row.name)
        name_item.setData(Qt.ItemDataRole.UserRole, row.source_story_no)
        self.table.setItem(r, self._COL_NAME, name_item)

        std_combo = QComboBox(self.table)
        self._populate_std_combo(std_combo, int(row.std_floor_no))
        std_combo.currentIndexChanged.connect(lambda _i: self._recalculate_elevations())
        self.table.setCellWidget(r, self._COL_STD, std_combo)

        h_spin = QDoubleSpinBox(self.table)
        h_spin.setRange(0.5, 30.0)
        h_spin.setDecimals(2)
        h_spin.setSingleStep(0.1)
        h_spin.setValue(max(0.5, float(row.height)))
        h_spin.valueChanged.connect(lambda _v: self._recalculate_elevations())
        self.table.setCellWidget(r, self._COL_HEIGHT, h_spin)

        rep_spin = QSpinBox(self.table)
        rep_spin.setRange(1, 200)
        rep_spin.setPrefix("×")
        rep_spin.setValue(max(1, int(row.repeat_count)))
        rep_spin.valueChanged.connect(lambda _v: self._recalculate_elevations())
        self.table.setCellWidget(r, self._COL_REPEAT, rep_spin)

        for col in (self._COL_BOT_Z, self._COL_TOP_Z):
            z_item = QTableWidgetItem("0.000")
            z_item.setFlags(z_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            z_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, col, z_item)

        base_wrap = QWidget(self.table)
        base_lay = QHBoxLayout(base_wrap)
        base_lay.setContentsMargins(0, 0, 0, 0)
        base_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        base_chk = QCheckBox(base_wrap)
        base_chk.setChecked(bool(row.is_basement))
        base_chk.toggled.connect(lambda _c: self._recalculate_elevations())
        base_lay.addWidget(base_chk)
        self.table.setCellWidget(r, self._COL_BASEMENT, base_wrap)
        return r

    def _populate_std_combo(self, combo: QComboBox, selected_std_no: int) -> None:
        combo.blockSignals(True)
        try:
            combo.clear()
            sel_idx = 0
            for idx, (std_no, label) in enumerate(sorted(self._std_floor_labels.items())):
                combo.addItem(label, std_no)
                if std_no == selected_std_no:
                    sel_idx = idx
            combo.setCurrentIndex(sel_idx)
        finally:
            combo.blockSignals(False)

    def _refresh_all_std_combos(self) -> None:
        for r in range(self.table.rowCount()):
            combo = self.table.cellWidget(r, self._COL_STD)
            if isinstance(combo, QComboBox):
                cur_std = int(combo.currentData() or 1)
                self._populate_std_combo(combo, cur_std)

    def _refresh_std_chips(self) -> None:
        while self.std_chips_layout.count():
            item = self.std_chips_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        tokens = get_theme_tokens(self._light_theme)
        for std_no, label in sorted(self._std_floor_labels.items())[:8]:
            chip = QLabel(label, self.std_chips_widget)
            chip.setStyleSheet(
                f"background-color: {tokens['bg_elevated']}; color: {tokens['text_secondary']}; "
                f"border: 1px solid {tokens['border']}; border-radius: 10px; "
                "padding: 2px 8px; font-size: 11px;"
            )
            self.std_chips_layout.addWidget(chip)
        if len(self._std_floor_labels) > 8:
            more = QLabel(f"+{len(self._std_floor_labels) - 8}", self.std_chips_widget)
            more.setStyleSheet(f"color: {tokens['text_muted']}; font-size: 11px;")
            self.std_chips_layout.addWidget(more)
        self.std_chips_layout.addStretch(1)

    def _collect_row(self, r: int) -> StoryAssemblyRow:
        name_item = self.table.item(r, self._COL_NAME)
        name = name_item.text().strip() if name_item is not None else ""
        src_no = name_item.data(Qt.ItemDataRole.UserRole) if name_item is not None else None
        std_combo = self.table.cellWidget(r, self._COL_STD)
        std_no = int(std_combo.currentData()) if isinstance(std_combo, QComboBox) else 1
        h_spin = self.table.cellWidget(r, self._COL_HEIGHT)
        h = float(h_spin.value()) if isinstance(h_spin, QDoubleSpinBox) else 3.6
        rep_spin = self.table.cellWidget(r, self._COL_REPEAT)
        rep = int(rep_spin.value()) if isinstance(rep_spin, QSpinBox) else 1
        base_wrap = self.table.cellWidget(r, self._COL_BASEMENT)
        chk = base_wrap.findChild(QCheckBox) if base_wrap is not None else None
        is_base = bool(chk.isChecked()) if chk is not None else False
        return StoryAssemblyRow(
            name=name or f"{r + 1}F",
            std_floor_no=std_no,
            height=h,
            repeat_count=rep,
            is_basement=is_base,
            source_story_no=int(src_no) if src_no is not None else None,
        )

    def _collect_rows(self) -> list[StoryAssemblyRow]:
        return [self._collect_row(r) for r in range(self.table.rowCount())]

    def _on_table_item_changed(self, item: QTableWidgetItem) -> None:
        if self._rebuilding:
            return
        if item.column() == self._COL_NAME:
            self._recalculate_elevations()

    def _recalculate_elevations(self) -> None:
        if self._rebuilding:
            return
        self._rebuilding = True
        try:
            cur_z = float(self.base_elevation_spin.value())
            rows = self._collect_rows()
            used_stds: set[int] = set()
            nat_count = 0
            base_count = 0
            total_h = 0.0

            for r, row in enumerate(rows):
                bot_z = round(cur_z, 6)
                span_h = round(float(row.height) * int(row.repeat_count), 6)
                top_z = round(bot_z + span_h, 6)
                cur_z = top_z

                used_stds.add(int(row.std_floor_no))
                nat_count += int(row.repeat_count)
                if row.is_basement:
                    base_count += int(row.repeat_count)
                total_h += span_h

                bot_item = self.table.item(r, self._COL_BOT_Z)
                top_item = self.table.item(r, self._COL_TOP_Z)
                if bot_item is not None:
                    bot_item.setText(f"{bot_z:.3f}")
                if top_item is not None:
                    top_item.setText(f"{top_z:.3f}")

                name_item = self.table.item(r, self._COL_NAME)
                if name_item is not None:
                    if row.repeat_count > 1:
                        tip = _preview_name_range(row.name, row.repeat_count, row.is_basement)
                        name_item.setToolTip(f"连续 {row.repeat_count} 层：{tip}")
                    else:
                        name_item.setToolTip("")

            self.summary_label.setText(
                f"标准层: {len(used_stds)} | 自然层: {nat_count} | "
                f"地下室: {base_count} | 总高度: {total_h:.2f} m"
            )
        finally:
            self._rebuilding = False

    def _next_row_name(self) -> str:
        rows = self._collect_rows()
        used = {r.name for r in rows}
        idx = sum(r.repeat_count for r in rows if not r.is_basement) + 1
        while True:
            cand = f"{idx}F"
            if cand not in used:
                return cand
            idx += 1

    def _on_add_blank_std_floor(self) -> None:
        new_std = max(self._std_floor_labels.keys(), default=0) + 1
        self._std_floor_labels[new_std] = f"空白标准层 {new_std}"
        self._refresh_all_std_combos()
        self._refresh_std_chips()
        new_row = StoryAssemblyRow(
            name=self._next_row_name(),
            std_floor_no=new_std,
            height=3.6,
            repeat_count=1,
            is_basement=False,
            source_story_no=None,
        )
        self._rebuilding = True
        try:
            r = self._append_row_widgets(new_row)
        finally:
            self._rebuilding = False
        self.table.selectRow(r)
        self._recalculate_elevations()

    def _on_add_row(self) -> None:
        rows = self._collect_rows()
        default_std = rows[-1].std_floor_no if rows else min(self._std_floor_labels.keys(), default=1)
        new_row = StoryAssemblyRow(
            name=self._next_row_name(),
            std_floor_no=default_std,
            height=3.6,
            repeat_count=1,
            is_basement=False,
            source_story_no=None,
        )
        self._rebuilding = True
        try:
            r = self._append_row_widgets(new_row)
        finally:
            self._rebuilding = False
        self.table.selectRow(r)
        self._recalculate_elevations()

    def _on_delete_row(self) -> None:
        if self.table.rowCount() <= 1:
            return
        r = self.table.currentRow()
        if r < 0:
            r = self.table.rowCount() - 1
        rows = self._collect_rows()
        rows.pop(r)
        self._populate_rows(rows)
        self.table.selectRow(min(r, len(rows) - 1))
        self._recalculate_elevations()

    def _on_move_up(self) -> None:
        r = self.table.currentRow()
        if r <= 0:
            return
        rows = self._collect_rows()
        rows[r - 1], rows[r] = rows[r], rows[r - 1]
        self._populate_rows(rows)
        self.table.selectRow(r - 1)
        self._recalculate_elevations()

    def _on_move_down(self) -> None:
        r = self.table.currentRow()
        if r < 0 or r >= self.table.rowCount() - 1:
            return
        rows = self._collect_rows()
        rows[r + 1], rows[r] = rows[r], rows[r + 1]
        self._populate_rows(rows)
        self.table.selectRow(r + 1)
        self._recalculate_elevations()

    def _on_reset_rows(self) -> None:
        first_std = min(self._std_floor_labels.keys(), default=1)
        self._populate_rows(
            [
                StoryAssemblyRow(
                    name="1F",
                    std_floor_no=first_std,
                    height=3.6,
                    repeat_count=1,
                    is_basement=False,
                    source_story_no=None,
                )
            ]
        )
        self.table.selectRow(0)
        self._recalculate_elevations()

    def accept(self) -> None:
        if self.table.rowCount() == 0:
            QMessageBox.warning(self, "参数提示", "楼层组装表至少需要保留 1 行。")
            return
        super().accept()

    def result_payload(self) -> tuple[float, list[StoryAssemblyRow], bool]:
        return (
            float(self.base_elevation_spin.value()),
            self._collect_rows(),
            bool(self.include_loads_check.isChecked()),
        )


__all__ = [
    "CopyStoryDialog",
    "CreateStoryDialog",
    "StoryAssemblyDialog",
]
