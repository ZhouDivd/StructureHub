"""ParaView/PrePoMax-style top-level engineering pipeline tree and model overview card."""

from __future__ import annotations

import math

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel

_PIPELINE_STAGES: tuple[tuple[str, str, str], ...] = (
    ("global_model", "整体结构模型", "未加载"),
    ("etabs_results", "ETABS 分析结果", "未求解"),
    ("plan_cut", "剖切视图", "全模型 3D"),
    ("abaqus_vtu", "Abaqus 节点 VTU", "未加载"),
    ("code_check", "GB 规范校核", "未运行"),
)

_OVERVIEW_METRICS: tuple[tuple[str, str], ...] = (
    ("nodes", "节点"),
    ("members", "构件"),
    ("areas", "板壳"),
    ("max_disp", "最大位移"),
    ("cases", "工况"),
    ("modal_t1", "一阶周期"),
)


class PipelineTreePanel(QWidget):
    """Compact engineering pipeline navigator and 6-metric model overview card."""

    pipelineActivated = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PipelineTreePanel")
        self._stage_items: dict[str, QTreeWidgetItem] = {}
        self._active_stage: str = "global_model"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self.tree = QTreeWidget(self)
        self.tree.setObjectName("PipelineTree")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(4)
        self.tree.setAlternatingRowColors(False)
        self.tree.setUniformRowHeights(True)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)

        for key, title, default_status in _PIPELINE_STAGES:
            item = QTreeWidgetItem(self.tree, [title, default_status])
            item.setData(0, Qt.ItemDataRole.UserRole, key)
            item.setData(0, Qt.ItemDataRole.UserRole + 1, None)
            item.setSizeHint(0, QSize(0, 26))
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item.setForeground(1, Qt.GlobalColor.darkGray)
            self._stage_items[key] = item

        self.tree.setFixedHeight(len(_PIPELINE_STAGES) * 26 + 8)
        self.tree.itemClicked.connect(self._on_item_activated)
        self.tree.itemDoubleClicked.connect(self._on_item_activated)
        layout.addWidget(self.tree)

        overview_box = QGroupBox("模型概览", self)
        overview_box.setObjectName("ModelOverviewCard")
        self.overview_box = overview_box
        grid = QGridLayout(overview_box)
        grid.setContentsMargins(8, 12, 8, 8)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)

        self.summary_labels: dict[str, QLabel] = {}
        for idx, (metric_key, label_text) in enumerate(_OVERVIEW_METRICS):
            cell = QFrame(overview_box)
            cell_layout = QHBoxLayout(cell)
            cell_layout.setContentsMargins(0, 0, 0, 0)
            cell_layout.setSpacing(4)

            key_lbl = QLabel(label_text, cell)
            key_lbl.setStyleSheet("color: #94a3b8; font-weight: 400;")
            val_lbl = QLabel("-", cell)
            val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            val_lbl.setStyleSheet("font-weight: 600;")

            cell_layout.addWidget(key_lbl)
            cell_layout.addWidget(val_lbl, stretch=1)
            self.summary_labels[metric_key] = val_lbl
            grid.addWidget(cell, idx // 2, idx % 2)

        layout.addWidget(overview_box)
        overview_box.hide()
        self.set_active_stage("global_model")

    def sync_from_model(
        self,
        model: UsmModel | None,
        *,
        vtu_name: str = "",
        slice_label: str = "",
        code_summary: str = "",
    ) -> None:
        """Refresh pipeline node summaries and overview metrics from ``model``."""
        if model is None:
            self._set_stage_status("global_model", "未加载")
            self._set_stage_status("etabs_results", "未求解")
            for lbl in self.summary_labels.values():
                lbl.setText("-")
        else:
            n_nodes = len(model.nodes)
            n_members = len(model.members)
            n_areas = len(model.areas)
            self._set_stage_status(
                "global_model",
                f"{n_nodes}节点 · {n_members}构件",
                payload={"nodes": n_nodes, "members": n_members, "areas": n_areas},
            )
            self.summary_labels["nodes"].setText(str(n_nodes))
            self.summary_labels["members"].setText(str(n_members))
            self.summary_labels["areas"].setText(str(n_areas))

            results = model.results
            if results is None:
                self._set_stage_status("etabs_results", "未求解")
                self.summary_labels["max_disp"].setText("-")
                self.summary_labels["cases"].setText("0")
                self.summary_labels["modal_t1"].setText("-")
            else:
                case_names = (
                    set(results.node_displacements)
                    | set(results.member_forces)
                    | set(results.story_drifts)
                    | set(results.base_reactions)
                )
                n_cases = len(case_names)
                max_disp_mm = self._compute_max_disp_mm(results)
                t1_s = min((m.period_s for m in results.modal), default=None)

                disp_text = f"{max_disp_mm:.2f} mm" if max_disp_mm is not None else "-"
                t1_text = f"{t1_s:.3f} s" if t1_s is not None else "-"
                stage_text = (
                    f"{n_cases}工况 · {max_disp_mm:.1f}mm"
                    if n_cases and max_disp_mm is not None
                    else (f"{n_cases}工况" if n_cases else "已求解")
                )
                self._set_stage_status(
                    "etabs_results",
                    stage_text,
                    payload={"cases": n_cases, "max_disp_mm": max_disp_mm},
                )
                self.summary_labels["max_disp"].setText(disp_text)
                self.summary_labels["cases"].setText(str(n_cases))
                self.summary_labels["modal_t1"].setText(t1_text)

        self.set_slice_status(slice_label)
        self.set_vtu_status(vtu_name)
        self.set_code_status(code_summary)

    def set_active_stage(self, node_key: str) -> None:
        """Highlight ``node_key`` as the active pipeline stage without emitting signals."""
        self._active_stage = node_key
        for key, item in self._stage_items.items():
            is_active = key == node_key
            font = item.font(0)
            font.setBold(is_active)
            item.setFont(0, font)
            if is_active:
                self.tree.setCurrentItem(item)

    def set_vtu_status(self, vtu_name: str) -> None:
        """Update the Abaqus VTU stage subtitle."""
        clean = vtu_name.strip()
        self._set_stage_status("abaqus_vtu", clean or "未加载", payload=clean or None)

    def set_slice_status(self, slice_label: str) -> None:
        """Update the plan/elevation slice stage subtitle."""
        clean = slice_label.strip()
        self._set_stage_status("plan_cut", clean or "全模型 3D", payload=clean or None)

    def set_code_status(self, summary: str) -> None:
        """Update the GB code-check stage subtitle."""
        clean = summary.strip()
        self._set_stage_status("code_check", clean or "未运行", payload=clean or None)

    def _set_stage_status(self, node_key: str, text: str, payload: object = None) -> None:
        item = self._stage_items.get(node_key)
        if item is None:
            return
        display = text if len(text) <= 14 else f"{text[:12]}…"
        item.setText(1, display)
        item.setToolTip(0, f"{item.text(0)}：{text}")
        item.setToolTip(1, text)
        item.setData(0, Qt.ItemDataRole.UserRole + 1, payload)

    def _on_item_activated(self, item: QTreeWidgetItem, _column: int) -> None:
        node_key = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(node_key, str) and node_key:
            self.set_active_stage(node_key)
            self.pipelineActivated.emit(node_key)

    @staticmethod
    def _compute_max_disp_mm(results: object) -> float | None:
        node_disps = getattr(results, "node_displacements", None) or {}
        max_mm: float | None = None
        for disp_map in node_disps.values():
            for d in disp_map.values():
                mag = math.sqrt(d.u1 * d.u1 + d.u2 * d.u2 + d.u3 * d.u3) * 1000.0
                if max_mm is None or mag > max_mm:
                    max_mm = mag
        return max_mm


__all__ = ["PipelineTreePanel"]
