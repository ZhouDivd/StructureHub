"""P2 engineering panels: hierarchical Model Tree, bidirectional Results Table, and Plan/Elevation
switcher."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel
from structai.usm.naming import area_section_label
from structai.viewer.diagrams import is_steel_member
from structai.viewer.scene import compute_member_utilization
from structai.viewer.state import (
    GOVERNING_CASE_KEY,
    extract_grid_axes,
    extract_story_elevations,
    infer_area_story,
    infer_member_group,
    infer_member_story,
)

_ROLE_ZH: dict[str, str] = {
    "column": "柱 Column",
    "beam": "梁 Beam",
    "brace": "斜撑 Brace",
    "truss": "桁架 Truss",
    "slab": "楼板 Slab",
    "wall": "剪力墙 Wall",
    "membrane": "膜 Membrane",
    "other": "其他 Other",
}

_AREA_ROLES = {"slab", "wall", "membrane"}


class _NumericTableItem(QTableWidgetItem):
    """QTableWidgetItem that sorts numerically by UserRole value when available."""

    def __lt__(self, other: QTableWidgetItem) -> bool:
        a = self.data(Qt.ItemDataRole.UserRole)
        b = other.data(Qt.ItemDataRole.UserRole)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return float(a) < float(b)
        return super().__lt__(other)


class ReplaceSectionDialog(QDialog):
    """Modal dialog for replacing frame member or slab/wall sections from the model tree."""

    def __init__(
        self,
        *,
        entity_kind: str,
        role: str,
        current_section: str,
        group_count: int,
        global_count: int,
        available_sections: list[str],
        default_global: bool = False,
        on_add_section: Callable[[], str | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._entity_kind = entity_kind
        self._on_add_section = on_add_section
        self.setWindowTitle("替换截面 / Replace Section")
        self.setMinimumWidth(380)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        form = QFormLayout()
        form.setSpacing(8)
        role_label = _ROLE_ZH.get(role, role)
        info_text = f"{role_label} · `{current_section or '未指定'}`（当前分组 {group_count} 个）"
        self.info_label = QLabel(info_text, self)
        self.info_label.setWordWrap(True)
        form.addRow("目标分组:", self.info_label)

        sec_row = QHBoxLayout()
        sec_row.setSpacing(6)
        self.section_combo = QComboBox(self)
        self.section_combo.setEditable(True)
        seen: set[str] = set()
        candidates = list(available_sections)
        if entity_kind == "area":
            presets = (
                ["WALL_200", "WALL_250", "WALL_300", "WALL_350", "WALL_400"]
                if role == "wall"
                else ["SLAB_100", "SLAB_120", "SLAB_150", "SLAB_180", "SLAB_200", "SLAB_250"]
            )
            candidates.extend(presets)
        for sec in candidates:
            clean = str(sec).strip()
            if clean and clean not in seen:
                seen.add(clean)
                self.section_combo.addItem(clean)
        if current_section:
            if current_section not in seen:
                self.section_combo.insertItem(0, current_section)
            self.section_combo.setCurrentText(current_section)
        sec_row.addWidget(self.section_combo, 1)

        if entity_kind == "member" and on_add_section is not None:
            self.add_sec_btn = QPushButton("+ 新建", self)
            self.add_sec_btn.setToolTip("打开自定义截面添加对话框")
            self.add_sec_btn.clicked.connect(self._on_add_clicked)
            sec_row.addWidget(self.add_sec_btn)

        form.addRow("目标截面:", sec_row)

        hint_text = (
            "可选择或直接输入板/墙截面（如 SLAB_150、WALL_250 或简写 150mm）"
            if entity_kind == "area"
            else "可选择模型已有截面，或输入国标规格/简写（如 HN800、BM450x1000、BOX600x600x25）"
        )
        hint_label = QLabel(hint_text, self)
        hint_label.setWordWrap(True)
        hint_label.setStyleSheet("color: #94a3b8; font-size: 11px;")
        form.addRow("", hint_label)

        self.global_check = QCheckBox(
            f"同时替换全模型所有 `{current_section}` 构件 (共 {global_count} 个)",
            self,
        )
        show_global = bool(current_section) and global_count > group_count
        self.global_check.setVisible(show_global)
        self.global_check.setChecked(bool(default_global and show_global))
        form.addRow("", self.global_check)

        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _on_add_clicked(self) -> None:
        if self._on_add_section is None:
            return
        created_id = self._on_add_section()
        if created_id:
            if self.section_combo.findText(created_id) < 0:
                self.section_combo.insertItem(0, created_id)
            self.section_combo.setCurrentText(created_id)

    def selected_section(self) -> str:
        return self.section_combo.currentText().strip()

    def apply_globally(self) -> bool:
        return bool(self.global_check.isVisible() and self.global_check.isChecked())


class ModelTreePanel(QWidget):
    """Hierarchical model tree: Story -> Member/Area Role -> Section with visibility & replace."""

    hiddenMembersChanged = Signal(list)
    hiddenAreasChanged = Signal(list)
    isolateMembersRequested = Signal(list)
    selectMembersRequested = Signal(list)
    isolateObjectsRequested = Signal(list, list)
    selectObjectsRequested = Signal(list, list)
    replaceSectionRequested = Signal(str, list, str, str, bool)
    assignLoadRequested = Signal(str, list, list)
    showAllRequested = Signal()
    planViewRequested = Signal(str, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._syncing = False
        self._story_elevations: dict[str, float] = {}
        self._all_member_ids: list[str] = []
        self._all_area_ids: list[str] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("筛选楼层 / 构件类型 / 截面...")
        self.search_edit.textChanged.connect(self._apply_search_filter)
        layout.addWidget(self.search_edit)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        self.expand_btn = QPushButton("展开", self)
        self.collapse_btn = QPushButton("折叠", self)
        self.check_all_btn = QPushButton("全显", self)
        self.replace_sec_btn = QPushButton("换截面", self)
        self.replace_sec_btn.setToolTip("替换当前选中分组（梁/柱/支撑/楼板/剪力墙）的截面规格")
        self.replace_sec_btn.setEnabled(False)
        self.expand_btn.clicked.connect(lambda: self.tree.expandAll())
        self.collapse_btn.clicked.connect(lambda: self.tree.collapseAll())
        self.check_all_btn.clicked.connect(self._on_check_all_clicked)
        self.replace_sec_btn.clicked.connect(self._on_replace_btn_clicked)
        btn_row.addWidget(self.expand_btn)
        btn_row.addWidget(self.collapse_btn)
        btn_row.addWidget(self.check_all_btn)
        btn_row.addWidget(self.replace_sec_btn)
        layout.addLayout(btn_row)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderLabels(["结构分组 (楼层 → 类型 → 截面)", "数量"])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.itemSelectionChanged.connect(self._update_replace_btn_state)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        layout.addWidget(self.tree, stretch=1)

    def sync_from_model(
        self,
        model: UsmModel | None,
        hidden_member_ids: set[str] | None = None,
        hidden_area_ids: set[str] | None = None,
    ) -> None:
        """Rebuild the 3-level hierarchy from ``model`` (members and slab/wall areas)."""
        hidden_m = set(hidden_member_ids or ())
        hidden_a = set(hidden_area_ids or ())
        self._syncing = True
        try:
            self.tree.clear()
            self._story_elevations = {}
            self._all_member_ids = []
            self._all_area_ids = []
            self.replace_sec_btn.setEnabled(False)
            if model is None:
                return

            elevations = extract_story_elevations(model)
            has_stories = bool(elevations)
            self._story_elevations = {name: elev for name, elev in elevations}
            node_map = {n.id: n for n in model.nodes}

            if has_stories:
                self.tree.setHeaderLabels(["结构分组 (楼层 → 类型 → 截面)", "数量"])
                self.search_edit.setPlaceholderText("筛选楼层 / 构件类型 / 截面...")
            else:
                self.tree.setHeaderLabels(["空间分组 (分组 → 类型 → 截面)", "数量"])
                self.search_edit.setPlaceholderText("筛选空间分组 / 构件类型 / 截面...")

            # top_key -> role -> section -> {"members": [...], "areas": [...]}
            grouped: dict[str, dict[str, dict[str, dict[str, list[str]]]]] = {}
            for m in model.members:
                self._all_member_ids.append(m.id)
                top_key = (
                    (infer_member_story(m, node_map, elevations) or "Base/Other")
                    if has_stories
                    else infer_member_group(m)
                )
                role = (m.role or "other").lower()
                sec = m.section_id or "Unassigned"
                bucket = grouped.setdefault(top_key, {}).setdefault(role, {}).setdefault(
                    sec, {"members": [], "areas": []}
                )
                bucket["members"].append(m.id)

            for a in model.areas:
                self._all_area_ids.append(a.id)
                role = (a.type or "slab").lower()
                top_key = (
                    (infer_area_story(a, node_map, elevations) or "Base/Other")
                    if has_stories
                    else _ROLE_ZH.get(role, "面单元 Area")
                )
                sec = area_section_label(a)
                bucket = grouped.setdefault(top_key, {}).setdefault(role, {}).setdefault(
                    sec, {"members": [], "areas": []}
                )
                bucket["areas"].append(a.id)

            if has_stories:
                top_order = [name for name, _ in elevations if name in grouped]
                for extra in grouped:
                    if extra not in top_order:
                        top_order.append(extra)
            else:
                top_order = list(grouped.keys())

            for top_key in top_order:
                role_map = grouped[top_key]
                story_mids: list[str] = []
                story_aids: list[str] = []
                if has_stories:
                    elev = self._story_elevations.get(top_key)
                    top_label = f"{top_key} (Z={elev:.2f}m)" if elev is not None else top_key
                    top_meta: tuple[Any, ...] = ("story", top_key)
                else:
                    top_label = top_key
                    top_meta = ("group", top_key)
                story_item = QTreeWidgetItem(self.tree, [top_label, ""])
                story_item.setFlags(
                    story_item.flags()
                    | Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsAutoTristate
                )
                story_item.setData(0, Qt.ItemDataRole.UserRole + 1, top_meta)

                for role in sorted(role_map.keys()):
                    sec_map = role_map[role]
                    is_area_role = role in _AREA_ROLES
                    role_mids: list[str] = []
                    role_aids: list[str] = []
                    role_item = QTreeWidgetItem(story_item, [_ROLE_ZH.get(role, role), ""])
                    role_item.setFlags(
                        role_item.flags()
                        | Qt.ItemFlag.ItemIsUserCheckable
                        | Qt.ItemFlag.ItemIsAutoTristate
                    )
                    role_item.setData(0, Qt.ItemDataRole.UserRole + 1, ("role", role, is_area_role))

                    for sec in sorted(sec_map.keys()):
                        bucket = sec_map[sec]
                        mids = bucket["members"]
                        aids = bucket["areas"]
                        sec_is_area = bool(aids and not mids) or is_area_role
                        role_mids.extend(mids)
                        role_aids.extend(aids)
                        story_mids.extend(mids)
                        story_aids.extend(aids)
                        sec_item = QTreeWidgetItem(role_item, [sec, str(len(mids) + len(aids))])
                        sec_item.setFlags(sec_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        sec_item.setData(0, Qt.ItemDataRole.UserRole, list(mids))
                        sec_item.setData(
                            0,
                            Qt.ItemDataRole.UserRole + 1,
                            ("section", sec, role, sec_is_area),
                        )
                        sec_item.setData(0, Qt.ItemDataRole.UserRole + 2, list(aids))
                        all_hidden = (bool(mids) or bool(aids)) and (
                            all(mid in hidden_m for mid in mids)
                            and all(aid in hidden_a for aid in aids)
                        )
                        sec_item.setCheckState(
                            0,
                            Qt.CheckState.Unchecked if all_hidden else Qt.CheckState.Checked,
                        )

                    role_item.setText(1, str(len(role_mids) + len(role_aids)))
                    role_item.setData(0, Qt.ItemDataRole.UserRole, list(role_mids))
                    role_item.setData(0, Qt.ItemDataRole.UserRole + 2, list(role_aids))

                story_item.setText(1, str(len(story_mids) + len(story_aids)))
                story_item.setData(0, Qt.ItemDataRole.UserRole, list(story_mids))
                story_item.setData(0, Qt.ItemDataRole.UserRole + 2, list(story_aids))
                story_item.setExpanded(True)
        finally:
            self._syncing = False

    def collect_hidden_member_ids(self) -> list[str]:
        """Collect all member IDs whose leaf section items are unchecked."""
        hidden: list[str] = []
        for i in range(self.tree.topLevelItemCount()):
            story_item = self.tree.topLevelItem(i)
            for j in range(story_item.childCount()):
                role_item = story_item.child(j)
                for k in range(role_item.childCount()):
                    sec_item = role_item.child(k)
                    if sec_item.checkState(0) == Qt.CheckState.Unchecked:
                        mids = sec_item.data(0, Qt.ItemDataRole.UserRole) or []
                        hidden.extend(mids)
        return hidden

    def collect_hidden_area_ids(self) -> list[str]:
        """Collect all area (slab/wall) IDs whose leaf section items are unchecked."""
        hidden: list[str] = []
        for i in range(self.tree.topLevelItemCount()):
            story_item = self.tree.topLevelItem(i)
            for j in range(story_item.childCount()):
                role_item = story_item.child(j)
                for k in range(role_item.childCount()):
                    sec_item = role_item.child(k)
                    if sec_item.checkState(0) == Qt.CheckState.Unchecked:
                        aids = sec_item.data(0, Qt.ItemDataRole.UserRole + 2) or []
                        hidden.extend(aids)
        return hidden

    def collect_global_section_ids(self, entity_kind: str, section_label: str) -> list[str]:
        """Collect all member or area IDs sharing ``section_label`` across every story/group."""
        matched: list[str] = []
        for i in range(self.tree.topLevelItemCount()):
            story_item = self.tree.topLevelItem(i)
            for j in range(story_item.childCount()):
                role_item = story_item.child(j)
                for k in range(role_item.childCount()):
                    sec_item = role_item.child(k)
                    meta = sec_item.data(0, Qt.ItemDataRole.UserRole + 1)
                    if not (isinstance(meta, tuple) and meta[0] == "section" and len(meta) >= 4):
                        continue
                    sec_name, is_area = str(meta[1]), bool(meta[3])
                    item_kind = "area" if is_area else "member"
                    if item_kind == entity_kind and sec_name == section_label:
                        role_data = (
                            Qt.ItemDataRole.UserRole + 2
                            if entity_kind == "area"
                            else Qt.ItemDataRole.UserRole
                        )
                        matched.extend(sec_item.data(0, role_data) or [])
        return matched

    @staticmethod
    def _extract_replace_target(
        item: QTreeWidgetItem | None,
    ) -> tuple[str, list[str], str, str] | None:
        if item is None:
            return None
        meta = item.data(0, Qt.ItemDataRole.UserRole + 1)
        mids = list(item.data(0, Qt.ItemDataRole.UserRole) or [])
        aids = list(item.data(0, Qt.ItemDataRole.UserRole + 2) or [])
        if isinstance(meta, tuple) and meta[0] == "section" and len(meta) >= 4:
            sec_name, role, is_area = str(meta[1]), str(meta[2]), bool(meta[3])
            if is_area and aids:
                return ("area", aids, sec_name, role)
            if not is_area and mids:
                return ("member", mids, sec_name, role)
        elif isinstance(meta, tuple) and meta[0] == "role" and len(meta) >= 3:
            role, is_area = str(meta[1]), bool(meta[2])
            if is_area and aids:
                return ("area", aids, "", role)
            if not is_area and mids:
                return ("member", mids, "", role)
        return None

    def _update_replace_btn_state(self) -> None:
        self.replace_sec_btn.setEnabled(
            self._extract_replace_target(self.tree.currentItem()) is not None
        )

    def _on_replace_btn_clicked(self) -> None:
        self._trigger_replace_for_item(self.tree.currentItem(), default_global=False)

    def _on_item_double_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        meta = item.data(0, Qt.ItemDataRole.UserRole + 1)
        if isinstance(meta, tuple) and meta[0] == "section":
            self._trigger_replace_for_item(item, default_global=False)

    def _trigger_replace_for_item(
        self,
        item: QTreeWidgetItem | None,
        *,
        default_global: bool = False,
    ) -> None:
        target = self._extract_replace_target(item)
        if target is None:
            return
        entity_kind, target_ids, current_section, role = target
        self.replaceSectionRequested.emit(
            entity_kind,
            target_ids,
            current_section,
            role,
            default_global,
        )

    def _on_item_changed(self, _item: QTreeWidgetItem, column: int) -> None:
        if self._syncing or column != 0:
            return
        self.hiddenMembersChanged.emit(self.collect_hidden_member_ids())
        self.hiddenAreasChanged.emit(self.collect_hidden_area_ids())

    def _on_check_all_clicked(self) -> None:
        self._syncing = True
        try:
            for i in range(self.tree.topLevelItemCount()):
                story_item = self.tree.topLevelItem(i)
                for j in range(story_item.childCount()):
                    role_item = story_item.child(j)
                    for k in range(role_item.childCount()):
                        role_item.child(k).setCheckState(0, Qt.CheckState.Checked)
        finally:
            self._syncing = False
        self.showAllRequested.emit()

    def _on_context_menu(self, pos: Any) -> None:
        item = self.tree.itemAt(pos)
        if item is None:
            return
        mids = list(item.data(0, Qt.ItemDataRole.UserRole) or [])
        aids = list(item.data(0, Qt.ItemDataRole.UserRole + 2) or [])
        meta = item.data(0, Qt.ItemDataRole.UserRole + 1)
        has_objs = bool(mids or aids)

        menu = QMenu(self)
        act_select = QAction("选中此分组 / Select Group", menu)
        act_select.setEnabled(has_objs)
        act_select.triggered.connect(lambda: self.selectObjectsRequested.emit(mids, aids))
        menu.addAction(act_select)

        act_isolate = QAction("隔离此分组 / Isolate", menu)
        act_isolate.setEnabled(has_objs)
        act_isolate.triggered.connect(lambda: self.isolateObjectsRequested.emit(mids, aids))
        menu.addAction(act_isolate)

        act_hide = QAction("隐藏此分组 / Hide", menu)
        act_hide.triggered.connect(lambda: item.setCheckState(0, Qt.CheckState.Unchecked))
        menu.addAction(act_hide)

        act_show = QAction("显示全部 / Show All", menu)
        act_show.triggered.connect(self._on_check_all_clicked)
        menu.addAction(act_show)

        replace_target = self._extract_replace_target(item)
        item_role = ""
        if isinstance(meta, tuple):
            if meta[0] == "role" and len(meta) >= 2:
                item_role = str(meta[1]).lower()
            elif meta[0] == "section" and len(meta) >= 3:
                item_role = str(meta[2]).lower()

        if has_objs:
            menu.addSeparator()
            act_assign_load = QAction("对此组施加荷载...", menu)
            if aids and (not mids or item_role in _AREA_ROLES):
                act_assign_load.triggered.connect(
                    lambda: self.assignLoadRequested.emit("area", [], list(aids))
                )
            elif mids:
                act_assign_load.triggered.connect(
                    lambda: self.assignLoadRequested.emit("member", list(mids), [])
                )
            menu.addAction(act_assign_load)

        if replace_target is not None:
            if not has_objs:
                menu.addSeparator()
            act_rep_local = QAction("替换此分组截面...", menu)
            act_rep_local.triggered.connect(
                lambda: self._trigger_replace_for_item(item, default_global=False)
            )
            menu.addAction(act_rep_local)

            if isinstance(meta, tuple) and meta[0] == "section" and replace_target[2]:
                act_rep_global = QAction(f"全模型替换 `{replace_target[2]}`...", menu)
                act_rep_global.triggered.connect(
                    lambda: self._trigger_replace_for_item(item, default_global=True)
                )
                menu.addAction(act_rep_global)

        if isinstance(meta, tuple) and meta[0] == "story" and meta[1] in self._story_elevations:
            story_name = str(meta[1])
            z_elev = float(self._story_elevations[story_name])
            menu.addSeparator()
            act_plan = QAction(f"切到 {story_name} 平面图", menu)
            act_plan.triggered.connect(lambda: self.planViewRequested.emit(story_name, z_elev))
            menu.addAction(act_plan)

        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _apply_search_filter(self, text: str) -> None:
        query = text.strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            story_item = self.tree.topLevelItem(i)
            story_match = not query or query in story_item.text(0).lower()
            story_visible = False
            for j in range(story_item.childCount()):
                role_item = story_item.child(j)
                role_match = story_match or query in role_item.text(0).lower()
                role_visible = False
                for k in range(role_item.childCount()):
                    sec_item = role_item.child(k)
                    sec_match = role_match or query in sec_item.text(0).lower()
                    sec_item.setHidden(not sec_match)
                    if sec_match:
                        role_visible = True
                role_item.setHidden(not role_visible)
                if role_visible:
                    story_visible = True
            story_item.setHidden(not story_visible)


class ResultsTablePanel(QWidget):
    """Bottom dock table of member results with bidirectional 3D pick linkage."""

    memberSelected = Signal(str)
    membersSelected = Signal(list)

    _HEADERS = (
        "构件 ID",
        "角色",
        "楼层",
        "截面",
        "P (kN)",
        "V2 (kN)",
        "M3 (kN·m)",
        "最大位移 (mm)",
        "应力比 D/C",
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._syncing_selection = False
        self._member_to_row: dict[str, int] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.case_label = QLabel("工况: -", self)
        top.addWidget(self.case_label)
        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("搜索构件 ID / 截面 / 楼层...")
        self.search_edit.setMaximumWidth(260)
        self.search_edit.textChanged.connect(self._apply_row_filter)
        top.addWidget(self.search_edit)
        top.addStretch(1)
        self.count_label = QLabel("0 条记录", self)
        top.addWidget(self.count_label)
        layout.addLayout(top)

        self.table = QTableWidget(0, len(self._HEADERS), self)
        self.table.setHorizontalHeaderLabels(list(self._HEADERS))
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self.table, stretch=1)

    def populate(self, model: UsmModel | None, case_name: str = "") -> None:
        """Populate table rows for ``model`` under ``case_name``."""
        self._syncing_selection = True
        was_sorting = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        try:
            self.table.setRowCount(0)
            self._member_to_row.clear()
            self.case_label.setText(
                "工况: 最不利组合包络 (Governing)"
                if case_name == GOVERNING_CASE_KEY
                else f"工况: {case_name or '-'}"
            )
            if model is None:
                self.count_label.setText("0 条记录")
                return

            elevations = extract_story_elevations(model)
            has_stories = bool(elevations)
            self.table.setHorizontalHeaderItem(2, QTableWidgetItem("楼层" if has_stories else "分组"))
            self.search_edit.setPlaceholderText(
                "搜索构件 ID / 截面 / 楼层..." if has_stories else "搜索构件 ID / 截面 / 分组..."
            )
            node_map = {n.id: n for n in model.nodes}
            section_map = {s.id: s for s in model.sections}
            material_map = {m.id: m for m in model.materials}

            is_governing = case_name == GOVERNING_CASE_KEY
            if is_governing and model.results is not None:
                combo_pool = [c.id for c in model.combinations if c.id in model.results.member_forces]
                pool = combo_pool or list(model.results.member_forces.keys())
                forces_map: dict[str, Any] = {}
                disp_map: dict[str, Any] = {}
                for mem in model.members:
                    best_f = None
                    best_m3 = -1.0
                    for cname in pool:
                        cand_f = model.results.member_forces.get(cname, {}).get(mem.id)
                        if cand_f is not None and cand_f.m3:
                            pk = max(abs(float(v)) for v in cand_f.m3)
                            if pk > best_m3:
                                best_m3 = pk
                                best_f = cand_f
                    if best_f is not None:
                        forces_map[mem.id] = best_f
                for nid in node_map:
                    best_d = None
                    best_mag = -1.0
                    for cname in pool:
                        cand_d = model.results.node_displacements.get(cname, {}).get(nid)
                        if cand_d is not None:
                            mag = cand_d.u1**2 + cand_d.u2**2 + cand_d.u3**2
                            if mag > best_mag:
                                best_mag = mag
                                best_d = cand_d
                    if best_d is not None:
                        disp_map[nid] = best_d
            else:
                forces_map = (
                    model.results.member_forces.get(case_name, {})
                    if model.results is not None and case_name
                    else {}
                )
                disp_map = (
                    model.results.node_displacements.get(case_name, {})
                    if model.results is not None and case_name
                    else {}
                )

            self.table.setRowCount(len(model.members))
            for row_idx, mem in enumerate(model.members):
                story_or_group = (
                    (infer_member_story(mem, node_map, elevations) or "-")
                    if has_stories
                    else infer_member_group(mem)
                )
                f = forces_map.get(mem.id)
                p_max = max((abs(v) for v in f.p), default=0.0) if f is not None else 0.0
                v2_max = max((abs(v) for v in f.v2), default=0.0) if f is not None else 0.0
                m3_max = max((abs(v) for v in f.m3), default=0.0) if f is not None else 0.0

                disp_mm = 0.0
                for nid in (mem.i_node, mem.j_node):
                    d = disp_map.get(nid)
                    if d is not None:
                        mag = math.sqrt(d.u1 * d.u1 + d.u2 * d.u2 + d.u3 * d.u3) * 1000.0
                        disp_mm = max(disp_mm, mag)

                steel = is_steel_member(mem, section_map, material_map)
                dc = (
                    compute_member_utilization(
                        model,
                        mem,
                        case_name,
                        section_map=section_map,
                        material_map=material_map,
                    )
                    if steel
                    else -1.0
                )

                id_item = QTableWidgetItem(mem.id)
                id_item.setData(Qt.ItemDataRole.UserRole, mem.id)
                self.table.setItem(row_idx, 0, id_item)
                self.table.setItem(row_idx, 1, QTableWidgetItem(mem.role))
                self.table.setItem(row_idx, 2, QTableWidgetItem(story_or_group))
                self.table.setItem(row_idx, 3, QTableWidgetItem(mem.section_id))

                for col, val, fmt in (
                    (4, p_max, f"{p_max:.2f}"),
                    (5, v2_max, f"{v2_max:.2f}"),
                    (6, m3_max, f"{m3_max:.2f}"),
                    (7, disp_mm, f"{disp_mm:.2f}"),
                    (8, dc, f"{dc:.3f}" if steel else "-"),
                ):
                    num_item = _NumericTableItem(fmt)
                    num_item.setData(Qt.ItemDataRole.UserRole, float(val))
                    if col == 8 and not steel:
                        num_item.setToolTip("混凝土构件不验算钢结构应力比")
                    num_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self.table.setItem(row_idx, col, num_item)

            self.count_label.setText(f"{len(model.members)} 条记录")
        finally:
            self.table.setSortingEnabled(was_sorting)
            self._rebuild_index()
            self._syncing_selection = False
            if self.search_edit.text().strip():
                self._apply_row_filter(self.search_edit.text())

    def _rebuild_index(self) -> None:
        self._member_to_row.clear()
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item is not None:
                mid = str(item.data(Qt.ItemDataRole.UserRole) or item.text())
                self._member_to_row[mid] = r

    def select_member(self, member_id: str) -> bool:
        """Select and scroll to ``member_id`` without emitting selection signals."""
        return self.select_members([member_id] if member_id else []) > 0

    def select_members(self, member_ids: list[str]) -> int:
        """Select all rows matching ``member_ids`` without emitting selection signals."""
        self._rebuild_index()
        rows = [self._member_to_row[mid] for mid in member_ids if mid in self._member_to_row]
        self._syncing_selection = True
        try:
            self.table.clearSelection()
            if not rows:
                return 0
            sel_model = self.table.selectionModel()
            from PySide6.QtCore import QItemSelectionModel

            for r in rows:
                self.table.setRowHidden(r, False)
                idx = self.table.model().index(r, 0)
                sel_model.select(
                    idx,
                    QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
                )
            item = self.table.item(rows[-1], 0)
            if item is not None:
                self.table.scrollToItem(item, QTableWidget.ScrollHint.PositionAtCenter)
        finally:
            self._syncing_selection = False
        return len(rows)

    def _on_selection_changed(self) -> None:
        if self._syncing_selection:
            return
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        mids: list[str] = []
        for r in rows:
            item = self.table.item(r.row(), 0)
            if item is not None:
                mid = str(item.data(Qt.ItemDataRole.UserRole) or item.text())
                if mid:
                    mids.append(mid)
        if not mids:
            return
        if len(mids) == 1:
            self.memberSelected.emit(mids[0])
        self.membersSelected.emit(mids)

    def _apply_row_filter(self, text: str) -> None:
        query = text.strip().lower()
        visible = 0
        for r in range(self.table.rowCount()):
            if not query:
                self.table.setRowHidden(r, False)
                visible += 1
                continue
            row_text = " ".join(
                (self.table.item(r, c).text().lower() if self.table.item(r, c) else "")
                for c in range(4)
            )
            matched = query in row_text
            self.table.setRowHidden(r, not matched)
            if matched:
                visible += 1
        self.count_label.setText(f"{visible} / {self.table.rowCount()} 条记录")


class PlanElevationPanel(QGroupBox):
    """One-click story Plan (XY) and grid-axis Elevation (XZ/YZ) switcher."""

    planRequested = Signal(str, float, float)
    elevationRequested = Signal(str, float, float)
    reset3dRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("平面 / 立面视图 (Plan & Elev)", parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 12, 8, 8)
        root.setSpacing(6)

        self.story_combo = QComboBox(self)
        self.story_combo.setMinimumWidth(0)
        self.story_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.story_combo.setMinimumContentsLength(6)
        self.plan_combo = self.story_combo

        self.axis_combo = QComboBox(self)
        self.axis_combo.setMinimumWidth(0)
        self.axis_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.axis_combo.setMinimumContentsLength(6)
        self.elev_combo = self.axis_combo

        self.tol_spin = QDoubleSpinBox(self)
        self.tol_spin.setMinimumWidth(0)
        self.tol_spin.setRange(0.05, 50.0)
        self.tol_spin.setDecimals(2)
        self.tol_spin.setSingleStep(0.25)
        self.tol_spin.setValue(0.50)
        self.tol_spin.setSuffix(" m")

        self.story_label: QLabel | None = None
        for key, label_text, field_widget in (
            ("story", "楼层", self.story_combo),
            ("axis", "轴线", self.axis_combo),
            ("tol", "容差", self.tol_spin),
        ):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            lbl = QLabel(label_text, self)
            lbl.setMinimumWidth(34)
            if key == "story":
                self.story_label = lbl
            row.addWidget(lbl)
            row.addWidget(field_widget, stretch=1)
            root.addLayout(row)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 2, 0, 0)
        btn_row.setSpacing(4)

        self.plan_btn = QPushButton("切平面", self)
        self.elev_btn = QPushButton("切立面", self)
        self.reset_btn = QPushButton("恢复3D", self)
        self.reset_3d_btn = self.reset_btn

        for btn in (self.plan_btn, self.elev_btn, self.reset_btn):
            btn.setMinimumWidth(0)
            btn.setStyleSheet("QPushButton { padding: 4px 6px; }")
            btn_row.addWidget(btn, stretch=1)

        self.plan_btn.clicked.connect(self._on_plan_clicked)
        self.elev_btn.clicked.connect(self._on_elev_clicked)
        self.reset_btn.clicked.connect(self.reset3dRequested.emit)
        root.addLayout(btn_row)

    def sync_from_model(self, model: UsmModel | None) -> None:
        self.story_combo.clear()
        self.axis_combo.clear()
        if model is None:
            if self.story_label is not None:
                self.story_label.setText("楼层")
            self.plan_btn.setText("切平面")
            return

        elevations = extract_story_elevations(model)
        if elevations:
            if self.story_label is not None:
                self.story_label.setText("楼层")
            self.plan_btn.setText("切平面")
            for name, elev in elevations:
                self.story_combo.addItem(f"{name} (Z={elev:.2f}m)", (name, float(elev)))
        else:
            if self.story_label is not None:
                self.story_label.setText("标高")
            self.plan_btn.setText("切标高")
            zs = [float(n.xyz[2]) for n in model.nodes]
            if zs:
                z_min = min(zs)
                z_max = max(zs)
                if z_max - z_min <= 0.05:
                    self.story_combo.addItem(f"Z={z_min:.2f}m (全高)", ("Z_cut", z_min))
                else:
                    z_mid = 0.5 * (z_min + z_max)
                    self.story_combo.addItem(f"底面 (Z={z_min:.2f}m)", ("Z_min", z_min))
                    self.story_combo.addItem(f"中面 (Z={z_mid:.2f}m)", ("Z_mid", z_mid))
                    self.story_combo.addItem(f"顶面 (Z={z_max:.2f}m)", ("Z_max", z_max))

        xs, ys = extract_grid_axes(model)
        for idx, x in enumerate(xs, start=1):
            self.axis_combo.addItem(f"X{idx}: X={x:.2f}m", ("X", float(x)))
        for idx, y in enumerate(ys, start=1):
            self.axis_combo.addItem(f"Y{idx}: Y={y:.2f}m", ("Y", float(y)))

    def _on_plan_clicked(self) -> None:
        data = self.story_combo.currentData()
        if isinstance(data, tuple) and len(data) == 2:
            self.planRequested.emit(str(data[0]), float(data[1]), float(self.tol_spin.value()))

    def _on_elev_clicked(self) -> None:
        data = self.axis_combo.currentData()
        if isinstance(data, tuple) and len(data) == 2:
            self.elevationRequested.emit(str(data[0]), float(data[1]), float(self.tol_spin.value()))


__all__ = [
    "ModelTreePanel",
    "PlanElevationPanel",
    "ReplaceSectionDialog",
    "ResultsTablePanel",
]
