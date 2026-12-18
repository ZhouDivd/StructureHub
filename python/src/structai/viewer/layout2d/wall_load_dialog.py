"""Interactive modal dialog for DXF/PDF architectural wall automatic load assignment."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from structai.usm import UsmModel
from structai.viewer.layout2d.underlay import UnderlayDocument
from structai.viewer.layout2d.wall_load_assigner import (
    ArchWallLoadConfig,
    WallLoadPlan,
    plan_arch_wall_loads,
    suggest_arch_wall_layers,
)
from structai.viewer.layout2d.working_plane import WorkingPlane
from structai.viewer.themes import build_indicator_qss, get_theme_tokens


def _dialog_qss(light_theme: bool) -> str:
    tokens = get_theme_tokens(light_theme)
    return (
        f"QDialog {{ background-color: {tokens['bg_window']}; color: {tokens['text_primary']}; }}"
        f"QGroupBox {{ border: 1px solid {tokens['border']}; border-radius: 6px; "
        f"margin-top: 8px; padding-top: 10px; font-weight: 600; color: {tokens['accent']}; }}"
        f"QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; }}"
        + build_indicator_qss(light=light_theme)
    )


class WallLoadAssignDialog(QDialog):
    """Configure, preview (beam vs slab), and apply architectural wall loads."""

    previewUpdated = Signal(object)  # WallLoadPlan | None

    def __init__(
        self,
        model: UsmModel,
        underlay: UnderlayDocument,
        plane: WorkingPlane,
        *,
        on_preview: Callable[[WallLoadPlan | None], None] | None = None,
        light_theme: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._model = model
        self._underlay = underlay
        self._plane = plane
        self._on_preview = on_preview
        self._last_plan: WallLoadPlan | None = None
        self._last_config: ArchWallLoadConfig | None = None

        self.setWindowTitle("建筑墙体自动导荷 (DXF/PDF)")
        self.resize(640, 620)
        self.setStyleSheet(_dialog_qss(light_theme))

        root = QVBoxLayout(self)
        root.setSpacing(8)

        hint = QLabel(
            f"当前工作面: {plane.name} | 规则：平行且距梁轴线 ≤ 阈值 → 梁线荷载；"
            "> 阈值或正交穿梁 → 板上线荷载 (YJK ElementKind=65)",
            self,
        )
        hint.setWordWrap(True)
        root.addWidget(hint)

        # 1. Layer checklist
        layer_box = QGroupBox("选择建筑墙底图图层", self)
        layer_lay = QVBoxLayout(layer_box)
        layer_btn_row = QHBoxLayout()
        btn_suggest = QPushButton("智能推荐", layer_box)
        btn_all = QPushButton("全选", layer_box)
        btn_none = QPushButton("全不选", layer_box)
        btn_suggest.clicked.connect(self._select_suggested_layers)
        btn_all.clicked.connect(lambda: self._set_all_layers(True))
        btn_none.clicked.connect(lambda: self._set_all_layers(False))
        layer_btn_row.addWidget(btn_suggest)
        layer_btn_row.addWidget(btn_all)
        layer_btn_row.addWidget(btn_none)
        layer_btn_row.addStretch(1)
        layer_lay.addLayout(layer_btn_row)

        self.layer_list = QListWidget(layer_box)
        self.layer_list.setMaximumHeight(115)
        suggested = set(suggest_arch_wall_layers(underlay))
        for name in sorted(underlay.layers):
            st = underlay.layers[name]
            if st.segment_count <= 0:
                continue
            item = QListWidgetItem(f"{name}  ({st.segment_count} 段)", self.layer_list)
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if name in suggested else Qt.CheckState.Unchecked
            )
        layer_lay.addWidget(self.layer_list)
        root.addWidget(layer_box)

        # 2. Parameters
        param_box = QGroupBox("墙体荷载与识别参数", self)
        form = QFormLayout(param_box)

        self.unit_weight_spin = QDoubleSpinBox(param_box)
        self.unit_weight_spin.setRange(1.0, 30.0)
        self.unit_weight_spin.setValue(7.5)
        self.unit_weight_spin.setSuffix(" kN/m³")

        self.plaster_spin = QDoubleSpinBox(param_box)
        self.plaster_spin.setRange(0.0, 5.0)
        self.plaster_spin.setSingleStep(0.05)
        self.plaster_spin.setValue(0.35)
        self.plaster_spin.setSuffix(" kN/m²")

        self.opening_spin = QDoubleSpinBox(param_box)
        self.opening_spin.setRange(0.2, 1.0)
        self.opening_spin.setSingleStep(0.05)
        self.opening_spin.setValue(0.85)

        self.beam_tol_spin = QSpinBox(param_box)
        self.beam_tol_spin.setRange(0, 2000)
        self.beam_tol_spin.setSingleStep(50)
        self.beam_tol_spin.setValue(500)
        self.beam_tol_spin.setSuffix(" mm")

        thick_row = QHBoxLayout()
        self.min_thick_spin = QSpinBox(param_box)
        self.min_thick_spin.setRange(40, 400)
        self.min_thick_spin.setValue(80)
        self.min_thick_spin.setSuffix(" mm")
        self.max_thick_spin = QSpinBox(param_box)
        self.max_thick_spin.setRange(100, 800)
        self.max_thick_spin.setValue(350)
        self.max_thick_spin.setSuffix(" mm")
        thick_row.addWidget(self.min_thick_spin)
        thick_row.addWidget(QLabel("~", param_box))
        thick_row.addWidget(self.max_thick_spin)

        self.angle_spin = QDoubleSpinBox(param_box)
        self.angle_spin.setRange(1.0, 45.0)
        self.angle_spin.setValue(15.0)
        self.angle_spin.setSuffix(" °")

        self.pattern_combo = QComboBox(param_box)
        pats = [lp.id for lp in model.load_patterns] or ["DEAD", "LIVE"]
        if "DEAD" not in pats:
            pats.insert(0, "DEAD")
        self.pattern_combo.addItems(pats)

        self.deduct_height_check = QCheckBox("自动扣减梁高/板厚 (净高计算)", param_box)
        self.deduct_height_check.setChecked(True)
        self.replace_auto_check = QCheckBox("覆盖上次自动识别的墙荷载（保留手工荷载）", param_box)
        self.replace_auto_check.setChecked(True)

        form.addRow("砌体容重 γ:", self.unit_weight_spin)
        form.addRow("双面抹灰面重:", self.plaster_spin)
        form.addRow("门窗洞口折减系数:", self.opening_spin)
        form.addRow("近梁导荷容差:", self.beam_tol_spin)
        form.addRow("识别墙厚范围:", thick_row)
        form.addRow("平行角度容差:", self.angle_spin)
        form.addRow("荷载工况:", self.pattern_combo)
        form.addRow("", self.deduct_height_check)
        form.addRow("", self.replace_auto_check)
        root.addWidget(param_box)

        # 3. Preview summary & table
        self.summary_label = QLabel("点击「预览分配」在 2D 图面上查看绿色(梁) / 橙色(板) 分配结果", self)
        root.addWidget(self.summary_label)

        self.preview_table = QTableWidget(0, 5, self)
        self.preview_table.setHorizontalHeaderLabels(
            ["归属", "目标构件", "墙厚(m)", "净高(m)", "线荷载(kN/m)"]
        )
        self.preview_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.preview_table.setMaximumHeight(150)
        root.addWidget(self.preview_table)

        # 4. Buttons
        btn_row = QHBoxLayout()
        self.preview_btn = QPushButton("预览分配", self)
        self.preview_btn.clicked.connect(self.run_preview)
        self.apply_btn = QPushButton("应用生成", self)
        self.apply_btn.clicked.connect(self._on_apply_clicked)
        self.cancel_btn = QPushButton("关闭", self)
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.preview_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.apply_btn)
        btn_row.addWidget(self.cancel_btn)
        root.addLayout(btn_row)

    def _set_all_layers(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.layer_list.count()):
            self.layer_list.item(i).setCheckState(state)

    def _select_suggested_layers(self) -> None:
        suggested = set(suggest_arch_wall_layers(self._underlay))
        for i in range(self.layer_list.count()):
            it = self.layer_list.item(i)
            it.setCheckState(
                Qt.CheckState.Checked
                if it.data(Qt.ItemDataRole.UserRole) in suggested
                else Qt.CheckState.Unchecked
            )

    def selected_layers(self) -> list[str]:
        out: list[str] = []
        for i in range(self.layer_list.count()):
            it = self.layer_list.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(str(it.data(Qt.ItemDataRole.UserRole)))
        return out

    def build_config(self) -> ArchWallLoadConfig:
        min_t = float(self.min_thick_spin.value()) * 0.001
        max_t = max(min_t + 0.01, float(self.max_thick_spin.value()) * 0.001)
        return ArchWallLoadConfig(
            layers=self.selected_layers(),
            unit_weight_kn_m3=float(self.unit_weight_spin.value()),
            plaster_kn_m2=float(self.plaster_spin.value()),
            opening_factor=float(self.opening_spin.value()),
            beam_snap_tol_m=float(self.beam_tol_spin.value()) * 0.001,
            parallel_angle_deg=float(self.angle_spin.value()),
            min_wall_thick_m=min_t,
            max_wall_thick_m=max_t,
            deduct_beam_slab_height=bool(self.deduct_height_check.isChecked()),
            pattern=self.pattern_combo.currentText().strip() or "DEAD",
            replace_existing_auto=bool(self.replace_auto_check.isChecked()),
        )

    def run_preview(self) -> WallLoadPlan:
        cfg = self.build_config()
        plan = plan_arch_wall_loads(self._model, self._underlay, self._plane, cfg)
        self._last_config = cfg
        self._last_plan = plan

        self.summary_label.setText(
            f"预览: 梁线荷载 {plan.beam_count} 段 | 板上线荷载 {plan.slab_count} 段 | "
            f"剪力墙跳过 {plan.skipped_shear_wall_count} 段 | 未匹配 {plan.unmatched_count} 段 | "
            f"合计总重 {plan.total_weight_kn:.1f} kN"
        )
        role_labels = {
            "beam": "梁线荷载",
            "slab": "板上线荷载",
            "skip_shear_wall": "结构墙跳过",
            "unmatched": "未匹配",
        }
        self.preview_table.setRowCount(0)
        for seg in plan.segments[:80]:
            row = self.preview_table.rowCount()
            self.preview_table.insertRow(row)
            assign_txt = role_labels.get(seg.assignment, seg.assignment)
            self.preview_table.setItem(row, 0, QTableWidgetItem(assign_txt))
            self.preview_table.setItem(row, 1, QTableWidgetItem(seg.target_id or "-"))
            self.preview_table.setItem(row, 2, QTableWidgetItem(f"{seg.thickness_m:.3f}"))
            self.preview_table.setItem(row, 3, QTableWidgetItem(f"{seg.net_height_m:.2f}"))
            self.preview_table.setItem(row, 4, QTableWidgetItem(f"{seg.load_kn_m:.2f}"))

        self.previewUpdated.emit(plan)
        if self._on_preview is not None:
            self._on_preview(plan)
        return plan

    def _on_apply_clicked(self) -> None:
        if self._last_plan is None:
            self.run_preview()
        self.accept()

    def result_payload(self) -> tuple[WallLoadPlan | None, ArchWallLoadConfig | None]:
        return (self._last_plan, self._last_config)


__all__ = ["WallLoadAssignDialog"]
