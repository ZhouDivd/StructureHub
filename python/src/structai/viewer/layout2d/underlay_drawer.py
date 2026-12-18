"""Collapsible underlay layer control, calibration, and candidate detection drawer."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.layout2d.underlay import UnderlayDocument


class UnderlayDrawerWidget(QFrame):
    """Collapsible right-side drawer for underlay layers, opacity, transform, and AI detection."""

    underlayChanged = Signal(bool)  # bool = rebuild_snap_index
    transformApplied = Signal()
    detectRequested = Signal()
    acceptCandidatesRequested = Signal()
    clearCandidatesRequested = Signal()
    wallLoadAssignRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("layout2dUnderlayDrawer")
        self.setFixedWidth(250)
        self.hide()

        self._underlay: UnderlayDocument | None = None
        self._updating_layer_table = False

        u_lay = QVBoxLayout(self)
        u_lay.setContentsMargins(6, 6, 6, 6)
        u_lay.setSpacing(6)
        u_lay.addWidget(QLabel("底图图层控制", self))

        self.layer_table = QTableWidget(0, 4, self)
        self.layer_table.setHorizontalHeaderLabels(["显", "灰", "图层", "线数"])
        hdr = self.layer_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.layer_table.itemChanged.connect(self._on_layer_item_changed)
        u_lay.addWidget(self.layer_table, stretch=1)

        op_row = QHBoxLayout()
        op_row.addWidget(QLabel("透明度:", self))
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.opacity_slider.setRange(10, 100)
        self.opacity_slider.setValue(65)
        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)
        op_row.addWidget(self.opacity_slider, stretch=1)
        u_lay.addLayout(op_row)

        self.dim_all_btn = QPushButton("一键灰显 / 恢复全部底图", self)
        self.dim_all_btn.clicked.connect(self.toggle_all_dimmed)
        u_lay.addWidget(self.dim_all_btn)

        cal_form = QFormLayout()
        self.dx_spin = QDoubleSpinBox(self)
        self.dx_spin.setRange(-10000.0, 10000.0)
        self.dy_spin = QDoubleSpinBox(self)
        self.dy_spin.setRange(-10000.0, 10000.0)
        self.rot_spin = QDoubleSpinBox(self)
        self.rot_spin.setRange(-360.0, 360.0)
        self.scale_spin = QDoubleSpinBox(self)
        self.scale_spin.setRange(0.0001, 1000.0)
        self.scale_spin.setDecimals(4)
        self.scale_spin.setValue(1.0)
        cal_form.addRow("平移 X(m):", self.dx_spin)
        cal_form.addRow("平移 Y(m):", self.dy_spin)
        cal_form.addRow("旋转(deg):", self.rot_spin)
        cal_form.addRow("倍率 Scale:", self.scale_spin)
        u_lay.addLayout(cal_form)

        self.apply_tx_btn = QPushButton("应用底图校准矩阵", self)
        self.apply_tx_btn.clicked.connect(self.apply_transform)
        u_lay.addWidget(self.apply_tx_btn)

        self.detect_cand_btn = QPushButton("识别底图柱/墙预览", self)
        self.detect_cand_btn.clicked.connect(self.detectRequested.emit)
        u_lay.addWidget(self.detect_cand_btn)

        self.wall_load_btn = QPushButton("建筑墙自动导荷...", self)
        self.wall_load_btn.setToolTip(
            "按墙容重自动识别底图隔墙：距梁≤500mm输梁上，>500mm输板上线荷载"
        )
        self.wall_load_btn.clicked.connect(self.wallLoadAssignRequested.emit)
        u_lay.addWidget(self.wall_load_btn)

        cand_row = QHBoxLayout()
        self.accept_cand_btn = QPushButton("写入模型", self)
        self.accept_cand_btn.clicked.connect(self.acceptCandidatesRequested.emit)
        self.clear_cand_btn = QPushButton("清除预览", self)
        self.clear_cand_btn.clicked.connect(self.clearCandidatesRequested.emit)
        cand_row.addWidget(self.accept_cand_btn)
        cand_row.addWidget(self.clear_cand_btn)
        u_lay.addLayout(cand_row)

        # Prefixed aliases for callers expecting underlay_* widget names
        self.underlay_layer_table = self.layer_table
        self.underlay_opacity_slider = self.opacity_slider
        self.underlay_dim_all_btn = self.dim_all_btn
        self.underlay_dx_spin = self.dx_spin
        self.underlay_dy_spin = self.dy_spin
        self.underlay_rot_spin = self.rot_spin
        self.underlay_scale_spin = self.scale_spin
        self.underlay_apply_tx_btn = self.apply_tx_btn
        self.underlay_detect_btn = self.detect_cand_btn
        self.underlay_accept_btn = self.accept_cand_btn
        self.underlay_clear_btn = self.clear_cand_btn

    def set_underlay(self, doc: UnderlayDocument | None) -> None:
        self._underlay = doc
        self.populate_layer_table()

    def populate_layer_table(self) -> None:
        self._updating_layer_table = True
        try:
            self.layer_table.setRowCount(0)
            if self._underlay is None:
                return
            for name in sorted(self._underlay.layers):
                st = self._underlay.layers[name]
                row = self.layer_table.rowCount()
                self.layer_table.insertRow(row)
                vis_item = QTableWidgetItem()
                vis_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                vis_item.setCheckState(
                    Qt.CheckState.Checked if st.visible else Qt.CheckState.Unchecked
                )
                vis_item.setData(Qt.ItemDataRole.UserRole, name)
                dim_item = QTableWidgetItem()
                dim_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                dim_item.setCheckState(
                    Qt.CheckState.Checked if st.dimmed else Qt.CheckState.Unchecked
                )
                dim_item.setData(Qt.ItemDataRole.UserRole, name)
                self.layer_table.setItem(row, 0, vis_item)
                self.layer_table.setItem(row, 1, dim_item)
                self.layer_table.setItem(row, 2, QTableWidgetItem(name))
                self.layer_table.setItem(row, 3, QTableWidgetItem(str(st.segment_count)))
        finally:
            self._updating_layer_table = False

    def _on_layer_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_layer_table or self._underlay is None:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(name, str):
            return
        checked = item.checkState() == Qt.CheckState.Checked
        if item.column() == 0:
            self._underlay.set_layer_visible(name, checked)
        elif item.column() == 1:
            self._underlay.set_layer_dimmed(name, checked)
        self.underlayChanged.emit(True)

    def _on_opacity_changed(self, val: int) -> None:
        if self._underlay is None:
            return
        self._underlay.set_global_opacity(val / 100.0)
        self.underlayChanged.emit(False)

    def toggle_all_dimmed(self) -> None:
        if self._underlay is None:
            return
        self._underlay.set_all_dimmed(not self._underlay.global_dimmed)
        self.populate_layer_table()
        self.underlayChanged.emit(False)

    def apply_transform(self) -> None:
        if self._underlay is None:
            return
        self._underlay.apply_base_alignment(
            (0.0, 0.0),
            (float(self.dx_spin.value()), float(self.dy_spin.value())),
            rotation_deg=float(self.rot_spin.value()),
            scale=float(self.scale_spin.value()),
        )
        self.underlayChanged.emit(True)
        self.transformApplied.emit()


__all__ = ["UnderlayDrawerWidget"]
