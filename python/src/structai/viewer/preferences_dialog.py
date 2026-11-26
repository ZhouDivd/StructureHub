"""ETABS-style Graphics Preferences dialog (Options -> Graphics Preferences)."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from structai.viewer.state import DisplayOptions


class GraphicsPreferencesDialog(QDialog):
    """Modal/modeless ETABS-style Graphics Preferences dialog for fonts, lines, and HD export."""

    def __init__(
        self,
        options: DisplayOptions,
        on_apply: Callable[[dict], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("图形首选项 / Graphics Preferences (ETABS Style)")
        self.setMinimumWidth(420)
        self._on_apply = on_apply

        root = QVBoxLayout(self)
        root.setSpacing(10)

        # 1. Font & Annotation Group
        font_group = QGroupBox("字体与构件标注 / Font & Annotations", self)
        font_form = QFormLayout(font_group)

        self.show_value_labels_check = QCheckBox("显示构件数值标注 (应力比/配筋/内力)", font_group)
        self.show_value_labels_check.setChecked(bool(options.show_value_labels))
        font_form.addRow(self.show_value_labels_check)

        self.show_all_labels_check = QCheckBox("显示全部可见构件数值 (关闭时仅显示前 160 根)", font_group)
        self.show_all_labels_check.setChecked(bool(options.show_all_labels))
        font_form.addRow(self.show_all_labels_check)

        self.font_size_spin = QSpinBox(font_group)
        self.font_size_spin.setRange(6, 32)
        self.font_size_spin.setValue(int(options.label_font_size))
        self.font_size_spin.setSuffix(" pt")
        font_form.addRow("标注字号 (Font Size):", self.font_size_spin)

        self.font_family_combo = QComboBox(font_group)
        for fam_key, fam_label in (
            ("arial", "Arial (无衬线 · 推荐)"),
            ("courier", "Courier (等宽)"),
            ("times", "Times (衬线)"),
        ):
            self.font_family_combo.addItem(fam_label, fam_key)
        idx_fam = self.font_family_combo.findData(str(options.label_font_family))
        if idx_fam >= 0:
            self.font_family_combo.setCurrentIndex(idx_fam)
        font_form.addRow("标注字体 (Font Family):", self.font_family_combo)
        root.addWidget(font_group)

        # 2. Lines, Surfaces & Rendering Group
        render_group = QGroupBox("线条与渲染 / Lines & Rendering", self)
        render_form = QFormLayout(render_group)

        self.line_width_spin = QDoubleSpinBox(render_group)
        self.line_width_spin.setRange(1.0, 12.0)
        self.line_width_spin.setDecimals(1)
        self.line_width_spin.setSingleStep(0.5)
        self.line_width_spin.setValue(float(options.line_width))
        self.line_width_spin.setSuffix(" px")
        render_form.addRow("单线线宽 (Line Width):", self.line_width_spin)

        self.area_opacity_slider = QSlider(Qt.Orientation.Horizontal, render_group)
        self.area_opacity_slider.setRange(0, 100)
        self.area_opacity_slider.setValue(int(round(float(options.area_opacity) * 100.0)))
        render_form.addRow("楼板/面透明度 (%):", self.area_opacity_slider)

        self.anti_aliasing_check = QCheckBox("开启抗锯齿 (Anti-Aliasing)", render_group)
        self.anti_aliasing_check.setChecked(bool(options.anti_aliasing))
        render_form.addRow(self.anti_aliasing_check)

        self.gradient_bg_check = QCheckBox("开启背景渐变 (Gradient Background)", render_group)
        self.gradient_bg_check.setChecked(bool(options.gradient_background))
        render_form.addRow(self.gradient_bg_check)
        root.addWidget(render_group)

        # 3. Screenshot Export Group
        export_group = QGroupBox("图片导出清晰度 / Export Quality", self)
        export_form = QFormLayout(export_group)
        self.export_scale_combo = QComboBox(export_group)
        for sc_val, sc_label in (
            (1, "1x (视口原始分辨率)"),
            (2, "2x (高清 · 默认推荐)"),
            (3, "3x (超清 4K)"),
            (4, "4x (印刷级超清)"),
        ):
            self.export_scale_combo.addItem(sc_label, sc_val)
        idx_sc = self.export_scale_combo.findData(int(options.export_scale))
        if idx_sc >= 0:
            self.export_scale_combo.setCurrentIndex(idx_sc)
        export_form.addRow("截图超采样倍率:", self.export_scale_combo)
        root.addWidget(export_group)

        # Action buttons
        btn_row = QHBoxLayout()
        self.reset_btn = QPushButton("恢复默认 / Defaults", self)
        self.apply_btn = QPushButton("应用 / Apply", self)
        self.ok_btn = QPushButton("确定 / OK", self)
        self.cancel_btn = QPushButton("取消 / Cancel", self)
        self.ok_btn.setDefault(True)

        self.reset_btn.clicked.connect(self._on_reset_defaults)
        self.apply_btn.clicked.connect(self._emit_apply)
        self.ok_btn.clicked.connect(self._on_ok)
        self.cancel_btn.clicked.connect(self.reject)

        btn_row.addWidget(self.reset_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.apply_btn)
        btn_row.addWidget(self.ok_btn)
        btn_row.addWidget(self.cancel_btn)
        root.addLayout(btn_row)

    def collect_values(self) -> dict:
        return {
            "show_value_labels": bool(self.show_value_labels_check.isChecked()),
            "show_all_labels": bool(self.show_all_labels_check.isChecked()),
            "label_font_size": int(self.font_size_spin.value()),
            "label_font_family": str(self.font_family_combo.currentData() or "arial"),
            "line_width": float(self.line_width_spin.value()),
            "area_opacity": float(self.area_opacity_slider.value()) / 100.0,
            "anti_aliasing": bool(self.anti_aliasing_check.isChecked()),
            "gradient_background": bool(self.gradient_bg_check.isChecked()),
            "export_scale": int(self.export_scale_combo.currentData() or 2),
        }

    def _on_reset_defaults(self) -> None:
        defaults = DisplayOptions()
        self.show_value_labels_check.setChecked(defaults.show_value_labels)
        self.show_all_labels_check.setChecked(defaults.show_all_labels)
        self.font_size_spin.setValue(defaults.label_font_size)
        idx_fam = self.font_family_combo.findData(defaults.label_font_family)
        if idx_fam >= 0:
            self.font_family_combo.setCurrentIndex(idx_fam)
        self.line_width_spin.setValue(defaults.line_width)
        self.area_opacity_slider.setValue(int(round(defaults.area_opacity * 100.0)))
        self.anti_aliasing_check.setChecked(defaults.anti_aliasing)
        self.gradient_bg_check.setChecked(defaults.gradient_background)
        idx_sc = self.export_scale_combo.findData(defaults.export_scale)
        if idx_sc >= 0:
            self.export_scale_combo.setCurrentIndex(idx_sc)
        self._emit_apply()

    def _emit_apply(self) -> None:
        self._on_apply(self.collect_values())

    def _on_ok(self) -> None:
        self._emit_apply()
        self.accept()


__all__ = ["GraphicsPreferencesDialog"]
