"""PySide6 interactive manual-operation workbench widgets and background QThread worker."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel
from structai.viewer.editor import RELEASE_PRESETS, RESTRAINT_PRESETS, Dof6


class BackgroundTaskWorker(QThread):
    """Execute blocking structural solvers/exporters safely off the Qt GUI thread."""

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            result = self._fn()
        except Exception as exc:  # pragma: no cover - surfaced cleanly via signal
            self.failed.emit(str(exc))
            return
        self.succeeded.emit(result)


class ManualOpsPanel(QWidget):
    """Three-tab interactive panel for manual editing, clipping/VTU, and solve/code-check."""

    code_row_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        self.tabs = QTabWidget(self)
        self.tabs.addTab(self._build_edit_tab(), "模型编辑 / Edit")
        self.tabs.addTab(self._build_clip_vtu_tab(), "剖切与 VTU")
        self.tabs.addTab(self._build_solve_tab(), "求解与校核")
        root.addWidget(self.tabs)

    # ------------------------------------------------------------------
    # Tab 1: Manual Edit
    # ------------------------------------------------------------------

    def _build_edit_tab(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        panel = QWidget(scroll)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        # Locate & visibility isolation
        vis_group = QGroupBox("对象定位与可见性 / Selection", panel)
        vis_layout = QVBoxLayout(vis_group)

        search_row = QHBoxLayout()
        self.search_edit = QLineEdit(vis_group)
        self.search_edit.setPlaceholderText("输入杆件/节点/面 ID...")
        self.locate_btn = QPushButton("定位", vis_group)
        search_row.addWidget(self.search_edit, stretch=1)
        search_row.addWidget(self.locate_btn)
        vis_layout.addLayout(search_row)

        iso_row = QHBoxLayout()
        self.isolate_btn = QPushButton("隔离选中", vis_group)
        self.hide_btn = QPushButton("隐藏选中", vis_group)
        self.show_all_btn = QPushButton("显示全部", vis_group)
        iso_row.addWidget(self.isolate_btn)
        iso_row.addWidget(self.hide_btn)
        iso_row.addWidget(self.show_all_btn)
        vis_layout.addLayout(iso_row)

        sel_row = QHBoxLayout()
        sel_row.setSpacing(4)
        self.multi_select_btn = QPushButton("多选模式 (Ctrl)", vis_group)
        self.multi_select_btn.setCheckable(True)
        self.multi_select_btn.setToolTip("开启后左键单击自动追加/反选，也可随时按住 Ctrl + 左键多选")
        self.clear_sel_btn = QPushButton("清空选择", vis_group)
        self.selection_count_label = QLabel("已选: 0", vis_group)
        sel_row.addWidget(self.multi_select_btn)
        sel_row.addWidget(self.clear_sel_btn)
        sel_row.addWidget(self.selection_count_label)
        vis_layout.addLayout(sel_row)
        layout.addWidget(vis_group)

        # Geometry editing (nodes & members)
        geo_group = QGroupBox("几何节点与杆件编辑 / Geometry", panel)
        geo_layout = QVBoxLayout(geo_group)
        geo_layout.setSpacing(6)

        xyz_row = QHBoxLayout()
        xyz_row.setSpacing(4)
        self.node_x_spin = QDoubleSpinBox(geo_group)
        self.node_y_spin = QDoubleSpinBox(geo_group)
        self.node_z_spin = QDoubleSpinBox(geo_group)
        for prefix, sp in (("X:", self.node_x_spin), ("Y:", self.node_y_spin), ("Z:", self.node_z_spin)):
            sp.setRange(-10000.0, 10000.0)
            sp.setDecimals(3)
            sp.setSingleStep(0.5)
            sp.setPrefix(prefix)
            xyz_row.addWidget(sp)
        geo_layout.addLayout(xyz_row)

        node_btn_row = QHBoxLayout()
        node_btn_row.setSpacing(4)
        self.move_node_btn = QPushButton("移动节点", geo_group)
        self.add_node_btn = QPushButton("新增节点", geo_group)
        self.delete_node_btn = QPushButton("删除节点", geo_group)
        node_btn_row.addWidget(self.move_node_btn)
        node_btn_row.addWidget(self.add_node_btn)
        node_btn_row.addWidget(self.delete_node_btn)
        geo_layout.addLayout(node_btn_row)

        conn_row = QHBoxLayout()
        conn_row.setSpacing(4)
        self.member_i_edit = QLineEdit(geo_group)
        self.member_i_edit.setPlaceholderText("起点节点 ID")
        self.member_j_edit = QLineEdit(geo_group)
        self.member_j_edit.setPlaceholderText("终点节点 ID")
        conn_row.addWidget(self.member_i_edit)
        conn_row.addWidget(self.member_j_edit)
        geo_layout.addLayout(conn_row)

        mem_add_row = QHBoxLayout()
        mem_add_row.setSpacing(4)
        self.pick_connect_btn = QPushButton("视口点选连杆", geo_group)
        self.pick_connect_btn.setCheckable(True)
        self.pick_connect_btn.setToolTip("开启后在 3D 视口依次点击两个节点直接生成杆件")
        self.add_member_btn = QPushButton("新增杆件", geo_group)
        mem_add_row.addWidget(self.pick_connect_btn)
        mem_add_row.addWidget(self.add_member_btn)
        geo_layout.addLayout(mem_add_row)

        split_row = QHBoxLayout()
        split_row.setSpacing(4)
        self.split_segments_spin = QSpinBox(geo_group)
        self.split_segments_spin.setRange(2, 20)
        self.split_segments_spin.setValue(2)
        self.split_segments_spin.setSuffix(" 段")
        self.split_member_btn = QPushButton("打断杆件", geo_group)
        self.delete_member_btn = QPushButton("删除杆件", geo_group)
        split_row.addWidget(self.split_segments_spin)
        split_row.addWidget(self.split_member_btn)
        split_row.addWidget(self.delete_member_btn)
        geo_layout.addLayout(split_row)
        layout.addWidget(geo_group)

        # Section & role
        sec_group = QGroupBox("截面与角色指派 / Section & Role", panel)
        sec_form = QFormLayout(sec_group)
        self.edit_section_combo = QComboBox(sec_group)
        self.edit_section_combo.setEditable(True)
        self.edit_section_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.edit_role_combo = QComboBox(sec_group)
        self.edit_role_combo.addItem("(保持原角色)", "")
        for role_id, label in (
            ("column", "column (柱)"),
            ("beam", "beam (梁)"),
            ("brace", "brace (支撑)"),
            ("truss", "truss (桁架杆)"),
            ("other", "other (其他)"),
        ):
            self.edit_role_combo.addItem(label, role_id)
        self.apply_section_btn = QPushButton("应用截面/角色到选中杆件", sec_group)
        sec_form.addRow("截面:", self.edit_section_combo)
        sec_form.addRow("角色:", self.edit_role_combo)
        sec_form.addRow(self.apply_section_btn)
        layout.addWidget(sec_group)

        # Node restraints
        rest_group = QGroupBox("节点支座约束 / Support Restraint", panel)
        rest_layout = QVBoxLayout(rest_group)
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("预设:", rest_group))
        self.restraint_preset_combo = QComboBox(rest_group)
        for key, label in (
            ("FIXED", "刚接 FIXED (全约束)"),
            ("PINNED", "铰接 PINNED (U1,U2,U3)"),
            ("ROLLER_Z", "竖向支承 ROLLER_Z (U3)"),
            ("FREE", "自由 FREE (释放全部)"),
        ):
            self.restraint_preset_combo.addItem(label, key)
        self.restraint_preset_combo.currentIndexChanged.connect(self._on_restraint_preset_changed)
        preset_row.addWidget(self.restraint_preset_combo, stretch=1)
        rest_layout.addLayout(preset_row)

        dof_row = QHBoxLayout()
        self.dof_checks: dict[str, QCheckBox] = {}
        for idx, dof_name in enumerate(("Ux", "Uy", "Uz", "Rx", "Ry", "Rz")):
            cb = QCheckBox(dof_name, rest_group)
            cb.setChecked(True)
            self.dof_checks[dof_name] = cb
            dof_row.addWidget(cb)
        rest_layout.addLayout(dof_row)
        self.apply_restraint_btn = QPushButton("应用支座到选中节点", rest_group)
        rest_layout.addWidget(self.apply_restraint_btn)
        layout.addWidget(rest_group)

        # Member end releases
        rel_group = QGroupBox("杆端释放 / End Releases", panel)
        rel_layout = QVBoxLayout(rel_group)
        self.release_preset_combo = QComboBox(rel_group)
        for key, label in (
            ("FIXED_FIXED", "两端刚接 (FIXED_FIXED)"),
            ("PIN_PIN", "两端铰接 (PIN_PIN)"),
            ("PIN_I", "i 端铰接 (PIN_I)"),
            ("PIN_J", "j 端铰接 (PIN_J)"),
        ):
            self.release_preset_combo.addItem(label, key)
        rel_layout.addWidget(self.release_preset_combo)
        self.apply_release_btn = QPushButton("应用杆端释放到选中杆件", rel_group)
        rel_layout.addWidget(self.apply_release_btn)
        layout.addWidget(rel_group)

        # Point load
        load_group = QGroupBox("节点荷载 / Point Load (kN)", panel)
        load_form = QFormLayout(load_group)
        self.load_pattern_combo = QComboBox(load_group)
        self.load_pattern_combo.setEditable(True)
        for pat in ("DEAD", "LIVE", "WIND_X", "WIND_Y"):
            self.load_pattern_combo.addItem(pat, pat)

        self.fx_spin = QDoubleSpinBox(load_group)
        self.fy_spin = QDoubleSpinBox(load_group)
        self.fz_spin = QDoubleSpinBox(load_group)
        for sp in (self.fx_spin, self.fy_spin, self.fz_spin):
            sp.setRange(-100000.0, 100000.0)
            sp.setDecimals(2)
            sp.setSingleStep(5.0)
        self.fz_spin.setValue(-10.0)

        load_form.addRow("工况:", self.load_pattern_combo)
        load_form.addRow("Fx (kN):", self.fx_spin)
        load_form.addRow("Fy (kN):", self.fy_spin)
        load_form.addRow("Fz (kN):", self.fz_spin)

        load_btn_row = QHBoxLayout()
        self.apply_load_btn = QPushButton("施加点荷载", load_group)
        self.clear_load_btn = QPushButton("清除荷载", load_group)
        load_btn_row.addWidget(self.apply_load_btn)
        load_btn_row.addWidget(self.clear_load_btn)
        load_form.addRow(load_btn_row)
        layout.addWidget(load_group)

        # Session actions
        act_group = QGroupBox("编辑历史与保存 / History & Save", panel)
        act_layout = QHBoxLayout(act_group)
        self.undo_btn = QPushButton("撤销", act_group)
        self.redo_btn = QPushButton("重做", act_group)
        self.validate_btn = QPushButton("校验", act_group)
        self.save_usm_btn = QPushButton("保存 USM", act_group)
        act_layout.addWidget(self.undo_btn)
        act_layout.addWidget(self.redo_btn)
        act_layout.addWidget(self.validate_btn)
        act_layout.addWidget(self.save_usm_btn)
        layout.addWidget(act_group)

        layout.addStretch(1)
        scroll.setWidget(panel)
        return scroll

    # ------------------------------------------------------------------
    # Tab 2: Clip Box & VTU Viewer
    # ------------------------------------------------------------------

    def _build_clip_vtu_tab(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        panel = QWidget(scroll)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        clip_group = QGroupBox("三维盒体剖切 / 3D Clipping Box", panel)
        clip_layout = QVBoxLayout(clip_group)

        top_row = QHBoxLayout()
        self.clip_enable_check = QCheckBox("启用剖切", clip_group)
        self.reset_clip_btn = QPushButton("重置剖切", clip_group)
        top_row.addWidget(self.clip_enable_check)
        top_row.addStretch(1)
        top_row.addWidget(self.reset_clip_btn)
        clip_layout.addLayout(top_row)

        self.clip_spins: dict[str, QSpinBox] = {}
        clip_form = QFormLayout()
        for axis_key, label, default_val in (
            ("x_min", "X 下限 (%)", 0),
            ("x_max", "X 上限 (%)", 100),
            ("y_min", "Y 下限 (%)", 0),
            ("y_max", "Y 上限 (%)", 100),
            ("z_min", "Z 下限 (%)", 0),
            ("z_max", "Z 上限 (%)", 100),
        ):
            sp = QSpinBox(clip_group)
            sp.setRange(0, 100)
            sp.setValue(default_val)
            sp.setSingleStep(5)
            self.clip_spins[axis_key] = sp
            clip_form.addRow(label, sp)
        clip_layout.addLayout(clip_form)
        layout.addWidget(clip_group)

        style_group = QGroupBox("显示精细调节 / Render Style", panel)
        style_form = QFormLayout(style_group)
        self.line_width_spin = QDoubleSpinBox(style_group)
        self.line_width_spin.setRange(1.0, 12.0)
        self.line_width_spin.setDecimals(1)
        self.line_width_spin.setSingleStep(0.5)
        self.line_width_spin.setValue(4.5)

        self.area_opacity_slider = QSlider(Qt.Orientation.Horizontal, style_group)
        self.area_opacity_slider.setRange(0, 100)
        self.area_opacity_slider.setValue(55)

        self.show_all_labels_check = QCheckBox("显示全部构件数值", style_group)
        self.show_all_labels_check.setChecked(True)

        self.label_font_size_spin = QSpinBox(style_group)
        self.label_font_size_spin.setRange(6, 32)
        self.label_font_size_spin.setValue(10)
        self.label_font_size_spin.setSuffix(" pt")

        self.label_font_family_combo = QComboBox(style_group)
        for fam_key, fam_label in (
            ("arial", "Arial (无衬线)"),
            ("courier", "Courier (等宽)"),
            ("times", "Times (衬线)"),
        ):
            self.label_font_family_combo.addItem(fam_label, fam_key)

        self.export_scale_combo = QComboBox(style_group)
        for sc_val, sc_label in (
            (1, "1x (视口原始分辨率)"),
            (2, "2x (高清 · 推荐)"),
            (3, "3x (超清 4K)"),
        ):
            self.export_scale_combo.addItem(sc_label, sc_val)
        self.export_scale_combo.setCurrentIndex(1)

        style_form.addRow("单线线宽:", self.line_width_spin)
        style_form.addRow("楼板透明度 (%):", self.area_opacity_slider)
        style_form.addRow("构件标注:", self.show_all_labels_check)
        style_form.addRow("标注字号:", self.label_font_size_spin)
        style_form.addRow("标注字体:", self.label_font_family_combo)
        style_form.addRow("导出清晰度:", self.export_scale_combo)
        layout.addWidget(style_group)

        vtu_group = QGroupBox("Abaqus VTU 局部应力查看 / VTU", panel)
        vtu_layout = QVBoxLayout(vtu_group)
        vtu_form = QFormLayout()
        self.vtu_scalar_combo = QComboBox(vtu_group)
        for key, label in (
            ("Mises_MPa", "Mises 应力 (MPa)"),
            ("PEEQ", "等效塑性应变 PEEQ"),
            ("U_mag_mm", "节点位移 U (mm)"),
        ):
            self.vtu_scalar_combo.addItem(label, key)
        vtu_form.addRow("物理场:", self.vtu_scalar_combo)
        vtu_layout.addLayout(vtu_form)

        vtu_btn_row = QHBoxLayout()
        self.load_vtu_btn = QPushButton("加载 Abaqus VTU...", vtu_group)
        self.exit_vtu_btn = QPushButton("返回整体模型", vtu_group)
        self.exit_vtu_btn.setEnabled(False)
        vtu_btn_row.addWidget(self.load_vtu_btn)
        vtu_btn_row.addWidget(self.exit_vtu_btn)
        vtu_layout.addLayout(vtu_btn_row)

        # Interactive Abaqus-style View Cut controls
        vtu_cut_row = QHBoxLayout()
        self.vtu_cut_enable_check = QCheckBox("启用剖切 (View Cut)", vtu_group)
        self.vtu_cut_invert_check = QCheckBox("反转 Flip", vtu_group)
        self.vtu_deform_check = QCheckBox("显示变形", vtu_group)
        self.vtu_deform_check.setChecked(False)
        vtu_cut_row.addWidget(self.vtu_cut_enable_check)
        vtu_cut_row.addWidget(self.vtu_cut_invert_check)
        vtu_cut_row.addWidget(self.vtu_deform_check)
        vtu_layout.addLayout(vtu_cut_row)

        cut_form = QFormLayout()
        self.vtu_cut_axis_combo = QComboBox(vtu_group)
        for ax_key, ax_label in (
            ("x", "X 平面 (YZ 纵剖)"),
            ("y", "Y 平面 (XZ 纵剖)"),
            ("z", "Z 平面 (XY 水平剖)"),
        ):
            self.vtu_cut_axis_combo.addItem(ax_label, ax_key)
        cut_form.addRow("剖切面:", self.vtu_cut_axis_combo)

        slider_row = QHBoxLayout()
        self.vtu_cut_slider = QSlider(Qt.Orientation.Horizontal, vtu_group)
        self.vtu_cut_slider.setRange(1, 99)
        self.vtu_cut_slider.setValue(50)
        self.vtu_cut_pos_label = QLabel("50%", vtu_group)
        self.vtu_cut_pos_label.setMinimumWidth(88)
        slider_row.addWidget(self.vtu_cut_slider, stretch=1)
        slider_row.addWidget(self.vtu_cut_pos_label)
        cut_form.addRow("剖切位置:", slider_row)
        vtu_layout.addLayout(cut_form)

        self.vtu_export_cuts_btn = QPushButton("离线导出四向剖切图 (Full + X/Y/Z)...", vtu_group)
        self.vtu_export_cuts_btn.setEnabled(False)
        vtu_layout.addWidget(self.vtu_export_cuts_btn)

        layout.addWidget(vtu_group)

        layout.addStretch(1)
        scroll.setWidget(panel)
        return scroll

    # ------------------------------------------------------------------
    # Tab 3: Solve, Code Check & Calculation Book
    # ------------------------------------------------------------------

    def _build_solve_tab(self) -> QWidget:
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        wf_group = QGroupBox("工程分析与报告联动 / Workflows", panel)
        wf_layout = QVBoxLayout(wf_group)

        row1 = QHBoxLayout()
        self.etabs_solve_btn = QPushButton("ETABS 分析求解", wf_group)
        self.handoff_btn = QPushButton("最不利节点下传", wf_group)
        row1.addWidget(self.etabs_solve_btn)
        row1.addWidget(self.handoff_btn)
        wf_layout.addLayout(row1)

        row2 = QHBoxLayout()
        self.abaqus_run_btn = QPushButton("运行 Abaqus 2025", wf_group)
        self.code_check_btn = QPushButton("GB 规范校核", wf_group)
        self.report_btn = QPushButton("生成计算书", wf_group)
        row2.addWidget(self.abaqus_run_btn)
        row2.addWidget(self.code_check_btn)
        row2.addWidget(self.report_btn)
        wf_layout.addLayout(row2)
        layout.addWidget(wf_group)

        tbl_group = QGroupBox("规范校核明细 (点击行定位构件)", panel)
        tbl_layout = QVBoxLayout(tbl_group)
        self.code_table = QTableWidget(0, 4, tbl_group)
        self.code_table.setHorizontalHeaderLabels(["构件 ID", "截面/类型", "控制比", "状态"])
        self.code_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.code_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.code_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.code_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.code_table.cellClicked.connect(self._on_code_table_clicked)
        tbl_layout.addWidget(self.code_table)
        layout.addWidget(tbl_group, stretch=1)

        return panel

    # ------------------------------------------------------------------
    # Internal Helpers & Sync
    # ------------------------------------------------------------------

    def _on_restraint_preset_changed(self) -> None:
        key = str(self.restraint_preset_combo.currentData() or "FIXED")
        flags = RESTRAINT_PRESETS.get(key, RESTRAINT_PRESETS["FIXED"])
        for cb, flag in zip(self.dof_checks.values(), flags, strict=True):
            cb.setChecked(flag)

    def current_restraint_dof6(self) -> Dof6:
        """Return the 6-DOF restraint tuple currently checked in the UI."""
        keys = ("Ux", "Uy", "Uz", "Rx", "Ry", "Rz")
        return (
            self.dof_checks[keys[0]].isChecked(),
            self.dof_checks[keys[1]].isChecked(),
            self.dof_checks[keys[2]].isChecked(),
            self.dof_checks[keys[3]].isChecked(),
            self.dof_checks[keys[4]].isChecked(),
            self.dof_checks[keys[5]].isChecked(),
        )

    def current_release_pair(self) -> tuple[Dof6, Dof6]:
        """Return the ``(releases_i, releases_j)`` tuple for the selected release preset."""
        key = str(self.release_preset_combo.currentData() or "FIXED_FIXED")
        return RELEASE_PRESETS.get(key, RELEASE_PRESETS["FIXED_FIXED"])

    def sync_from_model(self, model: UsmModel | None) -> None:
        """Populate section and load-pattern dropdowns from ``model``."""
        current_sec = self.edit_section_combo.currentText()
        self.edit_section_combo.clear()
        self.load_pattern_combo.clear()
        if model is not None:
            for sec in model.sections:
                self.edit_section_combo.addItem(sec.id, sec.id)
            if current_sec and self.edit_section_combo.findText(current_sec) >= 0:
                self.edit_section_combo.setCurrentText(current_sec)
            patterns = [lp.id for lp in model.load_patterns] or ["DEAD", "LIVE", "WIND_X"]
            for pat in patterns:
                self.load_pattern_combo.addItem(pat, pat)
        else:
            for pat in ("DEAD", "LIVE", "WIND_X"):
                self.load_pattern_combo.addItem(pat, pat)

    def populate_code_table(self, code_report: Any) -> None:
        """Populate ``code_table`` sorted descending by ``governing_ratio``."""
        rows: list[tuple[str, str, float, str]] = []
        for sc in getattr(code_report, "steel_checks", []):
            rows.append(
                (
                    str(sc.member_id),
                    f"{sc.section_id} ({sc.role})",
                    float(sc.governing_ratio),
                    str(getattr(sc.status, "value", sc.status)),
                )
            )
        for rc in getattr(code_report, "rc_checks", []):
            rows.append(
                (
                    str(rc.member_id),
                    f"{rc.section_id} ({rc.role})",
                    float(rc.governing_ratio),
                    str(getattr(rc.status, "value", rc.status)),
                )
            )
        rows.sort(key=lambda item: item[2], reverse=True)

        self.code_table.setRowCount(len(rows))
        for r_idx, (mid, desc, ratio, status) in enumerate(rows):
            self.code_table.setItem(r_idx, 0, QTableWidgetItem(mid))
            self.code_table.setItem(r_idx, 1, QTableWidgetItem(desc))
            ratio_item = QTableWidgetItem(f"{ratio:.3f}")
            ratio_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.code_table.setItem(r_idx, 2, ratio_item)

            st_item = QTableWidgetItem(status)
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if status == "FAIL":
                st_item.setBackground(QColor("#991b1b"))
                st_item.setForeground(QColor("#ffffff"))
            elif status == "WARN":
                st_item.setBackground(QColor("#92400e"))
                st_item.setForeground(QColor("#ffffff"))
            else:
                st_item.setBackground(QColor("#166534"))
                st_item.setForeground(QColor("#ffffff"))
            self.code_table.setItem(r_idx, 3, st_item)

    def _on_code_table_clicked(self, row: int, _col: int) -> None:
        item = self.code_table.item(row, 0)
        if item is not None:
            self.code_row_selected.emit(item.text())


__all__ = ["BackgroundTaskWorker", "ManualOpsPanel"]
