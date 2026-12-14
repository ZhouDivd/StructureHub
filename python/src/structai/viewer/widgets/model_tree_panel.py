"""Hierarchical Model Tree panel: Story -> Member/Area Role -> Section."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMenu,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel
from structai.usm.naming import area_section_label
from structai.viewer.state import (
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


__all__ = ["ModelTreePanel", "_AREA_ROLES", "_ROLE_ZH"]
