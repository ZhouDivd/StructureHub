"""In-place member internal force diagram & station values dialog (ETABS-style right-click / double-click)."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from structai.usm import Member, UsmModel
from structai.viewer.diagrams import compute_member_utilization, is_steel_member
from structai.viewer.state import available_cases


class MemberForceDialog(QDialog):
    """Modal/non-modal engineering dialog plotting P, V2/V3, M3/M2 along a member's length."""

    def __init__(
        self,
        model: UsmModel,
        member_id: str,
        case_name: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._model = model
        self._member_id = member_id
        self._member: Member | None = next((m for m in model.members if m.id == member_id), None)
        self.setWindowTitle(f"构件原位内力图与数值 - {member_id}")
        self.resize(860, 640)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # Header bar: member info + case selector
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self.info_label = QLabel("", self)
        self.info_label.setStyleSheet("font-weight: 600;")
        hdr.addWidget(self.info_label, stretch=1)

        hdr.addWidget(QLabel("工况:", self))
        self.case_combo = QComboBox(self)
        cases = available_cases(model)
        for c in cases:
            self.case_combo.addItem(c, c)
        if case_name:
            idx = self.case_combo.findData(case_name)
            if idx >= 0:
                self.case_combo.setCurrentIndex(idx)
        self.case_combo.currentIndexChanged.connect(self._refresh)
        hdr.addWidget(self.case_combo)

        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.close)
        hdr.addWidget(close_btn)
        root.addLayout(hdr)

        # Matplotlib canvas (configure CJK font so Chinese axis labels never render as boxes)
        import matplotlib
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from matplotlib.figure import Figure

        matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
        matplotlib.rcParams["axes.unicode_minus"] = False

        self.figure = Figure(figsize=(8.0, 4.4), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.figure)
        root.addWidget(self.canvas, stretch=3)

        # Station values table
        self.table = QTableWidget(0, 7, self)
        self.table.setHorizontalHeaderLabels(
            [
                "位置 x (m)",
                "轴力 P (kN)",
                "剪力 V2 (kN)",
                "剪力 V3 (kN)",
                "扭矩 T (kN·m)",
                "弯矩 M2 (kN·m)",
                "弯矩 M3 (kN·m)",
            ]
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table, stretch=2)

        self._refresh()

    def _member_length(self) -> float:
        if self._member is None:
            return 0.0
        nmap = {n.id: n for n in self._model.nodes}
        ni = nmap.get(self._member.i_node)
        nj = nmap.get(self._member.j_node)
        if ni is None or nj is None:
            return 0.0
        return float(
            math.sqrt(
                (nj.xyz[0] - ni.xyz[0]) ** 2
                + (nj.xyz[1] - ni.xyz[1]) ** 2
                + (nj.xyz[2] - ni.xyz[2]) ** 2
            )
        )

    def _refresh(self) -> None:
        case_name = str(self.case_combo.currentData() or "")
        length_m = self._member_length()
        sec_id = self._member.section_id if self._member is not None else "-"
        role = self._member.role if self._member is not None else "-"

        dc_str = "-"
        if self._member is not None:
            sec_map = {s.id: s for s in self._model.sections}
            mat_map = {m.id: m for m in self._model.materials}
            if not is_steel_member(self._member, sec_map, mat_map):
                dc_str = "不适用 (混凝土构件)"
            elif case_name:
                dc = compute_member_utilization(
                    self._model, self._member, case_name, section_map=sec_map, material_map=mat_map
                )
                dc_str = f"{dc:.3f}"
        self.info_label.setText(
            f"构件: {self._member_id} | 角色: {role} | 截面: {sec_id} | "
            f"长度: {length_m:.3f} m | 应力比 D/C: {dc_str}"
        )

        mforce = (
            self._model.results.member_forces.get(case_name, {}).get(self._member_id)
            if (self._model.results is not None and case_name)
            else None
        )

        self.figure.clear()
        if mforce is None or not mforce.stations:
            ax = self.figure.add_subplot(111)
            ax.text(
                0.5,
                0.5,
                f"当前工况 '{case_name or '-'}' 无该杆件内力结果",
                ha="center",
                va="center",
                fontsize=12,
            )
            ax.axis("off")
            self.canvas.draw()
            self.table.setRowCount(0)
            return

        xs = np.asarray(mforce.stations, dtype=float)
        if length_m > 1e-6 and float(np.max(xs)) <= 1.001 and length_m > 1.5:
            xs = xs * length_m

        series: list[tuple[str, list[float], str]] = [
            ("弯矩 M3 (kN·m)", list(mforce.m3), "#ef4444"),
            ("剪力 V2 (kN)", list(mforce.v2), "#3b82f6"),
            ("轴力 P (kN)", list(mforce.p), "#10b981"),
        ]
        for idx, (title, vals, color) in enumerate(series, start=1):
            ax = self.figure.add_subplot(3, 1, idx)
            ys = np.asarray(vals, dtype=float)
            ax.axhline(0.0, color="#64748b", linewidth=0.8, linestyle="--")
            ax.plot(xs, ys, color=color, linewidth=2.0)
            ax.fill_between(xs, 0.0, ys, color=color, alpha=0.20)
            if idx == 1:
                # Tension-side convention: positive sagging M3 plotted downward
                ax.invert_yaxis()
            ax.set_ylabel(title, fontsize=9)
            ax.grid(True, linestyle=":", alpha=0.4)
            if len(ys) > 0:
                i_max = int(np.argmax(np.abs(ys)))
                ax.annotate(
                    f"{ys[i_max]:.2f}",
                    xy=(xs[i_max], ys[i_max]),
                    xytext=(4, 4),
                    textcoords="offset points",
                    fontsize=8,
                    fontweight="bold",
                    color=color,
                )
            if idx == 3:
                ax.set_xlabel("沿杆长位置 x (m)", fontsize=9)
        self.figure.tight_layout()
        self.canvas.draw()

        n_rows = len(xs)
        self.table.setRowCount(n_rows)
        for r in range(n_rows):
            row_vals = (
                xs[r],
                mforce.p[r] if r < len(mforce.p) else 0.0,
                mforce.v2[r] if r < len(mforce.v2) else 0.0,
                mforce.v3[r] if r < len(mforce.v3) else 0.0,
                mforce.t[r] if r < len(mforce.t) else 0.0,
                mforce.m2[r] if r < len(mforce.m2) else 0.0,
                mforce.m3[r] if r < len(mforce.m3) else 0.0,
            )
            for c, val in enumerate(row_vals):
                item = QTableWidgetItem(f"{float(val):.2f}")
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, c, item)


__all__ = ["MemberForceDialog"]
