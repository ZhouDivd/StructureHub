"""Interactive Column P-M2-M3 Interaction Surface & Curves Dialog."""

from __future__ import annotations

import numpy as np
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel
from structai.viewer.pmm import PmmResult, compute_column_pmm_surface


class ColumnPmmDialog(QDialog):
    """Four-panel P-M2-M3 interaction diagram dialog (3D Surface, P-M3, P-M2, M2-M3 @ N)."""

    def __init__(
        self,
        model: UsmModel,
        member_id: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._model = model
        self._member_id = member_id
        self.setWindowTitle(f"Column P-M-M Interaction Curve - {member_id}")
        self.resize(980, 720)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self.summary_label = QLabel("", self)
        self.summary_label.setStyleSheet("font-weight: 600;")
        hdr.addWidget(self.summary_label, stretch=1)

        # RC B-edge / H-edge rebar interactive controls (shown for concrete columns)
        self.as_b_label = QLabel("As_B (cm²):", self)
        self.as_b_spin = QDoubleSpinBox(self)
        self.as_b_spin.setRange(0.5, 500.0)
        self.as_b_spin.setDecimals(1)
        self.as_b_spin.setSingleStep(1.0)

        self.as_h_label = QLabel("As_H (cm²):", self)
        self.as_h_spin = QDoubleSpinBox(self)
        self.as_h_spin.setRange(0.5, 500.0)
        self.as_h_spin.setDecimals(1)
        self.as_h_spin.setSingleStep(1.0)

        self.recalc_btn = QPushButton("更新曲线 / Update", self)
        self.recalc_btn.clicked.connect(self._recalculate)

        for w in (self.as_b_label, self.as_b_spin, self.as_h_label, self.as_h_spin, self.recalc_btn):
            hdr.addWidget(w)

        close_btn = QPushButton("Close", self)
        close_btn.clicked.connect(self.close)
        hdr.addWidget(close_btn)
        root.addLayout(hdr)

        import matplotlib
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from matplotlib.figure import Figure

        matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
        matplotlib.rcParams["axes.unicode_minus"] = False

        self.figure = Figure(figsize=(9.2, 6.4), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.figure)
        root.addWidget(self.canvas, stretch=1)

        self.result: PmmResult = compute_column_pmm_surface(self._model, self._member_id)
        is_rc = self.result.material_type == "concrete"
        for w in (self.as_b_label, self.as_b_spin, self.as_h_label, self.as_h_spin, self.recalc_btn):
            w.setVisible(is_rc)
        if is_rc:
            self.as_b_spin.setValue(round(self.result.as_b_cm2, 1))
            self.as_h_spin.setValue(round(self.result.as_h_cm2, 1))

        self._draw(self.result)

    def _recalculate(self) -> None:
        self.result = compute_column_pmm_surface(
            self._model,
            self._member_id,
            as_b_cm2=float(self.as_b_spin.value()),
            as_h_cm2=float(self.as_h_spin.value()),
        )
        self._draw(self.result)

    def _draw(self, res: PmmResult) -> None:
        mat_tag = "RC (GB 50010)" if res.material_type == "concrete" else "Steel Fiber"
        rebar_info = (
            f" | As_B={res.as_b_cm2:.1f} cm², As_H={res.as_h_cm2:.1f} cm²"
            if res.material_type == "concrete"
            else ""
        )
        self.summary_label.setText(
            f"Column {res.member_id} [{res.section_id}] ({mat_tag}) | "
            f"N_max={res.p_max_comp_kn:.0f} kN{rebar_info} | Max PMM D/C={res.max_dc_ratio:.3f}"
        )

        self.figure.clear()

        # 1. 3D P-M2-M3 Surface
        ax3d = self.figure.add_subplot(2, 2, 1, projection="3d")
        p_surf = np.vstack([res.surface_p, res.surface_p[0:1]])
        m2_surf = np.vstack([res.surface_m2, res.surface_m2[0:1]])
        m3_surf = np.vstack([res.surface_m3, res.surface_m3[0:1]])
        ax3d.plot_surface(
            m3_surf, m2_surf, p_surf, alpha=0.22, color="#38bdf8", edgecolor="#0284c7", linewidth=0.35
        )
        for d in res.demands:
            c = "#dc2626" if d.dc_ratio > 1.0 else "#16a34a"
            ax3d.scatter([d.m3_knm], [d.m2_knm], [d.n_kn], color=c, s=28)
        ax3d.set_xlabel("M3 (kN·m)", fontsize=8)
        ax3d.set_ylabel("M2 (kN·m)", fontsize=8)
        ax3d.set_zlabel("N (kN)", fontsize=8)
        ax3d.set_title("3D P-M2-M3 Interaction Surface", fontsize=9, fontweight="bold")

        # 2. 2D P-M3 Curve
        ax_m3 = self.figure.add_subplot(2, 2, 2)
        ax_m3.plot(res.pm3_m, res.pm3_p, color="#2563eb", linewidth=2.0, label="Capacity")
        ax_m3.fill(res.pm3_m, res.pm3_p, color="#38bdf8", alpha=0.14)
        ax_m3.axhline(0.0, color="#94a3b8", linewidth=0.8, linestyle="--")
        ax_m3.axvline(0.0, color="#94a3b8", linewidth=0.8, linestyle="--")
        for d in res.demands:
            c = "#dc2626" if d.dc_ratio > 1.0 else "#16a34a"
            ax_m3.scatter([d.m3_knm], [d.n_kn], color=c, s=28, zorder=5)
        ax_m3.set_xlabel("M3 (kN·m)", fontsize=8)
        ax_m3.set_ylabel("N (kN, Comp +)", fontsize=8)
        ax_m3.set_title("P - M3 Curve (H-Direction / As_B)", fontsize=9, fontweight="bold")
        ax_m3.grid(True, linestyle=":", alpha=0.45)

        # 3. 2D P-M2 Curve
        ax_m2 = self.figure.add_subplot(2, 2, 3)
        ax_m2.plot(res.pm2_m, res.pm2_p, color="#059669", linewidth=2.0, label="Capacity")
        ax_m2.fill(res.pm2_m, res.pm2_p, color="#10b981", alpha=0.14)
        ax_m2.axhline(0.0, color="#94a3b8", linewidth=0.8, linestyle="--")
        ax_m2.axvline(0.0, color="#94a3b8", linewidth=0.8, linestyle="--")
        for d in res.demands:
            c = "#dc2626" if d.dc_ratio > 1.0 else "#16a34a"
            ax_m2.scatter([d.m2_knm], [d.n_kn], color=c, s=28, zorder=5)
        ax_m2.set_xlabel("M2 (kN·m)", fontsize=8)
        ax_m2.set_ylabel("N (kN, Comp +)", fontsize=8)
        ax_m2.set_title("P - M2 Curve (B-Direction / As_H)", fontsize=9, fontweight="bold")
        ax_m2.grid(True, linestyle=":", alpha=0.45)

        # 4. 2D M2-M3 Contour at governing N
        ax_s = self.figure.add_subplot(2, 2, 4)
        ax_s.plot(res.slice_m3, res.slice_m2, color="#7c3aed", linewidth=2.0)
        ax_s.fill(res.slice_m3, res.slice_m2, color="#a78bfa", alpha=0.16)
        ax_s.axhline(0.0, color="#94a3b8", linewidth=0.8, linestyle="--")
        ax_s.axvline(0.0, color="#94a3b8", linewidth=0.8, linestyle="--")
        for d in res.demands:
            c = "#dc2626" if d.dc_ratio > 1.0 else "#16a34a"
            ax_s.scatter([d.m3_knm], [d.m2_knm], color=c, s=28, zorder=5)
        ax_s.set_xlabel("M3 (kN·m)", fontsize=8)
        ax_s.set_ylabel("M2 (kN·m)", fontsize=8)
        ax_s.set_title(f"M3 - M2 Contour @ N = {res.slice_n_kn:.0f} kN", fontsize=9, fontweight="bold")
        ax_s.grid(True, linestyle=":", alpha=0.45)
        ax_s.set_aspect("equal", adjustable="datalim")

        self.figure.tight_layout()
        self.canvas.draw()


__all__ = ["ColumnPmmDialog"]
