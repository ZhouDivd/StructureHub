"""Modal dialogs for quick frame/polar grid generation and batch secondary-beam infill."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.layout2d.grids import parse_span_expression
from structai.viewer.themes import get_theme_tokens


class _QuickGridDialog(QDialog):
    """Compact modal dialog to generate orthogonal frame grids or polar/arc grids."""

    def __init__(self, parent: QWidget | None = None, *, light_theme: bool = False) -> None:
        super().__init__(parent)
        self._light_theme = bool(light_theme)
        self.setWindowTitle("生成结构轴网（等跨快捷 / 表达式 / 极坐标弧形）")
        self.setMinimumWidth(520)
        root = QVBoxLayout(self)
        self.tabs = QTabWidget(self)

        ortho_tab = QWidget(self.tabs)
        ortho_root = QVBoxLayout(ortho_tab)
        ortho_root.setSpacing(8)

        # Quick engineering preset chips
        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        preset_row.addWidget(QLabel("常用模板:", ortho_tab))
        for title, xv, yv, zv in (
            ("标准办公 6m×3×3层", (6.0, 3), (6.0, 3), (3.6, 3)),
            ("厂房柱距 10.5m×20跨", (10.5, 20), (20.0, 1), (8.0, 1)),
            ("多层框架 8.4m×4×5层", (8.4, 4), (7.2, 3), (3.9, 5)),
        ):
            pbtn = QPushButton(title, ortho_tab)
            pbtn.clicked.connect(
                lambda _c=False, xp=xv, yp=yv, zp=zv: self._apply_preset(xp, yp, zp)
            )
            preset_row.addWidget(pbtn)
        preset_row.addStretch(1)
        ortho_root.addLayout(preset_row)

        form = QFormLayout()
        form.setSpacing(6)

        def _make_axis_row(
            span_default: float,
            count_default: int,
            expr_default: str,
            placeholder: str,
        ) -> tuple[QDoubleSpinBox, QSpinBox, QLineEdit, QWidget]:
            row_w = QWidget(ortho_tab)
            hl = QHBoxLayout(row_w)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(4)
            sp = QDoubleSpinBox(row_w)
            sp.setRange(0.5, 200.0)
            sp.setDecimals(2)
            sp.setSingleStep(0.5)
            sp.setValue(span_default)
            sp.setSuffix(" m")
            cnt = QSpinBox(row_w)
            cnt.setRange(1, 200)
            cnt.setValue(count_default)
            cnt.setPrefix("× ")
            cnt.setSuffix(" 跨")
            expr = QLineEdit(expr_default, row_w)
            expr.setPlaceholderText(placeholder)
            hl.addWidget(sp)
            hl.addWidget(cnt)
            hl.addWidget(QLabel("或表达式:", row_w))
            hl.addWidget(expr, stretch=1)
            return sp, cnt, expr, row_w

        self.x_span_spin, self.x_count_spin, self.x_spans_edit, x_row_w = _make_axis_row(
            6.0, 3, "6.0*3", "支持 10.5*20 / 20@10.5 / 6.0*2, 8.4"
        )
        self.y_span_spin, self.y_count_spin, self.y_spans_edit, y_row_w = _make_axis_row(
            6.0, 2, "6.0*2", "支持 8.0*4 / 6.0, 5.0"
        )
        self.z_span_spin, self.z_count_spin, self.stories_edit, z_row_w = _make_axis_row(
            3.6, 3, "3.6*3", "支持 3.6*5 / 4.5, 3.6*4"
        )
        self.z_count_spin.setSuffix(" 层")

        for sp, cnt, expr in (
            (self.x_span_spin, self.x_count_spin, self.x_spans_edit),
            (self.y_span_spin, self.y_count_spin, self.y_spans_edit),
            (self.z_span_spin, self.z_count_spin, self.stories_edit),
        ):
            sp.valueChanged.connect(
                lambda _v, s=sp, c=cnt, e=expr: self._sync_spin_to_expr(s, c, e)
            )
            cnt.valueChanged.connect(
                lambda _v, s=sp, c=cnt, e=expr: self._sync_spin_to_expr(s, c, e)
            )
            expr.textChanged.connect(lambda _t: self._update_preview())

        self.col_sec_edit = QLineEdit("COL500x500", ortho_tab)
        self.beam_sec_edit = QLineEdit("BEAM300x600", ortho_tab)
        self.grid_only_check = QCheckBox("仅生成辅助轴网线（不预先生成柱梁框架）", ortho_tab)

        form.addRow("X 向开间:", x_row_w)
        form.addRow("Y 向进深:", y_row_w)
        form.addRow("Z 向层高:", z_row_w)
        form.addRow("默认柱截面:", self.col_sec_edit)
        form.addRow("默认梁截面:", self.beam_sec_edit)
        form.addRow("", self.grid_only_check)
        ortho_root.addLayout(form)

        accent = get_theme_tokens(self._light_theme)["accent"]
        self.preview_label = QLabel(ortho_tab)
        self.preview_label.setStyleSheet(f"color: {accent}; font-size: 12px;")
        ortho_root.addWidget(self.preview_label)
        self._update_preview()
        self.tabs.addTab(ortho_tab, "正交标准轴网")

        polar_tab = QWidget(self.tabs)
        p_form = QFormLayout(polar_tab)
        self.polar_center_edit = QLineEdit("0.0, 0.0", polar_tab)
        self.polar_radii_edit = QLineEdit("4.0*3", polar_tab)
        self.polar_angles_edit = QLineEdit("0, 30, 60, 90, 120, 150, 180", polar_tab)
        self.polar_arc_beams_check = QCheckBox("同时沿圆弧与径向生成框架梁", polar_tab)
        p_form.addRow("圆心坐标 (u, v m):", self.polar_center_edit)
        p_form.addRow("半径序列 R (m, 支持 4.0*3):", self.polar_radii_edit)
        p_form.addRow("放射角序列 (°):", self.polar_angles_edit)
        p_form.addRow("", self.polar_arc_beams_check)
        self.tabs.addTab(polar_tab, "极坐标 / 弧形轴网")

        root.addWidget(self.tabs)

        row = QHBoxLayout()
        ok_btn = QPushButton("生成轴网", self)
        cancel_btn = QPushButton("取消", self)
        ok_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(ok_btn)
        row.addWidget(cancel_btn)
        root.addLayout(row)

    @staticmethod
    def _format_repeat(span_val: float, count: int) -> str:
        val_txt = f"{span_val:g}"
        return val_txt if count <= 1 else f"{val_txt}*{count}"

    def _sync_spin_to_expr(self, sp: QDoubleSpinBox, cnt: QSpinBox, expr: QLineEdit) -> None:
        expr.setText(self._format_repeat(float(sp.value()), int(cnt.value())))

    def _apply_preset(
        self,
        xv: tuple[float, int],
        yp: tuple[float, int],
        zp: tuple[float, int],
    ) -> None:
        for sp, cnt, expr, (val, n) in (
            (self.x_span_spin, self.x_count_spin, self.x_spans_edit, xv),
            (self.y_span_spin, self.y_count_spin, self.y_spans_edit, yp),
            (self.z_span_spin, self.z_count_spin, self.stories_edit, zp),
        ):
            sp.blockSignals(True)
            cnt.blockSignals(True)
            sp.setValue(val)
            cnt.setValue(n)
            sp.blockSignals(False)
            cnt.blockSignals(False)
            expr.setText(self._format_repeat(val, n))

    def _update_preview(self) -> None:
        try:
            xs = parse_span_expression(self.x_spans_edit.text())
            ys = parse_span_expression(self.y_spans_edit.text())
            zs = parse_span_expression(self.stories_edit.text())
            self.preview_label.setText(
                f"预览规模：X = {len(xs)} 跨 (总长 {sum(xs):.1f} m) × "
                f"Y = {len(ys)} 跨 (总宽 {sum(ys):.1f} m) × "
                f"Z = {len(zs)} 层 (总高 {sum(zs):.1f} m)"
            )
        except Exception as exc:
            self.preview_label.setText(f"表达式提示：{exc}")

    @staticmethod
    def _parse_floats(txt: str, *, allow_non_positive: bool = False) -> list[float]:
        return parse_span_expression(txt, allow_non_positive=allow_non_positive)

    def mode(self) -> str:
        return "polar" if self.tabs.currentIndex() == 1 else "orthogonal"

    def grid_only(self) -> bool:
        return bool(self.grid_only_check.isChecked())

    def values(self) -> tuple[list[float], list[float], list[float], str, str]:
        return (
            parse_span_expression(self.x_spans_edit.text()),
            parse_span_expression(self.y_spans_edit.text()),
            parse_span_expression(self.stories_edit.text()),
            self.col_sec_edit.text().strip() or "COL500x500",
            self.beam_sec_edit.text().strip() or "BEAM300x600",
        )

    def polar_values(self) -> tuple[tuple[float, float], list[float], list[float], bool]:
        pts = parse_span_expression(self.polar_center_edit.text(), allow_non_positive=True)
        center = (pts[0] if len(pts) > 0 else 0.0, pts[1] if len(pts) > 1 else 0.0)
        return (
            center,
            parse_span_expression(self.polar_radii_edit.text()),
            parse_span_expression(self.polar_angles_edit.text(), allow_non_positive=True),
            bool(self.polar_arc_beams_check.isChecked()),
        )


class _BatchSecondaryBeamDialog(QDialog):
    """Modal dialog to batch-create X/Y secondary beams in selected bays or all bays."""

    def __init__(
        self,
        *,
        selected_bay_count: int,
        total_bay_count: int,
        section_items: list[str],
        default_section: str = "H350x175x7x11",
        light_theme: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("批量布置柱跨次梁（支持 X/Y 双向网格次梁）")
        self.setMinimumWidth(420)
        root = QVBoxLayout(self)

        if selected_bay_count > 0:
            scope_text = (
                f"作用域：已选 {selected_bay_count} 个柱跨"
                f"（取消选中可应用到全层全部 {total_bay_count} 个柱跨）"
            )
        else:
            scope_text = f"作用域：未单独选跨，将自动批量应用到当前层全部 {total_bay_count} 个封闭柱跨"
        accent = get_theme_tokens(light_theme)["accent"]
        self.scope_label = QLabel(scope_text, self)
        self.scope_label.setStyleSheet(f"color: {accent}; font-size: 12px;")
        root.addWidget(self.scope_label)

        form = QFormLayout()
        form.setSpacing(8)
        self.x_count_spin = QSpinBox(self)
        self.x_count_spin.setRange(0, 20)
        self.x_count_spin.setValue(2)
        self.x_count_spin.setSuffix(" 道")

        self.y_count_spin = QSpinBox(self)
        self.y_count_spin.setRange(0, 20)
        self.y_count_spin.setValue(2)
        self.y_count_spin.setSuffix(" 道")

        self.section_combo = QComboBox(self)
        self.section_combo.setEditable(True)
        seen: set[str] = set()
        candidates = [default_section, "H350x175x7x11", "BEAM250x500", "BEAM300x600"] + section_items
        for item in candidates:
            s = item.strip()
            if s and s not in seen:
                seen.add(s)
                self.section_combo.addItem(s)

        self.pin_check = QCheckBox("两端铰接（主次梁交点自动打断，次梁交叉节点保持连续）", self)
        self.pin_check.setChecked(True)
        self.all_bays_check = QCheckBox("忽略选区，强制应用到本层全部柱跨", self)
        self.all_bays_check.setChecked(selected_bay_count == 0)

        self.hint_label = QLabel(self)
        self._update_hint(selected_bay_count, total_bay_count)
        self.x_count_spin.valueChanged.connect(
            lambda _v: self._update_hint(selected_bay_count, total_bay_count)
        )
        self.y_count_spin.valueChanged.connect(
            lambda _v: self._update_hint(selected_bay_count, total_bay_count)
        )
        self.all_bays_check.toggled.connect(
            lambda _c: self._update_hint(selected_bay_count, total_bay_count)
        )

        form.addRow("平行 X 向次梁道数:", self.x_count_spin)
        form.addRow("平行 Y 向次梁道数:", self.y_count_spin)
        form.addRow("次梁截面:", self.section_combo)
        form.addRow("", self.pin_check)
        form.addRow("", self.all_bays_check)
        root.addLayout(form)
        root.addWidget(self.hint_label)

        btn_row = QHBoxLayout()
        ok_btn = QPushButton("批量生成次梁", self)
        cancel_btn = QPushButton("取消", self)
        ok_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addStretch(1)
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        root.addLayout(btn_row)

    def _update_hint(self, sel_cnt: int, tot_cnt: int) -> None:
        nx = int(self.x_count_spin.value())
        ny = int(self.y_count_spin.value())
        target_bays = tot_cnt if self.all_bays_check.isChecked() or sel_cnt == 0 else sel_cnt
        self.hint_label.setText(
            f"效果：每跨 X向{nx}道（Y分{nx + 1}等分）+ Y向{ny}道（X分{ny + 1}等分），"
            f"将应用于 {target_bays} 个柱跨"
        )

    def values(self) -> tuple[int, int, str, bool, bool]:
        return (
            int(self.x_count_spin.value()),
            int(self.y_count_spin.value()),
            self.section_combo.currentText().strip() or "H350x175x7x11",
            bool(self.pin_check.isChecked()),
            bool(self.all_bays_check.isChecked()),
        )


__all__ = ["_BatchSecondaryBeamDialog", "_QuickGridDialog"]
