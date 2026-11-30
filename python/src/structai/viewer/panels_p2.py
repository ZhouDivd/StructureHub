"""P2 engineering panels: hierarchical Model Tree, bidirectional Results Table, and Plan/Elevation switcher."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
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
from structai.viewer.scene import compute_member_utilization
from structai.viewer.state import (
    GOVERNING_CASE_KEY,
    extract_grid_axes,
    extract_story_elevations,
    infer_member_group,
    infer_member_story,
)

_ROLE_ZH: dict[str, str] = {
    "column": "柱 Column",
    "beam": "梁 Beam",
    "brace": "斜撑 Brace",
    "truss": "桁架 Truss",
    "other": "其他 Other",
}


class _NumericTableItem(QTableWidgetItem):
    """QTableWidgetItem that sorts numerically by UserRole value when available."""

    def __lt__(self, other: QTableWidgetItem) -> bool:
        a = self.data(Qt.ItemDataRole.UserRole)
        b = other.data(Qt.ItemDataRole.UserRole)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return float(a) < float(b)
        return super().__lt__(other)


class ModelTreePanel(QWidget):
    """Hierarchical model tree: Story -> Member Role -> Section with visibility checkboxes & context menu."""

    hiddenMembersChanged = Signal(list)
    isolateMembersRequested = Signal(list)
    selectMembersRequested = Signal(list)
    showAllRequested = Signal()
    planViewRequested = Signal(str, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._syncing = False
        self._story_elevations: dict[str, float] = {}
        self._all_member_ids: list[str] = []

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
        self.expand_btn.clicked.connect(lambda: self.tree.expandAll())
        self.collapse_btn.clicked.connect(lambda: self.tree.collapseAll())
        self.check_all_btn.clicked.connect(self._on_check_all_clicked)
        btn_row.addWidget(self.expand_btn)
        btn_row.addWidget(self.collapse_btn)
        btn_row.addWidget(self.check_all_btn)
        layout.addLayout(btn_row)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderLabels(["结构分组 (楼层 → 类型 → 截面)", "数量"])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        self.tree.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.tree, stretch=1)

    def sync_from_model(
        self,
        model: UsmModel | None,
        hidden_member_ids: set[str] | None = None,
    ) -> None:
        """Rebuild the 3-level hierarchy from ``model``."""
        hidden = set(hidden_member_ids or ())
        self._syncing = True
        try:
            self.tree.clear()
            self._story_elevations = {}
            self._all_member_ids = []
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

            # top_key (story or spatial group) -> role -> section -> list[member_id]
            grouped: dict[str, dict[str, dict[str, list[str]]]] = {}
            for m in model.members:
                self._all_member_ids.append(m.id)
                top_key = (
                    (infer_member_story(m, node_map, elevations) or "Base/Other")
                    if has_stories
                    else infer_member_group(m)
                )
                role = (m.role or "other").lower()
                sec = m.section_id or "Unassigned"
                grouped.setdefault(top_key, {}).setdefault(role, {}).setdefault(sec, []).append(m.id)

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
                if has_stories:
                    elev = self._story_elevations.get(top_key)
                    top_label = f"{top_key} (Z={elev:.2f}m)" if elev is not None else top_key
                    top_meta = ("story", top_key)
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
                    role_mids: list[str] = []
                    role_item = QTreeWidgetItem(story_item, [_ROLE_ZH.get(role, role), ""])
                    role_item.setFlags(
                        role_item.flags()
                        | Qt.ItemFlag.ItemIsUserCheckable
                        | Qt.ItemFlag.ItemIsAutoTristate
                    )
                    role_item.setData(0, Qt.ItemDataRole.UserRole + 1, ("role", role))

                    for sec in sorted(sec_map.keys()):
                        mids = sec_map[sec]
                        role_mids.extend(mids)
                        story_mids.extend(mids)
                        sec_item = QTreeWidgetItem(role_item, [sec, str(len(mids))])
                        sec_item.setFlags(sec_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        sec_item.setData(0, Qt.ItemDataRole.UserRole, list(mids))
                        sec_item.setData(0, Qt.ItemDataRole.UserRole + 1, ("section", sec))
                        all_hidden = all(mid in hidden for mid in mids)
                        sec_item.setCheckState(
                            0,
                            Qt.CheckState.Unchecked if all_hidden else Qt.CheckState.Checked,
                        )

                    role_item.setText(1, str(len(role_mids)))
                    role_item.setData(0, Qt.ItemDataRole.UserRole, list(role_mids))

                story_item.setText(1, str(len(story_mids)))
                story_item.setData(0, Qt.ItemDataRole.UserRole, list(story_mids))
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

    def _on_item_changed(self, _item: QTreeWidgetItem, column: int) -> None:
        if self._syncing or column != 0:
            return
        self.hiddenMembersChanged.emit(self.collect_hidden_member_ids())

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
        meta = item.data(0, Qt.ItemDataRole.UserRole + 1)

        menu = QMenu(self)
        act_select = QAction("选中此分组 / Select Group", menu)
        act_select.setEnabled(bool(mids))
        act_select.triggered.connect(lambda: self.selectMembersRequested.emit(mids))
        menu.addAction(act_select)

        act_isolate = QAction("隔离此分组 / Isolate", menu)
        act_isolate.setEnabled(bool(mids))
        act_isolate.triggered.connect(lambda: self.isolateMembersRequested.emit(mids))
        menu.addAction(act_isolate)

        act_hide = QAction("隐藏此分组 / Hide", menu)
        act_hide.triggered.connect(lambda: item.setCheckState(0, Qt.CheckState.Unchecked))
        menu.addAction(act_hide)

        act_show = QAction("显示全部 / Show All", menu)
        act_show.triggered.connect(self._on_check_all_clicked)
        menu.addAction(act_show)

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

                dc = compute_member_utilization(
                    model,
                    mem,
                    case_name,
                    section_map=section_map,
                    material_map=material_map,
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
                    (8, dc, f"{dc:.3f}"),
                ):
                    num_item = _NumericTableItem(fmt)
                    num_item.setData(Qt.ItemDataRole.UserRole, float(val))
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


__all__ = ["ModelTreePanel", "PlanElevationPanel", "ResultsTablePanel"]
