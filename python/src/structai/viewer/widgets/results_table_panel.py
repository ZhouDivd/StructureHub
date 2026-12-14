"""Bottom dock Results Table panel with bidirectional 3D pick linkage."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel
from structai.viewer.diagrams import is_steel_member, resolve_case_member_forces
from structai.viewer.scene import compute_member_utilization
from structai.viewer.state import (
    GOVERNING_CASE_KEY,
    extract_story_elevations,
    infer_member_group,
    infer_member_story,
)


class _NumericTableItem(QTableWidgetItem):
    """QTableWidgetItem that sorts numerically by UserRole value when available."""

    def __lt__(self, other: QTableWidgetItem) -> bool:
        a = self.data(Qt.ItemDataRole.UserRole)
        b = other.data(Qt.ItemDataRole.UserRole)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return float(a) < float(b)
        return super().__lt__(other)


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
                forces_map = resolve_case_member_forces(model, GOVERNING_CASE_KEY)
                combo_pool = [
                    c.id
                    for c in model.combinations
                    if c.id in model.results.node_displacements
                ]
                pool = combo_pool or list(model.results.node_displacements.keys())
                disp_map: dict[str, Any] = {}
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
                    resolve_case_member_forces(model, case_name)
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


__all__ = ["ResultsTablePanel", "_NumericTableItem"]
