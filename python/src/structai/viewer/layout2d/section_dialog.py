"""Interactive modal dialog for creating custom parametric USM structural sections."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from structai.usm.schema import Section

_SHAPE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("rect", "矩形截面 (rect: b × h, mm)"),
    ("i_section", "工字钢 / H型钢 (i_section: h × bf × tw × tf, mm)"),
    ("box", "箱形 / 方管 (box: b × h × tw × tf, mm)"),
    ("pipe", "圆管 (pipe: d × t, mm)"),
    ("tapered", "变截面工字/矩形 (tapered: h_i, h_j, bf, tw, tf, mm)"),
    ("slab", "楼板截面 (slab: 板厚 thickness, mm)"),
    ("wall", "剪力墙截面 (wall: 墙厚 thickness, mm)"),
)

_SHAPE_VISIBLE_FIELDS: dict[str, tuple[str, ...]] = {
    "rect": ("b", "h"),
    "i_section": ("h", "bf", "tw", "tf"),
    "box": ("b", "h", "tw", "tf"),
    "pipe": ("d", "t"),
    "tapered": ("h_i", "h_j", "bf", "tw", "tf"),
    "slab": ("thickness",),
    "wall": ("thickness",),
}

_STANDARD_MATERIALS: tuple[str, ...] = ("C30", "C35", "C40", "Q235", "Q345", "Q355")


def _fmt_mm(val_mm: float) -> str:
    """Format a millimeter value compactly without trailing '.0' for whole numbers."""
    rounded = round(val_mm, 3)
    if abs(rounded - round(rounded)) < 1.0e-6:
        return str(int(round(rounded)))
    return f"{rounded:g}"


class AddSectionDialog(QDialog):
    """Modal dialog allowing engineers to create a custom parametric USM Section."""

    def __init__(
        self,
        existing_materials: Sequence[str] | None = None,
        default_shape: str = "rect",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("新建自定义截面")
        self.setMinimumWidth(440)
        self._material_edited_by_user = False

        root = QVBoxLayout(self)
        root.setSpacing(10)

        top_form = QFormLayout()
        top_form.setSpacing(8)

        # Section ID + auto-naming toggle
        id_row = QHBoxLayout()
        id_row.setSpacing(6)
        self.section_id_edit = QLineEdit(self)
        self.section_id_edit.setPlaceholderText(
            "例如 BEAM350x700 / H400x200x8x12 / SLAB_150 / WALL_250"
        )
        self.section_id_edit.textEdited.connect(self._on_id_manually_edited)
        self.auto_name_check = QCheckBox("按尺寸自动命名", self)
        self.auto_name_check.setChecked(True)
        self.auto_name_check.toggled.connect(self._on_auto_name_toggled)
        id_row.addWidget(self.section_id_edit, stretch=1)
        id_row.addWidget(self.auto_name_check)
        top_form.addRow("截面编号 (ID):", id_row)

        # Shape selector
        self.shape_combo = QComboBox(self)
        for key, label in _SHAPE_OPTIONS:
            self.shape_combo.addItem(label, key)
        shape_idx = self.shape_combo.findData(default_shape)
        self.shape_combo.setCurrentIndex(shape_idx if shape_idx >= 0 else 0)
        self.shape_combo.currentIndexChanged.connect(self._on_shape_changed)
        top_form.addRow("截面形状:", self.shape_combo)

        # Material selector (editable, existing + standard GB grades)
        self.material_combo = QComboBox(self)
        self.material_combo.setEditable(True)
        self.material_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        seen_mats: set[str] = set()
        for mat_id in list(existing_materials or ()) + list(_STANDARD_MATERIALS):
            cleaned = str(mat_id).strip()
            if cleaned and cleaned not in seen_mats:
                seen_mats.add(cleaned)
                self.material_combo.addItem(cleaned, cleaned)
        self.material_combo.activated.connect(self._on_material_user_edited)
        line_edit = self.material_combo.lineEdit()
        if line_edit is not None:
            line_edit.textEdited.connect(self._on_material_user_edited)
        top_form.addRow("材料:", self.material_combo)

        root.addLayout(top_form)

        # Dynamic dimension inputs (in mm)
        self.dims_form = QFormLayout()
        self.dims_form.setSpacing(6)
        self._dim_spins: dict[str, QDoubleSpinBox] = {}
        dim_specs: tuple[tuple[str, str, float], ...] = (
            ("b", "截面宽度 b (mm):", 300.0),
            ("h", "截面高度 h (mm):", 600.0),
            ("h_i", "起点高度 h_i (mm):", 350.0),
            ("h_j", "终点高度 h_j (mm):", 650.0),
            ("bf", "翼缘宽度 bf (mm):", 200.0),
            ("tw", "腹板厚度 tw (mm):", 8.0),
            ("tf", "翼缘厚度 tf (mm):", 12.0),
            ("d", "圆管外径 d (mm):", 300.0),
            ("t", "圆管壁厚 t (mm):", 10.0),
            ("thickness", "板厚 / 墙厚 t (mm):", 120.0),
        )
        for key, label, default_val in dim_specs:
            spin = QDoubleSpinBox(self)
            spin.setRange(0.0, 50000.0)
            spin.setDecimals(1)
            spin.setSingleStep(10.0 if default_val >= 50.0 else 1.0)
            spin.setSuffix(" mm")
            spin.setValue(default_val)
            spin.valueChanged.connect(self._on_dims_changed)
            self._dim_spins[key] = spin
            self.dims_form.addRow(label, spin)

        # Keep clean public aliases for convenience
        self.b_spin = self._dim_spins["b"]
        self.h_spin = self._dim_spins["h"]
        self.hi_spin = self._dim_spins["h_i"]
        self.hj_spin = self._dim_spins["h_j"]
        self.bf_spin = self._dim_spins["bf"]
        self.tw_spin = self._dim_spins["tw"]
        self.tf_spin = self._dim_spins["tf"]
        self.d_spin = self._dim_spins["d"]
        self.t_spin = self._dim_spins["t"]
        self.thickness_spin = self._dim_spins["thickness"]

        root.addLayout(self.dims_form)

        # Inline validation error banner
        self.error_label = QLabel(self)
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #dc2626; font-weight: 600;")
        self.error_label.setVisible(False)
        root.addWidget(self.error_label)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            Qt.Orientation.Horizontal,
            self,
        )
        ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("确定创建")
        cancel_btn = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn is not None:
            cancel_btn.setText("取消")
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        root.addWidget(self.button_box)

        self._on_shape_changed()

    def current_shape(self) -> str:
        """Return the currently selected USM section shape identifier."""
        return str(self.shape_combo.currentData() or "rect")

    def _on_id_manually_edited(self, _text: str) -> None:
        if self.auto_name_check.isChecked():
            self.auto_name_check.blockSignals(True)
            self.auto_name_check.setChecked(False)
            self.auto_name_check.blockSignals(False)
        self.error_label.setVisible(False)

    def _on_auto_name_toggled(self, checked: bool) -> None:
        if checked:
            self._refresh_auto_name()

    def _on_material_user_edited(self, *_args: object) -> None:
        self._material_edited_by_user = True
        self.error_label.setVisible(False)

    def _on_dims_changed(self, _val: float) -> None:
        self.error_label.setVisible(False)
        if self.auto_name_check.isChecked():
            self._refresh_auto_name()

    def _on_shape_changed(self, *_args: object) -> None:
        shape = self.current_shape()
        active_keys = _SHAPE_VISIBLE_FIELDS.get(shape, ("b", "h"))
        for key, spin in self._dim_spins.items():
            self.dims_form.setRowVisible(spin, key in active_keys)

        if not self._material_edited_by_user:
            target_mat = "C30" if shape in ("rect", "slab", "wall") else "Q355"
            idx = self.material_combo.findText(target_mat)
            if idx >= 0:
                self.material_combo.setCurrentIndex(idx)
            else:
                self.material_combo.setCurrentText(target_mat)

        self.error_label.setVisible(False)
        if self.auto_name_check.isChecked():
            self._refresh_auto_name()

    def _refresh_auto_name(self) -> None:
        shape = self.current_shape()
        if shape == "rect":
            name = f"RECT{_fmt_mm(self.b_spin.value())}x{_fmt_mm(self.h_spin.value())}"
        elif shape == "i_section":
            name = (
                f"H{_fmt_mm(self.h_spin.value())}x{_fmt_mm(self.bf_spin.value())}"
                f"x{_fmt_mm(self.tw_spin.value())}x{_fmt_mm(self.tf_spin.value())}"
            )
        elif shape == "box":
            name = (
                f"BOX{_fmt_mm(self.b_spin.value())}x{_fmt_mm(self.h_spin.value())}"
                f"x{_fmt_mm(self.tw_spin.value())}x{_fmt_mm(self.tf_spin.value())}"
            )
        elif shape == "pipe":
            name = f"PIPE{_fmt_mm(self.d_spin.value())}x{_fmt_mm(self.t_spin.value())}"
        elif shape == "tapered":
            name = (
                f"TH{_fmt_mm(self.hi_spin.value())}-{_fmt_mm(self.hj_spin.value())}"
                f"x{_fmt_mm(self.bf_spin.value())}x{_fmt_mm(self.tw_spin.value())}"
                f"x{_fmt_mm(self.tf_spin.value())}"
            )
        elif shape == "slab":
            name = f"SLAB_{_fmt_mm(self.thickness_spin.value())}"
        elif shape == "wall":
            name = f"WALL_{_fmt_mm(self.thickness_spin.value())}"
        else:
            name = f"SEC_{shape.upper()}"
        self.section_id_edit.setText(name)

    def validate(self) -> str | None:
        """Return an error string if current inputs are invalid, otherwise ``None``."""
        section_id = self.section_id_edit.text().strip()
        if not section_id:
            return "请输入截面编号 (Section ID)。"

        material_id = self.material_combo.currentText().strip()
        if not material_id:
            return "请选择或输入材料编号 (Material ID)。"

        shape = self.current_shape()
        active_keys = _SHAPE_VISIBLE_FIELDS.get(shape, ())
        for key in active_keys:
            if self._dim_spins[key].value() <= 0.0:
                return f"截面尺寸参数 {key} 必须大于 0 mm。"

        if shape == "box":
            b = self.b_spin.value()
            h = self.h_spin.value()
            tw = self.tw_spin.value()
            tf = self.tf_spin.value()
            if 2.0 * tw >= b:
                return "箱形截面两倍腹板厚度 2*tw 必须小于截面宽度 b。"
            if 2.0 * tf >= h:
                return "箱形截面两倍翼缘厚度 2*tf 必须小于截面高度 h。"
        elif shape == "pipe":
            d = self.d_spin.value()
            t = self.t_spin.value()
            if 2.0 * t >= d:
                return "圆管两倍壁厚 2*t 必须小于外径 d。"
        elif shape == "i_section":
            h = self.h_spin.value()
            bf = self.bf_spin.value()
            tw = self.tw_spin.value()
            tf = self.tf_spin.value()
            if tw >= bf:
                return "工字截面腹板厚度 tw 必须小于翼缘宽度 bf。"
            if 2.0 * tf >= h:
                return "工字截面两倍翼缘厚度 2*tf 必须小于截面高度 h。"
        elif shape == "tapered":
            h_min = min(self.hi_spin.value(), self.hj_spin.value())
            bf = self.bf_spin.value()
            tw = self.tw_spin.value()
            tf = self.tf_spin.value()
            if tw >= bf:
                return "变截面腹板厚度 tw 必须小于翼缘宽度 bf。"
            if 2.0 * tf >= h_min:
                return "变截面两倍翼缘厚度 2*tf 必须小于两端最小高度 min(h_i, h_j)。"

        return None

    def accept(self) -> None:
        """Validate section inputs before accepting the dialog."""
        err = self.validate()
        if err is not None:
            self.error_label.setText(err)
            self.error_label.setVisible(True)
            return
        self.error_label.clear()
        self.error_label.setVisible(False)
        super().accept()

    def values(self) -> tuple[str, str, dict[str, float], str]:
        """Return ``(section_id, shape, dims_m, material_id)`` with dimensions converted to meters."""
        section_id = self.section_id_edit.text().strip()
        shape = self.current_shape()
        material_id = self.material_combo.currentText().strip()

        def _m(key: str) -> float:
            return round(self._dim_spins[key].value() * 0.001, 6)

        if shape == "rect":
            dims_m = {"b": _m("b"), "h": _m("h")}
        elif shape == "i_section":
            dims_m = {"h": _m("h"), "bf": _m("bf"), "tw": _m("tw"), "tf": _m("tf")}
        elif shape == "box":
            dims_m = {"b": _m("b"), "h": _m("h"), "tw": _m("tw"), "tf": _m("tf")}
        elif shape == "pipe":
            dims_m = {"d": _m("d"), "t": _m("t")}
        elif shape == "tapered":
            dims_m = {
                "h_i": _m("h_i"),
                "h_j": _m("h_j"),
                "bf": _m("bf"),
                "tw": _m("tw"),
                "tf": _m("tf"),
                "ei33_var": 3.0,
                "ei22_var": 1.0,
            }
        elif shape in ("slab", "wall"):
            dims_m = {"thickness": _m("thickness")}
        else:
            dims_m = {key: _m(key) for key in _SHAPE_VISIBLE_FIELDS.get(shape, ())}

        return section_id, shape, dims_m, material_id

    def to_section(self) -> Section:
        """Build a USM ``Section`` model from the current dialog values."""
        section_id, shape, dims_m, material_id = self.values()
        return Section(id=section_id, shape=shape, dims=dims_m, material_id=material_id)


__all__ = ["AddSectionDialog"]
