"""One-click story Plan (XY) and grid-axis Elevation (XZ/YZ) switcher widget."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel
from structai.viewer.state import extract_grid_axes, extract_story_elevations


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


__all__ = ["PlanElevationPanel"]
