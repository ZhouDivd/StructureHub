"""PySide6 interactive YJK 8.1 complete pre-processing parameter dialog."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from structai.yjk.params import (
    YJK_CONSTRUCTION_SIMS,
    YJK_DAMPING_MODES,
    YJK_DETAILING_GRADE_ADJUSTS,
    YJK_ECCENTRICITY_METHODS,
    YJK_EIGEN_TYPES,
    YJK_ELASTIC_SLAB_LOAD_METHODS,
    YJK_MEMBRANE_TYPES,
    YJK_RIGID_DIAPHRAGM_MODES,
    YJK_SEISMIC_GRADES,
    YJK_SEISMIC_INTENSITIES,
    YJK_SITE_CLASSES,
    YJK_STEEL_GRADES,
    YJK_STRUCTURE_MATERIALS,
    YJK_STRUCTURE_SYSTEMS,
    YJK_WIND_ROUGHNESS,
    YjkPreprocessParams,
    compute_gb50011_seismic_params,
    load_yjk_params,
    save_yjk_params,
)

_CONCRETE_GRADES = ["C20", "C25", "C30", "C35", "C40", "C45", "C50", "C55", "C60", "C65", "C70", "C75", "C80"]
_REBAR_GRADES = ["HPB300", "HRB335", "HRB400", "HRB500"]


def _make_dspin(
    lo: float,
    hi: float,
    step: float,
    decimals: int = 2,
    suffix: str = "",
) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(lo, hi)
    box.setSingleStep(step)
    box.setDecimals(decimals)
    if suffix:
        box.setSuffix(suffix)
    return box


def _make_ispin(lo: int, hi: int, suffix: str = "") -> QSpinBox:
    box = QSpinBox()
    box.setRange(lo, hi)
    if suffix:
        box.setSuffix(suffix)
    return box


def _make_combo(items: list[tuple[Any, str]]) -> QComboBox:
    combo = QComboBox()
    for val, label in items:
        combo.addItem(label, val)
    return combo


def _select_combo_data(combo: QComboBox, target: Any) -> None:
    idx = combo.findData(target)
    if idx >= 0:
        combo.setCurrentIndex(idx)


def _scroll_tab(tab_widget: QTabWidget, title: str) -> QFormLayout:
    scroll = QScrollArea(tab_widget)
    scroll.setWidgetResizable(True)
    container = QWidget(scroll)
    form = QFormLayout(container)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
    form.setVerticalSpacing(7)
    form.setHorizontalSpacing(12)
    scroll.setWidget(container)
    tab_widget.addTab(scroll, title)
    return form


def _populate_kv_table(table: QTableWidget, data: dict[int, str]) -> None:
    table.setRowCount(0)
    for k in sorted(data):
        row = table.rowCount()
        table.insertRow(row)
        table.setItem(row, 0, QTableWidgetItem(str(k)))
        table.setItem(row, 1, QTableWidgetItem(str(data[k])))


def _collect_kv_table(table: QTableWidget) -> dict[int, str]:
    out: dict[int, str] = {}
    for row in range(table.rowCount()):
        k_item = table.item(row, 0)
        v_item = table.item(row, 1)
        if k_item is None:
            continue
        k_txt = k_item.text().strip()
        if not k_txt:
            continue
        try:
            key = int(k_txt)
        except ValueError:
            continue
        val = v_item.text().strip() if v_item is not None else ""
        out[key] = val
    return out


def _collect_widget_search_text(widget: QWidget) -> str:
    """Gather searchable text from a widget and its descendants."""
    parts: list[str] = []
    for node in [widget, *widget.findChildren(QWidget)]:
        tip = node.toolTip().strip()
        if tip:
            parts.append(tip)
        if isinstance(node, (QLabel, QCheckBox, QPushButton)):
            txt = node.text().strip()
            if txt:
                parts.append(txt)
        elif isinstance(node, QGroupBox):
            title = node.title().strip()
            if title:
                parts.append(title)
        elif isinstance(node, QComboBox):
            for idx in range(node.count()):
                txt = node.itemText(idx).strip()
                if txt:
                    parts.append(txt)
        elif isinstance(node, (QSpinBox, QDoubleSpinBox)):
            for val in (node.prefix(), node.suffix(), node.specialValueText()):
                if val.strip():
                    parts.append(val.strip())
        elif isinstance(node, QTableWidget):
            for col in range(node.columnCount()):
                hdr = node.horizontalHeaderItem(col)
                if hdr is not None and hdr.text().strip():
                    parts.append(hdr.text().strip())
            for r in range(node.rowCount()):
                for c in range(node.columnCount()):
                    cell = node.item(r, c)
                    if cell is not None and cell.text().strip():
                        parts.append(cell.text().strip())
    return " ".join(parts).lower()


def _token_matches(token: str, haystack: str) -> bool:
    if token in haystack:
        return True
    if len(token) < 2:
        return False
    max_span = len(token) + 2
    start = 0
    first_ch = token[0]
    while True:
        first = haystack.find(first_ch, start)
        if first < 0:
            return False
        pos = first
        matched = True
        for ch in token[1:]:
            nxt = haystack.find(ch, pos + 1)
            if nxt < 0 or (nxt - first + 1) > max_span:
                matched = False
                break
            pos = nxt
        if matched:
            return True
        start = first + 1


def _matches_search(haystack: str, query: str) -> bool:
    tokens = [tok for tok in query.lower().split() if tok]
    return all(_token_matches(tok, haystack) for tok in tokens)


def _filter_layout(layout: QLayout, query: str) -> int:
    """Recursively filter form/box/grid layout rows and return match count."""
    if isinstance(layout, QFormLayout):
        matches = 0
        for row in range(layout.rowCount()):
            row_widgets: list[QWidget] = []
            for role in (
                QFormLayout.ItemRole.LabelRole,
                QFormLayout.ItemRole.FieldRole,
                QFormLayout.ItemRole.SpanningRole,
            ):
                item = layout.itemAt(row, role)
                if item is not None and item.widget() is not None:
                    row_widgets.append(item.widget())
            if not row_widgets:
                continue

            group_boxes = [w for w in row_widgets if isinstance(w, QGroupBox)]
            if group_boxes:
                sub_matches = sum(_filter_container(gb, query) for gb in group_boxes)
                visible = (not query) or (sub_matches > 0)
                for gb in group_boxes:
                    gb.setVisible(visible)
                layout.setRowVisible(row, visible)
                if query:
                    matches += sub_matches
                continue

            if not query:
                layout.setRowVisible(row, True)
                continue

            haystack = " ".join(_collect_widget_search_text(w) for w in row_widgets)
            matched = _matches_search(haystack, query)
            layout.setRowVisible(row, matched)
            if matched:
                matches += 1
        return matches

    matches = 0
    for idx in range(layout.count()):
        item = layout.itemAt(idx)
        if item is None:
            continue
        sub_layout = item.layout()
        if sub_layout is not None:
            matches += _filter_layout(sub_layout, query)
            continue
        w = item.widget()
        if w is None:
            continue
        if isinstance(w, QGroupBox):
            sub_matches = _filter_container(w, query)
            w.setVisible((not query) or (sub_matches > 0))
            if query:
                matches += sub_matches
        elif w.property("_search_unit"):
            if not query:
                w.setVisible(True)
            else:
                matched = _matches_search(_collect_widget_search_text(w), query)
                w.setVisible(matched)
                if matched:
                    matches += 1
        elif w.layout() is not None:
            matches += _filter_container(w, query)
        else:
            if not query:
                w.setVisible(True)
            else:
                matched = _matches_search(_collect_widget_search_text(w), query)
                w.setVisible(matched)
                if matched:
                    matches += 1
    return matches


def _filter_container(container: QWidget, query: str) -> int:
    """Filter a tab page or container widget by ``query`` and return match count."""
    target = container
    if isinstance(container, QScrollArea) and container.widget() is not None:
        target = container.widget()
    layout = target.layout()
    if layout is None:
        return 0
    return _filter_layout(layout, query)


class YjkPreprocessDialog(QDialog):
    """Complete 8-tab dialog for manually configuring YJK 8.1 pre-processing parameters."""

    def __init__(
        self,
        initial_params: YjkPreprocessParams | dict[str, Any] | str | Path | None = None,
        *,
        on_apply: Callable[[YjkPreprocessParams], None] | None = None,
        default_json_dir: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("YJK 8.1 完整前处理计算参数")
        self.resize(840, 640)
        self._on_apply = on_apply
        self._default_dir = str(default_json_dir or ".")
        initial = (
            YjkPreprocessParams.from_input(initial_params)
            if initial_params is not None
            else YjkPreprocessParams()
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        intro = QLabel(
            "完整覆盖 YJK 8.1 前处理计算参数（总体控制、抗震等级与参数、风荷载与刚度、内力调整、"
            "材料配筋、荷载组合、地下室土水约束及原始 YDB 键值）；修改后点「确定 / 返回」即可生效。"
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("搜索参数（如 阻尼 / 偏心 / 刚性板 / 振型 / 折减）...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._on_search_changed)
        root.addWidget(self.search_edit)

        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(8)

        self.nav_list = QListWidget(self)
        self.nav_list.setFixedWidth(164)
        self.nav_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body_row.addWidget(self.nav_list)

        self.tabs = QTabWidget(self)
        self.tabs.tabBar().hide()
        body_row.addWidget(self.tabs, 1)
        root.addLayout(body_row, 1)

        # --- Tab 1: 总体与计算控制 ---
        f1 = _scroll_tab(self.tabs, "1. 总体与控制")
        self.structure_system_combo = _make_combo(YJK_STRUCTURE_SYSTEMS)
        self.structure_material_combo = _make_combo(YJK_STRUCTURE_MATERIALS)
        self.construction_sim_combo = _make_combo(YJK_CONSTRUCTION_SIMS)
        self.construction_step_spin = _make_dspin(1.0, 50.0, 1.0, 0, " 层")
        self.basement_floors_spin = _make_ispin(0, 20, " 层")
        self.fixed_story_spin = _make_ispin(0, 50, " 层")
        self.podium_floors_spin = _make_ispin(0, 30, " 层")
        self.transfer_story_spin = _make_ispin(0, 100, " 层")
        self.strengthened_story_spin = _make_ispin(0, 100, " 层")
        self.base_elev_auto_check = QCheckBox("自动取模型底层底标高（取消勾选可手动覆盖 ID 109）")
        self.base_elev_spin = _make_dspin(-100.0, 100.0, 0.5, 3, " m")
        self.base_elev_auto_check.toggled.connect(lambda auto: self.base_elev_spin.setEnabled(not auto))
        self.calc_wind_check = QCheckBox("计算风荷载")
        self.calc_seismic_check = QCheckBox("计算水平地震作用 (ID 120)")
        self.use_general_code_check = QCheckBox("执行通用规范 (ID 126)")
        self.use_gb50010_2024_check = QCheckBox("执行《混凝土结构设计标准》2024 (ID 131)")
        self.rigid_diaphragm_check = QCheckBox("全楼采用强制刚性楼板假定 (60301 快捷覆写)")
        self.rigid_diaphragm_mode_combo = _make_combo(YJK_RIGID_DIAPHRAGM_MODES)
        self.basement_rigid_diaphragm_check = QCheckBox("地下室楼板强制采用刚性楼板假定 (ID 638)")
        self.horiz_angle_spin = _make_dspin(-360.0, 360.0, 15.0, 2, " °")
        self.coupling_ratio_spin = _make_dspin(1.0, 12.0, 0.5, 2)
        self.coupling_conc_same_wall_check = QCheckBox("普通梁连梁砼等级默认同墙 (ID 119)")
        self.wall_mesh_spin = _make_dspin(0.2, 10.0, 0.1, 2, " m")
        self.slab_mesh_spin = _make_dspin(0.2, 10.0, 0.1, 2, " m")
        self.short_wall_auto_mesh_check = QCheckBox("短墙肢自动加密 (ID 640)")
        self.elastic_slab_load_combo = _make_combo(YJK_ELASTIC_SLAB_LOAD_METHODS)
        self.membrane_type_combo = _make_combo(YJK_MEMBRANE_TYPES)
        self.beam_end_rigid_check = QCheckBox("考虑梁端刚域 (ID 609)")
        self.col_end_rigid_check = QCheckBox("考虑柱端刚域 (ID 650)")
        self.mid_span_node_slave_check = QCheckBox("墙梁跨中节点作为刚性楼板从节点 (ID 639)")
        self.beam_elastic_slab_compat_check = QCheckBox("梁与弹性板变形协调 (ID 646)")
        self.elastic_slab_beam_offset_check = QCheckBox("弹性板与梁协调时考虑梁向下相对偏移 (ID 649)")
        self.auto_multi_tower_check = QCheckBox("自动划分多塔 (ID 626)")
        self.multi_tower_ignore_base_check = QCheckBox("自动划分不考虑地下室 (ID 636)")
        self.multi_tower_ref_story_spin = _make_ispin(0, 200, " 层")
        self.calc_hollow_slab_check = QCheckBox("计算现浇空心板 (ID 645)")
        self.calc_unreduced_disp_check = QCheckBox("增加计算连梁刚度不折减地震位移 (ID 643)")
        self.output_node_disp_check = QCheckBox("输出节点位移 (ID 624)")
        self.deduct_bw_col_wt_check = QCheckBox("梁墙自重扣除与柱重叠部分 (ID 651)")
        self.deduct_slab_bw_wt_check = QCheckBox("楼板自重扣除与梁墙重叠部分 (ID 659)")
        self.seismic_all_slab6_check = QCheckBox("地震内力按全楼弹性板6计算 (ID 660)")
        self.portal_frame_2d_check = QCheckBox("门式刚架按平面结构方式计算 (ID 685)")
        self.solver_steps_spin = _make_ispin(1, 200)
        self.solver_iter_spin = _make_ispin(1, 200)
        self.solver_disp_tol_spin = _make_dspin(0.00001, 0.1, 0.0005, 5)
        self.solver_force_tol_spin = _make_dspin(0.00001, 0.1, 0.0005, 5)

        f1.addRow("结构体系 (ID 101):", self.structure_system_combo)
        f1.addRow("结构材料 (ID 103):", self.structure_material_combo)
        f1.addRow("恒荷载施工模拟 (ID 601):", self.construction_sim_combo)
        f1.addRow("施工模拟加载层步长 (ID 128):", self.construction_step_spin)
        f1.addRow("地下室层数 (ID 104):", self.basement_floors_spin)
        f1.addRow("嵌固端所在层号 (ID 105):", self.fixed_story_spin)
        f1.addRow("裙房层数 (ID 106):", self.podium_floors_spin)
        f1.addRow("转换层所在层号 (ID 107):", self.transfer_story_spin)
        f1.addRow("加强层所在层号 (ID 108):", self.strengthened_story_spin)
        f1.addRow("底层基础底标高模式:", self.base_elev_auto_check)
        f1.addRow("与基础相连最大底标高 (ID 109):", self.base_elev_spin)
        f1.addRow("荷载与规范开关:", self.calc_wind_check)
        f1.addRow("", self.calc_seismic_check)
        f1.addRow("", self.use_general_code_check)
        f1.addRow("", self.use_gb50010_2024_check)
        f1.addRow("刚性楼板假定 (ID 606):", self.rigid_diaphragm_mode_combo)
        f1.addRow("", self.basement_rigid_diaphragm_check)
        f1.addRow("", self.rigid_diaphragm_check)
        f1.addRow("水平力与整体坐标夹角 (ID 622):", self.horiz_angle_spin)
        f1.addRow("连梁按墙元控制跨高比 (ID 629):", self.coupling_ratio_spin)
        f1.addRow("", self.coupling_conc_same_wall_check)
        f1.addRow("墙元 / 板元细分长度 (ID 605/637):", self._pair(self.wall_mesh_spin, self.slab_mesh_spin))
        f1.addRow("", self.short_wall_auto_mesh_check)
        f1.addRow("弹性板荷载计算方式 (ID 118):", self.elastic_slab_load_combo)
        f1.addRow("膜单元类型 (ID 657):", self.membrane_type_combo)
        f1.addRow("刚域与变形协调:", self.beam_end_rigid_check)
        f1.addRow("", self.col_end_rigid_check)
        f1.addRow("", self.mid_span_node_slave_check)
        f1.addRow("", self.beam_elastic_slab_compat_check)
        f1.addRow("", self.elastic_slab_beam_offset_check)
        f1.addRow("多塔与空心板:", self.auto_multi_tower_check)
        f1.addRow("", self.multi_tower_ignore_base_check)
        f1.addRow("可确定最多塔数参考层号 (ID 634):", self.multi_tower_ref_story_spin)
        f1.addRow("", self.calc_hollow_slab_check)
        f1.addRow("位移与自重扣除:", self.calc_unreduced_disp_check)
        f1.addRow("", self.output_node_disp_check)
        f1.addRow("", self.deduct_bw_col_wt_check)
        f1.addRow("", self.deduct_slab_bw_wt_check)
        f1.addRow("", self.seismic_all_slab6_check)
        f1.addRow("", self.portal_frame_2d_check)
        f1.addRow("分析加载步数 / 迭代上限:", self._pair(self.solver_steps_spin, self.solver_iter_spin))
        f1.addRow(
            "位移 / 荷载控制收敛精度:", self._pair(self.solver_disp_tol_spin, self.solver_force_tol_spin)
        )

        # --- Tab 2: 地震与抗震等级 ---
        f2 = _scroll_tab(self.tabs, "2. 地震与抗震等级")
        self.seismic_intensity_combo = _make_combo(YJK_SEISMIC_INTENSITIES)
        self.seismic_group_combo = _make_combo([(1, "第一组"), (2, "第二组"), (3, "第三组")])
        self.site_class_combo = _make_combo(YJK_SITE_CLASSES)
        self.auto_gb_seismic_btn = QPushButton("按烈度/分组/场地推算 Tg 与 α_max (GB 50011)")
        self.auto_gb_seismic_btn.clicked.connect(self._on_auto_gb_seismic)
        self.frame_grade_combo = _make_combo(YJK_SEISMIC_GRADES)
        self.steel_grade_combo = _make_combo(YJK_SEISMIC_GRADES)
        self.wall_grade_combo = _make_combo(YJK_SEISMIC_GRADES)
        self.detailing_adjust_combo = _make_combo(YJK_DETAILING_GRADE_ADJUSTS)
        self.eigen_type_combo = _make_combo(YJK_EIGEN_TYPES)
        self.modal_mode_combo = _make_combo([(0, "用户定义振型数 (0)"), (1, "程序自动确定振型数 (1)")])
        self.modal_count_spin = _make_ispin(3, 200, " 个")
        self.modal_mass_pct_spin = _make_dspin(50.0, 100.0, 5.0, 1, " %")
        self.max_modal_count_spin = _make_ispin(3, 500, " 个")
        self.tg_spin = _make_dspin(0.10, 1.50, 0.05, 2, " s")
        self.alpha_max_spin = _make_dspin(0.01, 1.50, 0.02, 3)
        self.alpha_rare_spin = _make_dspin(0.05, 3.00, 0.05, 2)
        self.vert_seismic_min_spin = _make_dspin(0.00, 1.00, 0.01, 2)
        self.period_red_spin = _make_dspin(0.50, 1.00, 0.05, 2)
        self.damping_mode_combo = _make_combo(YJK_DAMPING_MODES)
        self.damping_spin = _make_dspin(0.50, 15.00, 0.50, 2, " %")
        self.steel_damp_spin = _make_dspin(0.50, 15.00, 0.50, 2, " %")
        self.conc_damp_spin = _make_dspin(0.50, 15.00, 0.50, 2, " %")
        self.src_damp_spin = _make_dspin(0.50, 15.00, 0.50, 2, " %")
        self.live_mass_spin = _make_dspin(0.00, 1.00, 0.05, 2)
        self.eccentricity_check = QCheckBox("考虑偶然偏心 (ID 304)")
        self.ecc_x_spin = _make_dspin(0.00, 0.50, 0.01, 2)
        self.ecc_y_spin = _make_dspin(0.00, 0.50, 0.01, 2)
        self.ecc_method_combo = _make_combo(YJK_ECCENTRICITY_METHODS)
        self.bidir_torsion_check = QCheckBox("考虑双向地震作用 (ID 307)")
        self.auto_unfav_seis_check = QCheckBox("自动计算最不利地震方向的地震作用 (ID 317)")
        self.oblique_angle_spin = _make_dspin(0.0, 90.0, 15.0, 1, " °")
        self.oblique_count_spin = _make_ispin(0, 12, " 个")

        self.damping_mode_combo.currentIndexChanged.connect(self._sync_seismic_enable_states)
        self.modal_mode_combo.currentIndexChanged.connect(self._sync_seismic_enable_states)
        self.eccentricity_check.toggled.connect(self._sync_seismic_enable_states)

        f2.addRow("设防烈度 (ID 302):", self.seismic_intensity_combo)
        f2.addRow("设计地震分组 (ID 301):", self.seismic_group_combo)
        f2.addRow("建筑场地类别 (ID 303):", self.site_class_combo)
        f2.addRow("", self.auto_gb_seismic_btn)
        f2.addRow("特征周期 Tg (ID 312):", self.tg_spin)
        f2.addRow("多遇地震影响系数最大值 α_max (ID 313):", self.alpha_max_spin)
        f2.addRow("12层以下规则砼框架薄弱层/罕遇 α_max (ID 314):", self.alpha_rare_spin)
        f2.addRow("竖向地震作用系数底线值 (ID 320):", self.vert_seismic_min_spin)
        f2.addRow("砼框架抗震等级 (ID 701):", self.frame_grade_combo)
        f2.addRow("钢框架抗震等级 (ID 702):", self.steel_grade_combo)
        f2.addRow("剪力墙抗震等级 (ID 703):", self.wall_grade_combo)
        f2.addRow("抗震构造措施抗震等级 (ID 704):", self.detailing_adjust_combo)
        f2.addRow("特征值分析类型 (ID 324):", self.eigen_type_combo)
        f2.addRow("振型数确定方式 (ID 319):", self.modal_mode_combo)
        f2.addRow("用户定义振型数 (ID 308):", self.modal_count_spin)
        f2.addRow(
            "质量参与系数(%) / 最多振型数 (321/323):",
            self._pair(self.modal_mass_pct_spin, self.max_modal_count_spin),
        )
        f2.addRow("周期折减系数 (ID 310):", self.period_red_spin)
        f2.addRow("阻尼比确定方法 (ID 325):", self.damping_mode_combo)
        f2.addRow("全楼统一阻尼比 (ID 311):", self.damping_spin)
        f2.addRow(
            "按材料区分阻尼比 — 钢 / 混凝土 (330):",
            self._pair(self.steel_damp_spin, self.conc_damp_spin),
        )
        f2.addRow("按材料区分阻尼比 — 型钢混凝土 (330):", self.src_damp_spin)
        f2.addRow("活荷重力代表值组合系数 (ID 309):", self.live_mass_spin)
        f2.addRow(
            "斜交抗侧力角度 / 附加地震数 (322/315):",
            self._pair(self.oblique_angle_spin, self.oblique_count_spin),
        )
        f2.addRow("偶然偏心开关 (ID 304):", self.eccentricity_check)
        f2.addRow("偶然偏心 X / Y 比例 (ID 305/306):", self._pair(self.ecc_x_spin, self.ecc_y_spin))
        f2.addRow("偶然偏心计算方法 (ID 318):", self.ecc_method_combo)
        f2.addRow("双向与最不利方向:", self.bidir_torsion_check)
        f2.addRow("", self.auto_unfav_seis_check)

        # --- Tab 3: 风荷载与刚度 ---
        f3 = _scroll_tab(self.tabs, "3. 风荷载与刚度")
        self.wind_roughness_combo = _make_combo(YJK_WIND_ROUGHNESS)
        self.wind_pressure_spin = _make_dspin(0.00, 3.00, 0.05, 2, " kN/m²")
        self.wind_damping_spin = _make_dspin(0.50, 15.00, 0.50, 2, " %")
        self.period_x_spin = _make_dspin(0.01, 20.00, 0.05, 2, " s")
        self.period_y_spin = _make_dspin(0.01, 20.00, 0.05, 2, " s")
        self.wind_bearing_amp_spin = _make_dspin(0.50, 2.00, 0.05, 2)
        self.comfort_wind_spin = _make_dspin(0.00, 3.00, 0.05, 2, " kN/m²")
        self.comfort_damp_spin = _make_dspin(0.50, 15.00, 0.50, 2, " %")
        self.along_wind_check = QCheckBox("考虑顺风向风振 (ID 206)")
        self.auto_wind_wd_check = QCheckBox("自动计算结构宽深 (ID 272)")
        self.cross_wind_check = QCheckBox("考虑横向风振 (ID 273)")
        self.torsion_wind_check = QCheckBox("考虑扭转风振 (ID 274)")
        self.beam_stiff_amp_by_code_check = QCheckBox("梁刚度放大系数按《砼规》5.2.4 取值 (ID 630)")
        self.mid_beam_amp_spin = _make_dspin(1.00, 5.00, 0.10, 2)
        self.edge_beam_amp_spin = _make_dspin(1.00, 5.00, 0.10, 2)
        self.wall_creep_check = QCheckBox("竖向荷载砼墙轴向刚度考虑徐变收缩 (ID 122)")
        self.wall_axial_stiff_spin = _make_dspin(0.10, 2.00, 0.05, 2)
        self.coupling_stiff_spin = _make_dspin(0.10, 2.00, 0.05, 2)
        self.coupling_wind_stiff_spin = _make_dspin(0.10, 2.00, 0.05, 2)
        self.infill_wall_stiff_check = QCheckBox("考虑填充墙刚度 (ID 680)")
        self.stair_stiff_check = QCheckBox("结构计算时考虑楼梯刚度 (ID 641)")
        self.p_delta_check = QCheckBox("考虑 P-Δ 重力二阶效应 (ID 608)")
        self.p_delta_dead_spin = _make_dspin(0.50, 2.50, 0.05, 2)
        self.p_delta_live_spin = _make_dspin(0.50, 2.50, 0.05, 2)

        f3.addRow("地面粗糙度类别 (ID 201):", self.wind_roughness_combo)
        f3.addRow("修正后的基本风压 w0 (ID 202):", self.wind_pressure_spin)
        f3.addRow("风荷载计算用阻尼比 (ID 205):", self.wind_damping_spin)
        f3.addRow("结构 X / Y 向基本周期 (ID 203/204):", self._pair(self.period_x_spin, self.period_y_spin))
        f3.addRow("承载力设计风效应放大系数 (ID 255):", self.wind_bearing_amp_spin)
        f3.addRow("舒适度验算基本风压 / 阻尼比:", self._pair(self.comfort_wind_spin, self.comfort_damp_spin))
        f3.addRow("风振选项:", self.along_wind_check)
        f3.addRow("", self.auto_wind_wd_check)
        f3.addRow("", self.cross_wind_check)
        f3.addRow("", self.torsion_wind_check)
        f3.addRow("刚度与二阶效应:", self.beam_stiff_amp_by_code_check)
        f3.addRow(
            "中梁 / 边梁刚度放大上限 (ID 631/663):",
            self._pair(self.mid_beam_amp_spin, self.edge_beam_amp_spin),
        )
        f3.addRow(
            "地震 / 风下连梁刚度折减 (ID 610/611):",
            self._pair(self.coupling_stiff_spin, self.coupling_wind_stiff_spin),
        )
        f3.addRow("", self.wall_creep_check)
        f3.addRow("墙轴向刚度折减系数 (ID 123):", self.wall_axial_stiff_spin)
        f3.addRow("", self.infill_wall_stiff_check)
        f3.addRow("", self.stair_stiff_check)
        f3.addRow("", self.p_delta_check)
        f3.addRow(
            "P-Δ 恒 / 活荷载分项系数 (ID 652/653):",
            self._pair(self.p_delta_dead_spin, self.p_delta_live_spin),
        )

        # --- Tab 4: 内力调整与活载 ---
        f4 = _scroll_tab(self.tabs, "4. 内力调整与活载")
        self.shear_weight_check = QCheckBox("按规范进行剪重比调整 (ID 564)")
        self.beam_redist_spin = _make_dspin(0.50, 1.00, 0.05, 2)
        self.beam_torsion_spin = _make_dspin(0.10, 1.00, 0.05, 2)
        self.rebar_over_spin = _make_dspin(1.00, 2.00, 0.05, 2)
        self.weak_amp_spin = _make_dspin(1.00, 2.00, 0.05, 2)
        self.transfer_amp_spin = _make_dspin(0.50, 2.50, 0.05, 2)
        self.brace_angle_spin = _make_dspin(0.0, 89.0, 1.0, 1, " °")
        self.v02_min_spin = _make_dspin(0.00, 1.00, 0.05, 2)
        self.v02_max_spin = _make_dspin(1.00, 3.00, 0.10, 2)
        self.frame_beam_min_mom_spin = _make_dspin(0.10, 1.00, 0.05, 2)
        self.non_frame_beam_min_mom_spin = _make_dspin(0.10, 1.00, 0.05, 2)
        self.drift_unit_thresh_spin = _make_dspin(0.00000, 0.01000, 0.00005, 5)
        self.live_pattern_top_spin = _make_ispin(0, 200, " 层")

        f4.addRow("规范调整开关:", self.shear_weight_check)
        f4.addRow("梁端负弯矩调幅系数 (ID 501):", self.beam_redist_spin)
        f4.addRow("梁扭矩折减系数 (ID 503):", self.beam_torsion_spin)
        f4.addRow(
            "框梁 / 非框梁调幅跨中最小倍数:",
            self._pair(self.frame_beam_min_mom_spin, self.non_frame_beam_min_mom_spin),
        )
        f4.addRow("实配钢筋超配系数 (ID 508):", self.rebar_over_spin)
        f4.addRow("薄弱层地震内力放大系数 (ID 512):", self.weak_amp_spin)
        f4.addRow("转换构件(三四级)地震放大 (ID 513):", self.transfer_amp_spin)
        f4.addRow("0.2V0 最小 / 框剪上限倍数:", self._pair(self.v02_min_spin, self.v02_max_spin))
        f4.addRow("支撑按柱设计临界角 (ID 530):", self.brace_angle_spin)
        f4.addRow("位移比置 1 位移角阈值 (ID 541):", self.drift_unit_thresh_spin)
        f4.addRow("活荷载不利布置最高层号 (ID 403):", self.live_pattern_top_spin)

        # --- Tab 5: 材料与构造配筋 ---
        f5 = _scroll_tab(self.tabs, "5. 材料与构造配筋")
        self.col_conc_combo = _make_combo([(g, g) for g in _CONCRETE_GRADES])
        self.beam_conc_combo = _make_combo([(g, g) for g in _CONCRETE_GRADES])
        self.wall_conc_combo = _make_combo([(g, g) for g in _CONCRETE_GRADES])
        self.main_rebar_combo = _make_combo([(g, g) for g in _REBAR_GRADES])
        self.stirrup_rebar_combo = _make_combo([(g, g) for g in _REBAR_GRADES])
        self.steel_mat_combo = _make_combo(YJK_STEEL_GRADES)
        self.conc_weight_spin = _make_dspin(15.0, 35.0, 0.5, 2, " kN/m³")
        self.steel_weight_spin = _make_dspin(50.0, 90.0, 0.5, 2, " kN/m³")
        self.masonry_weight_spin = _make_dspin(10.0, 30.0, 0.5, 2, " kN/m³")
        self.light_conc_weight_spin = _make_dspin(10.0, 25.0, 0.5, 2, " kN/m³")
        self.steel_net_ratio_spin = _make_dspin(0.50, 1.00, 0.05, 2)
        self.beam_cover_spin = _make_ispin(10, 100, " mm")
        self.col_cover_spin = _make_ispin(10, 120, " mm")
        self.beam_stirrup_sp_spin = _make_ispin(50, 500, " mm")
        self.col_stirrup_sp_spin = _make_ispin(50, 500, " mm")
        self.wall_horiz_sp_spin = _make_ispin(50, 500, " mm")
        self.wall_vert_min_rho_spin = _make_dspin(0.10, 2.00, 0.05, 2, " %")
        self.wall_horiz_min_rho_spin = _make_dspin(0.10, 2.00, 0.05, 2, " %")
        self.flexural_axial_spin = _make_dspin(0.05, 1.00, 0.05, 2)

        f5.addRow("柱混凝土等级:", self.col_conc_combo)
        f5.addRow("梁混凝土等级:", self.beam_conc_combo)
        f5.addRow("剪力墙混凝土等级:", self.wall_conc_combo)
        f5.addRow("主筋级别 (柱/梁/墙):", self.main_rebar_combo)
        f5.addRow("箍筋级别 (柱/梁/墙):", self.stirrup_rebar_combo)
        f5.addRow("默认钢材牌号 (ID 802):", self.steel_mat_combo)
        f5.addRow(
            "混凝土 / 钢材容重 (ID 801/803):", self._pair(self.conc_weight_spin, self.steel_weight_spin)
        )
        f5.addRow(
            "砌体 / 轻骨料容重 (ID 804/805):",
            self._pair(self.masonry_weight_spin, self.light_conc_weight_spin),
        )
        f5.addRow("钢构件净毛面积比 (ID 807):", self.steel_net_ratio_spin)
        f5.addRow("梁 / 柱保护层厚度 (ID 709/710):", self._pair(self.beam_cover_spin, self.col_cover_spin))
        f5.addRow(
            "梁 / 柱箍筋间距 (ID 816/817):", self._pair(self.beam_stirrup_sp_spin, self.col_stirrup_sp_spin)
        )
        f5.addRow("墙水平分布筋最大间距 (ID 818):", self.wall_horiz_sp_spin)
        f5.addRow(
            "墙竖向 / 水平最小配筋率:", self._pair(self.wall_vert_min_rho_spin, self.wall_horiz_min_rho_spin)
        )
        f5.addRow("受弯按压弯控制轴压比 (ID 730):", self.flexural_axial_spin)

        # --- Tab 6: 荷载组合系数 ---
        f6 = _scroll_tab(self.tabs, "6. 荷载组合系数")
        self.importance_factor_spin = _make_dspin(0.80, 1.50, 0.05, 2)
        self.dead_gamma_spin = _make_dspin(0.90, 2.00, 0.05, 2)
        self.live_gamma_spin = _make_dspin(0.90, 2.00, 0.05, 2)
        self.live_psi_c_spin = _make_dspin(0.00, 1.00, 0.05, 2)
        self.live_psi_f_spin = _make_dspin(0.00, 1.00, 0.05, 2)
        self.live_psi_q_spin = _make_dspin(0.00, 1.00, 0.05, 2)
        self.live_life_factor_spin = _make_dspin(0.50, 1.50, 0.05, 2)
        self.wind_gamma_spin = _make_dspin(0.50, 2.00, 0.05, 2)
        self.wind_psi_c_spin = _make_dspin(0.00, 1.00, 0.05, 2)
        self.wind_psi_f_spin = _make_dspin(0.00, 1.00, 0.05, 2)
        self.wind_in_seis_check = QCheckBox("风荷载参与地震组合 (ID 908)")
        self.seismic_gamma_spin = _make_dspin(0.50, 2.00, 0.05, 2)
        self.gravity_gamma_spin = _make_dspin(0.50, 2.00, 0.05, 2)

        f6.addRow("结构重要性系数 γ0 (ID 901):", self.importance_factor_spin)
        f6.addRow("恒载 / 活载分项系数 (ID 902/903):", self._pair(self.dead_gamma_spin, self.live_gamma_spin))
        f6.addRow("活载组合值 ψc / 频遇值 ψf:", self._pair(self.live_psi_c_spin, self.live_psi_f_spin))
        f6.addRow(
            "活载准永久 ψq / 使用年限调整:", self._pair(self.live_psi_q_spin, self.live_life_factor_spin)
        )
        f6.addRow("风荷载分项系数 γw (ID 906):", self.wind_gamma_spin)
        f6.addRow("风载组合值 ψc / 频遇值 ψf:", self._pair(self.wind_psi_c_spin, self.wind_psi_f_spin))
        f6.addRow("地震组合选项:", self.wind_in_seis_check)
        f6.addRow(
            "重力荷载 / 水平地震分项系数:", self._pair(self.gravity_gamma_spin, self.seismic_gamma_spin)
        )

        # --- Tab 7: 地下室参数 ---
        f7 = _scroll_tab(self.tabs, "7. 地下室参数")
        self.soil_m_spin = _make_dspin(0.0, 500.0, 1.0, 2, " MN/m⁴")
        self.ext_wall_cover_spin = _make_ispin(15, 100, " mm")
        self.no_soil_floors_spin = _make_ispin(0, 20, " 层")
        self.backfill_weight_spin = _make_dspin(10.0, 25.0, 0.5, 2, " kN/m³")
        self.backfill_k0_spin = _make_dspin(0.00, 1.50, 0.05, 2)
        self.outdoor_elev_spin = _make_dspin(-50.0, 50.0, 0.1, 2, " m")
        self.groundwater_elev_spin = _make_dspin(-100.0, 50.0, 0.5, 2, " m")
        self.outdoor_surcharge_spin = _make_dspin(0.0, 200.0, 1.0, 2, " kN/m²")

        f7.addRow("土水平抗力比例系数 m (ID 1001):", self.soil_m_spin)
        f7.addRow("外墙分布筋保护层厚度 (ID 1002):", self.ext_wall_cover_spin)
        f7.addRow("扣除地面以下回填约束层数 (ID 1003):", self.no_soil_floors_spin)
        f7.addRow("回填土容重 (ID 1004):", self.backfill_weight_spin)
        f7.addRow("回填土侧压力系数 (ID 1006):", self.backfill_k0_spin)
        f7.addRow("室外地平标高 (ID 1005):", self.outdoor_elev_spin)
        f7.addRow("地下水位标高 (ID 1007):", self.groundwater_elev_spin)
        f7.addRow("室外地面附加荷载 (ID 1008):", self.outdoor_surcharge_spin)

        # --- Tab 8: 高级原始 YDB 键值 ---
        t8 = QWidget(self.tabs)
        l8 = QVBoxLayout(t8)
        l8.setSpacing(8)

        proj_sec = QWidget(t8)
        proj_sec.setProperty("_search_unit", True)
        proj_layout = QVBoxLayout(proj_sec)
        proj_layout.setContentsMargins(0, 0, 0, 0)
        proj_layout.setSpacing(6)
        proj_layout.addWidget(
            QLabel("tblProjectPara 原始覆盖（填写 YJK ID 与 ParaVal 字符串，优先于上面表单）:")
        )
        self.extra_proj_table = self._build_kv_table(["ProjectPara ID", "ParaVal"])
        proj_layout.addWidget(self.extra_proj_table, 1)
        proj_layout.addLayout(self._kv_buttons(self.extra_proj_table))
        l8.addWidget(proj_sec, 1)

        flr_sec = QWidget(t8)
        flr_sec.setProperty("_search_unit", True)
        flr_layout = QVBoxLayout(flr_sec)
        flr_layout.setContentsMargins(0, 0, 0, 0)
        flr_layout.setSpacing(6)
        flr_layout.addWidget(QLabel("tblStdFlrPara 全楼层覆盖（填写 Kind 编号与 ParaVal 字符串）:"))
        self.extra_flr_table = self._build_kv_table(["StdFlrPara Kind", "ParaVal"])
        flr_layout.addWidget(self.extra_flr_table, 1)
        flr_layout.addLayout(self._kv_buttons(self.extra_flr_table))
        l8.addWidget(flr_sec, 1)

        self.tabs.addTab(t8, "8. 原始键值覆盖")

        self._tab_titles: list[str] = [self.tabs.tabText(i) for i in range(self.tabs.count())]
        for title in self._tab_titles:
            self.nav_list.addItem(title)
        self.nav_list.setCurrentRow(0)
        self.nav_list.currentRowChanged.connect(self._on_nav_row_changed)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        # Bottom action buttons
        btn_row = QHBoxLayout()
        self.reset_btn = QPushButton("恢复默认", self)
        self.load_btn = QPushButton("导入 JSON...", self)
        self.save_btn = QPushButton("保存 JSON...", self)
        self.ok_btn = QPushButton("确定 / 返回", self)
        self.cancel_btn = QPushButton("取消", self)
        self.ok_btn.setDefault(True)

        self.reset_btn.clicked.connect(self._on_reset)
        self.load_btn.clicked.connect(self._on_load_json)
        self.save_btn.clicked.connect(self._on_save_json)
        self.ok_btn.clicked.connect(self._on_ok)
        self.cancel_btn.clicked.connect(self.reject)

        btn_row.addWidget(self.reset_btn)
        btn_row.addWidget(self.load_btn)
        btn_row.addWidget(self.save_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.ok_btn)
        btn_row.addWidget(self.cancel_btn)
        root.addLayout(btn_row)

        self.apply_params(initial)

    @staticmethod
    def _pair(left: QWidget, right: QWidget) -> QWidget:
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(left, 1)
        row.addWidget(right, 1)
        return holder

    def _build_kv_table(self, headers: list[str]) -> QTableWidget:
        tbl = QTableWidget(0, 2, self)
        tbl.setHorizontalHeaderLabels(headers)
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        return tbl

    def _kv_buttons(self, table: QTableWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        add_btn = QPushButton("+ 添加行", self)
        del_btn = QPushButton("- 删除选中行", self)
        add_btn.clicked.connect(lambda: table.insertRow(table.rowCount()))
        del_btn.clicked.connect(
            lambda: table.removeRow(table.currentRow()) if table.currentRow() >= 0 else None
        )
        row.addWidget(add_btn)
        row.addWidget(del_btn)
        row.addStretch(1)
        return row

    def _on_auto_gb_seismic(self) -> None:
        intensity = int(self.seismic_intensity_combo.currentData())
        group = int(self.seismic_group_combo.currentData())
        site = int(self.site_class_combo.currentData())
        tg_s, alpha_max, alpha_rare = compute_gb50011_seismic_params(intensity, group, site)
        self.tg_spin.setValue(tg_s)
        self.alpha_max_spin.setValue(alpha_max)
        self.alpha_rare_spin.setValue(alpha_rare)

    def _sync_seismic_enable_states(self) -> None:
        by_mat = int(self.damping_mode_combo.currentData() or 32501) == 32502
        self.damping_spin.setEnabled(not by_mat)
        self.steel_damp_spin.setEnabled(by_mat)
        self.conc_damp_spin.setEnabled(by_mat)
        self.src_damp_spin.setEnabled(by_mat)

        auto_modes = int(self.modal_mode_combo.currentData() or 0) == 1
        self.modal_count_spin.setEnabled(not auto_modes)
        self.modal_mass_pct_spin.setEnabled(auto_modes)
        self.max_modal_count_spin.setEnabled(auto_modes)

        ecc_on = bool(self.eccentricity_check.isChecked())
        self.ecc_x_spin.setEnabled(ecc_on)
        self.ecc_y_spin.setEnabled(ecc_on)
        self.ecc_method_combo.setEnabled(ecc_on)

    def apply_params(self, params: YjkPreprocessParams | dict[str, Any]) -> None:
        p = YjkPreprocessParams.from_input(params)

        # 1. General
        _select_combo_data(self.structure_system_combo, p.structure_system)
        _select_combo_data(self.structure_material_combo, p.structure_material)
        _select_combo_data(self.construction_sim_combo, p.construction_simulation)
        self.construction_step_spin.setValue(p.construction_load_step)
        self.basement_floors_spin.setValue(p.basement_floors)
        self.fixed_story_spin.setValue(p.fixed_story_no)
        self.podium_floors_spin.setValue(p.podium_floors)
        self.transfer_story_spin.setValue(p.transfer_story_no)
        self.strengthened_story_spin.setValue(p.strengthened_story_no)
        auto_elev = p.base_connect_max_elev_m is None
        self.base_elev_auto_check.setChecked(auto_elev)
        self.base_elev_spin.setEnabled(not auto_elev)
        self.base_elev_spin.setValue(p.base_connect_max_elev_m or 0.0)
        self.calc_wind_check.setChecked(p.calc_wind_load)
        self.calc_seismic_check.setChecked(p.calc_seismic_action)
        self.use_general_code_check.setChecked(p.use_general_code)
        self.use_gb50010_2024_check.setChecked(p.use_gb50010_2024)
        self.rigid_diaphragm_check.setChecked(p.rigid_diaphragm)
        _select_combo_data(self.rigid_diaphragm_mode_combo, p.rigid_diaphragm_mode)
        self.basement_rigid_diaphragm_check.setChecked(p.basement_rigid_diaphragm)
        self.horiz_angle_spin.setValue(p.horiz_force_angle_deg)
        self.coupling_ratio_spin.setValue(p.coupling_beam_span_height_ratio)
        self.coupling_conc_same_wall_check.setChecked(p.coupling_beam_conc_same_as_wall)
        self.wall_mesh_spin.setValue(p.wall_mesh_size_m)
        self.slab_mesh_spin.setValue(p.slab_mesh_size_m)
        self.short_wall_auto_mesh_check.setChecked(p.short_wall_auto_mesh)
        _select_combo_data(self.elastic_slab_load_combo, p.elastic_slab_load_method)
        _select_combo_data(self.membrane_type_combo, p.membrane_element_type)
        self.beam_end_rigid_check.setChecked(p.beam_end_rigid_zone)
        self.col_end_rigid_check.setChecked(p.col_end_rigid_zone)
        self.mid_span_node_slave_check.setChecked(p.mid_span_node_slave)
        self.beam_elastic_slab_compat_check.setChecked(p.beam_elastic_slab_compat)
        self.elastic_slab_beam_offset_check.setChecked(p.elastic_slab_beam_offset)
        self.auto_multi_tower_check.setChecked(p.auto_multi_tower)
        self.multi_tower_ignore_base_check.setChecked(p.multi_tower_ignore_basement)
        self.multi_tower_ref_story_spin.setValue(p.multi_tower_ref_story)
        self.calc_hollow_slab_check.setChecked(p.calc_hollow_slab)
        self.calc_unreduced_disp_check.setChecked(p.calc_unreduced_coupling_disp)
        self.output_node_disp_check.setChecked(p.output_node_disp)
        self.deduct_bw_col_wt_check.setChecked(p.deduct_beam_wall_col_overlap_wt)
        self.deduct_slab_bw_wt_check.setChecked(p.deduct_slab_beam_wall_overlap_wt)
        self.seismic_all_slab6_check.setChecked(p.seismic_force_all_elastic_slab6)
        self.portal_frame_2d_check.setChecked(p.portal_frame_2d_calc)
        self.solver_steps_spin.setValue(p.solver_load_steps)
        self.solver_iter_spin.setValue(p.solver_max_iterations)
        self.solver_disp_tol_spin.setValue(p.solver_disp_tol)
        self.solver_force_tol_spin.setValue(p.solver_force_tol)

        # 2. Seismic
        _select_combo_data(self.seismic_intensity_combo, p.seismic_intensity)
        _select_combo_data(self.seismic_group_combo, p.seismic_group)
        _select_combo_data(self.site_class_combo, p.site_class)
        _select_combo_data(self.frame_grade_combo, p.frame_seismic_grade)
        _select_combo_data(self.steel_grade_combo, p.steel_frame_seismic_grade)
        _select_combo_data(self.wall_grade_combo, p.wall_seismic_grade)
        _select_combo_data(self.detailing_adjust_combo, p.detailing_seismic_grade_adjust)
        _select_combo_data(self.eigen_type_combo, p.eigen_analysis_type)
        _select_combo_data(self.modal_mode_combo, 1 if p.modal_count_auto else 0)
        self.modal_count_spin.setValue(p.modal_count)
        self.modal_mass_pct_spin.setValue(p.modal_mass_participation_pct)
        self.max_modal_count_spin.setValue(p.max_modal_count)
        self.tg_spin.setValue(p.tg_s)
        self.alpha_max_spin.setValue(p.alpha_max)
        self.alpha_rare_spin.setValue(p.alpha_max_rare)
        self.vert_seismic_min_spin.setValue(p.vertical_seismic_min_factor)
        self.period_red_spin.setValue(p.period_reduction_factor)
        _select_combo_data(self.damping_mode_combo, p.damping_mode)
        self.damping_spin.setValue(p.damping_ratio_pct)
        self.steel_damp_spin.setValue(p.steel_damping_pct)
        self.conc_damp_spin.setValue(p.concrete_damping_pct)
        self.src_damp_spin.setValue(p.src_damping_pct)
        self.live_mass_spin.setValue(p.live_load_mass_factor)
        self.eccentricity_check.setChecked(p.accidental_eccentricity)
        self.ecc_x_spin.setValue(p.eccentricity_x)
        self.ecc_y_spin.setValue(p.eccentricity_y)
        _select_combo_data(self.ecc_method_combo, p.eccentricity_method)
        self.bidir_torsion_check.setChecked(p.bidirectional_torsion)
        self.auto_unfav_seis_check.setChecked(p.auto_most_unfavorable_seismic)
        self.oblique_angle_spin.setValue(p.oblique_seismic_angle_deg)
        self.oblique_count_spin.setValue(p.oblique_seismic_count)
        self._sync_seismic_enable_states()

        # 3. Wind & stiffness
        _select_combo_data(self.wind_roughness_combo, p.wind_roughness)
        self.wind_pressure_spin.setValue(p.wind_pressure_kn_m2)
        self.wind_damping_spin.setValue(p.wind_damping_ratio_pct)
        self.period_x_spin.setValue(p.struct_period_x_s)
        self.period_y_spin.setValue(p.struct_period_y_s)
        self.wind_bearing_amp_spin.setValue(p.wind_bearing_amp_factor)
        self.comfort_wind_spin.setValue(p.comfort_wind_pressure_kn_m2)
        self.comfort_damp_spin.setValue(p.comfort_damping_ratio_pct)
        self.along_wind_check.setChecked(p.along_wind_vibration)
        self.auto_wind_wd_check.setChecked(p.auto_wind_width_depth)
        self.cross_wind_check.setChecked(p.cross_wind_vibration)
        self.torsion_wind_check.setChecked(p.torsion_wind_vibration)
        self.beam_stiff_amp_by_code_check.setChecked(p.beam_stiff_amp_by_code)
        self.mid_beam_amp_spin.setValue(p.mid_beam_stiff_amp_limit)
        self.edge_beam_amp_spin.setValue(p.edge_beam_stiff_amp_limit)
        self.wall_creep_check.setChecked(p.wall_axial_creep_shrinkage)
        self.wall_axial_stiff_spin.setValue(p.wall_axial_stiff_factor)
        self.coupling_stiff_spin.setValue(p.coupling_beam_stiff_factor_seismic)
        self.coupling_wind_stiff_spin.setValue(p.coupling_beam_stiff_factor_wind)
        self.infill_wall_stiff_check.setChecked(p.consider_infill_wall_stiff)
        self.stair_stiff_check.setChecked(p.consider_stair_stiff)
        self.p_delta_check.setChecked(p.consider_p_delta)
        self.p_delta_dead_spin.setValue(p.p_delta_dead_gamma)
        self.p_delta_live_spin.setValue(p.p_delta_live_gamma)

        # 4. Force adjustments
        self.shear_weight_check.setChecked(p.shear_weight_ratio_adjust)
        self.beam_redist_spin.setValue(p.beam_moment_redistribution)
        self.beam_torsion_spin.setValue(p.beam_torsion_reduction)
        self.rebar_over_spin.setValue(p.rebar_overstrength_factor)
        self.weak_amp_spin.setValue(p.weak_story_amplification)
        self.transfer_amp_spin.setValue(p.transfer_member_seismic_amp)
        self.brace_angle_spin.setValue(p.brace_as_col_angle_deg)
        self.v02_min_spin.setValue(p.v02_min_base_shear_ratio)
        self.v02_max_spin.setValue(p.v02_max_frame_shear_mult)
        self.frame_beam_min_mom_spin.setValue(p.frame_beam_min_mid_moment_ratio)
        self.non_frame_beam_min_mom_spin.setValue(p.non_frame_beam_min_mid_moment_ratio)
        self.drift_unit_thresh_spin.setValue(p.drift_ratio_unit_threshold)
        self.live_pattern_top_spin.setValue(p.live_load_pattern_top_story)

        # 5. Material & detailing
        _select_combo_data(self.col_conc_combo, p.col_concrete_grade.upper())
        _select_combo_data(self.beam_conc_combo, p.beam_concrete_grade.upper())
        _select_combo_data(self.wall_conc_combo, p.wall_concrete_grade.upper())
        _select_combo_data(self.main_rebar_combo, p.main_rebar_grade.upper())
        _select_combo_data(self.stirrup_rebar_combo, p.stirrup_rebar_grade.upper())
        _select_combo_data(self.steel_mat_combo, p.steel_grade)
        self.conc_weight_spin.setValue(p.concrete_unit_weight_kn_m3)
        self.steel_weight_spin.setValue(p.steel_unit_weight_kn_m3)
        self.masonry_weight_spin.setValue(p.masonry_unit_weight_kn_m3)
        self.light_conc_weight_spin.setValue(p.lightweight_conc_unit_weight_kn_m3)
        self.steel_net_ratio_spin.setValue(p.steel_net_gross_area_ratio)
        self.beam_cover_spin.setValue(p.beam_cover_mm)
        self.col_cover_spin.setValue(p.col_cover_mm)
        self.beam_stirrup_sp_spin.setValue(p.beam_stirrup_spacing_mm)
        self.col_stirrup_sp_spin.setValue(p.col_stirrup_spacing_mm)
        self.wall_horiz_sp_spin.setValue(p.wall_horiz_rebar_max_spacing_mm)
        self.wall_vert_min_rho_spin.setValue(p.wall_vert_min_rebar_ratio_pct)
        self.wall_horiz_min_rho_spin.setValue(p.wall_horiz_min_rebar_ratio_pct)
        self.flexural_axial_spin.setValue(p.flexural_axial_ratio_limit)

        # 6. Load combinations
        self.importance_factor_spin.setValue(p.importance_factor)
        self.dead_gamma_spin.setValue(p.dead_gamma)
        self.live_gamma_spin.setValue(p.live_gamma)
        self.live_psi_c_spin.setValue(p.live_psi_c)
        self.live_psi_f_spin.setValue(p.live_psi_f)
        self.live_psi_q_spin.setValue(p.live_psi_q)
        self.live_life_factor_spin.setValue(p.live_service_life_factor)
        self.wind_gamma_spin.setValue(p.wind_gamma)
        self.wind_psi_c_spin.setValue(p.wind_psi_c)
        self.wind_psi_f_spin.setValue(p.wind_psi_f)
        self.wind_in_seis_check.setChecked(p.wind_in_seismic_comb)
        self.seismic_gamma_spin.setValue(p.seismic_horiz_gamma)
        self.gravity_gamma_spin.setValue(p.gravity_gamma)

        # 7. Basement
        self.soil_m_spin.setValue(p.soil_m_coeff_mn_m4)
        self.ext_wall_cover_spin.setValue(p.basement_ext_wall_cover_mm)
        self.no_soil_floors_spin.setValue(p.basement_no_soil_floors)
        self.backfill_weight_spin.setValue(p.backfill_unit_weight_kn_m3)
        self.backfill_k0_spin.setValue(p.backfill_lateral_coeff)
        self.outdoor_elev_spin.setValue(p.outdoor_ground_elev_m)
        self.groundwater_elev_spin.setValue(p.groundwater_elev_m)
        self.outdoor_surcharge_spin.setValue(p.outdoor_surcharge_kn_m2)

        # 8. Raw overrides
        _populate_kv_table(self.extra_proj_table, p.extra_project_paras)
        _populate_kv_table(self.extra_flr_table, p.extra_std_flr_paras)

    def collect_params(self) -> YjkPreprocessParams:
        return YjkPreprocessParams(
            structure_system=int(self.structure_system_combo.currentData()),
            structure_material=int(self.structure_material_combo.currentData()),
            construction_simulation=int(self.construction_sim_combo.currentData()),
            construction_load_step=round(float(self.construction_step_spin.value()), 3),
            basement_floors=int(self.basement_floors_spin.value()),
            fixed_story_no=int(self.fixed_story_spin.value()),
            podium_floors=int(self.podium_floors_spin.value()),
            transfer_story_no=int(self.transfer_story_spin.value()),
            strengthened_story_no=int(self.strengthened_story_spin.value()),
            base_connect_max_elev_m=(
                None
                if self.base_elev_auto_check.isChecked()
                else round(float(self.base_elev_spin.value()), 4)
            ),
            calc_wind_load=bool(self.calc_wind_check.isChecked()),
            calc_seismic_action=bool(self.calc_seismic_check.isChecked()),
            use_general_code=bool(self.use_general_code_check.isChecked()),
            use_gb50010_2024=bool(self.use_gb50010_2024_check.isChecked()),
            rigid_diaphragm=bool(self.rigid_diaphragm_check.isChecked()),
            rigid_diaphragm_mode=int(self.rigid_diaphragm_mode_combo.currentData()),
            basement_rigid_diaphragm=bool(self.basement_rigid_diaphragm_check.isChecked()),
            horiz_force_angle_deg=round(float(self.horiz_angle_spin.value()), 3),
            coupling_beam_span_height_ratio=round(float(self.coupling_ratio_spin.value()), 3),
            coupling_beam_conc_same_as_wall=bool(self.coupling_conc_same_wall_check.isChecked()),
            wall_mesh_size_m=round(float(self.wall_mesh_spin.value()), 3),
            slab_mesh_size_m=round(float(self.slab_mesh_spin.value()), 3),
            short_wall_auto_mesh=bool(self.short_wall_auto_mesh_check.isChecked()),
            elastic_slab_load_method=int(self.elastic_slab_load_combo.currentData()),
            membrane_element_type=int(self.membrane_type_combo.currentData()),
            beam_end_rigid_zone=bool(self.beam_end_rigid_check.isChecked()),
            col_end_rigid_zone=bool(self.col_end_rigid_check.isChecked()),
            mid_span_node_slave=bool(self.mid_span_node_slave_check.isChecked()),
            beam_elastic_slab_compat=bool(self.beam_elastic_slab_compat_check.isChecked()),
            elastic_slab_beam_offset=bool(self.elastic_slab_beam_offset_check.isChecked()),
            auto_multi_tower=bool(self.auto_multi_tower_check.isChecked()),
            multi_tower_ignore_basement=bool(self.multi_tower_ignore_base_check.isChecked()),
            multi_tower_ref_story=int(self.multi_tower_ref_story_spin.value()),
            calc_hollow_slab=bool(self.calc_hollow_slab_check.isChecked()),
            calc_unreduced_coupling_disp=bool(self.calc_unreduced_disp_check.isChecked()),
            output_node_disp=bool(self.output_node_disp_check.isChecked()),
            deduct_beam_wall_col_overlap_wt=bool(self.deduct_bw_col_wt_check.isChecked()),
            deduct_slab_beam_wall_overlap_wt=bool(self.deduct_slab_bw_wt_check.isChecked()),
            seismic_force_all_elastic_slab6=bool(self.seismic_all_slab6_check.isChecked()),
            portal_frame_2d_calc=bool(self.portal_frame_2d_check.isChecked()),
            solver_load_steps=int(self.solver_steps_spin.value()),
            solver_max_iterations=int(self.solver_iter_spin.value()),
            solver_disp_tol=round(float(self.solver_disp_tol_spin.value()), 6),
            solver_force_tol=round(float(self.solver_force_tol_spin.value()), 6),
            seismic_intensity=int(self.seismic_intensity_combo.currentData()),
            seismic_group=int(self.seismic_group_combo.currentData()),
            site_class=int(self.site_class_combo.currentData()),
            frame_seismic_grade=int(self.frame_grade_combo.currentData()),
            steel_frame_seismic_grade=int(self.steel_grade_combo.currentData()),
            wall_seismic_grade=int(self.wall_grade_combo.currentData()),
            detailing_seismic_grade_adjust=int(self.detailing_adjust_combo.currentData()),
            eigen_analysis_type=int(self.eigen_type_combo.currentData()),
            modal_count_auto=bool(int(self.modal_mode_combo.currentData()) == 1),
            modal_count=int(self.modal_count_spin.value()),
            modal_mass_participation_pct=round(float(self.modal_mass_pct_spin.value()), 2),
            max_modal_count=int(self.max_modal_count_spin.value()),
            live_load_mass_factor=round(float(self.live_mass_spin.value()), 4),
            period_reduction_factor=round(float(self.period_red_spin.value()), 4),
            damping_mode=int(self.damping_mode_combo.currentData()),
            damping_ratio_pct=round(float(self.damping_spin.value()), 4),
            steel_damping_pct=round(float(self.steel_damp_spin.value()), 4),
            concrete_damping_pct=round(float(self.conc_damp_spin.value()), 4),
            src_damping_pct=round(float(self.src_damp_spin.value()), 4),
            tg_s=round(float(self.tg_spin.value()), 4),
            alpha_max=round(float(self.alpha_max_spin.value()), 4),
            alpha_max_rare=round(float(self.alpha_rare_spin.value()), 4),
            vertical_seismic_min_factor=round(float(self.vert_seismic_min_spin.value()), 4),
            accidental_eccentricity=bool(self.eccentricity_check.isChecked()),
            eccentricity_x=round(float(self.ecc_x_spin.value()), 4),
            eccentricity_y=round(float(self.ecc_y_spin.value()), 4),
            eccentricity_method=int(self.ecc_method_combo.currentData()),
            bidirectional_torsion=bool(self.bidir_torsion_check.isChecked()),
            auto_most_unfavorable_seismic=bool(self.auto_unfav_seis_check.isChecked()),
            oblique_seismic_angle_deg=round(float(self.oblique_angle_spin.value()), 2),
            oblique_seismic_count=int(self.oblique_count_spin.value()),
            wind_roughness=int(self.wind_roughness_combo.currentData()),
            wind_pressure_kn_m2=round(float(self.wind_pressure_spin.value()), 4),
            wind_damping_ratio_pct=round(float(self.wind_damping_spin.value()), 4),
            struct_period_x_s=round(float(self.period_x_spin.value()), 4),
            struct_period_y_s=round(float(self.period_y_spin.value()), 4),
            wind_bearing_amp_factor=round(float(self.wind_bearing_amp_spin.value()), 4),
            comfort_wind_pressure_kn_m2=round(float(self.comfort_wind_spin.value()), 4),
            comfort_damping_ratio_pct=round(float(self.comfort_damp_spin.value()), 4),
            along_wind_vibration=bool(self.along_wind_check.isChecked()),
            auto_wind_width_depth=bool(self.auto_wind_wd_check.isChecked()),
            cross_wind_vibration=bool(self.cross_wind_check.isChecked()),
            torsion_wind_vibration=bool(self.torsion_wind_check.isChecked()),
            beam_stiff_amp_by_code=bool(self.beam_stiff_amp_by_code_check.isChecked()),
            mid_beam_stiff_amp_limit=round(float(self.mid_beam_amp_spin.value()), 4),
            edge_beam_stiff_amp_limit=round(float(self.edge_beam_amp_spin.value()), 4),
            wall_axial_creep_shrinkage=bool(self.wall_creep_check.isChecked()),
            wall_axial_stiff_factor=round(float(self.wall_axial_stiff_spin.value()), 4),
            coupling_beam_stiff_factor_seismic=round(float(self.coupling_stiff_spin.value()), 4),
            coupling_beam_stiff_factor_wind=round(float(self.coupling_wind_stiff_spin.value()), 4),
            consider_infill_wall_stiff=bool(self.infill_wall_stiff_check.isChecked()),
            consider_stair_stiff=bool(self.stair_stiff_check.isChecked()),
            consider_p_delta=bool(self.p_delta_check.isChecked()),
            p_delta_dead_gamma=round(float(self.p_delta_dead_spin.value()), 4),
            p_delta_live_gamma=round(float(self.p_delta_live_spin.value()), 4),
            shear_weight_ratio_adjust=bool(self.shear_weight_check.isChecked()),
            beam_moment_redistribution=round(float(self.beam_redist_spin.value()), 4),
            beam_torsion_reduction=round(float(self.beam_torsion_spin.value()), 4),
            rebar_overstrength_factor=round(float(self.rebar_over_spin.value()), 4),
            weak_story_amplification=round(float(self.weak_amp_spin.value()), 4),
            transfer_member_seismic_amp=round(float(self.transfer_amp_spin.value()), 4),
            brace_as_col_angle_deg=round(float(self.brace_angle_spin.value()), 2),
            v02_min_base_shear_ratio=round(float(self.v02_min_spin.value()), 4),
            v02_max_frame_shear_mult=round(float(self.v02_max_spin.value()), 4),
            frame_beam_min_mid_moment_ratio=round(float(self.frame_beam_min_mom_spin.value()), 4),
            non_frame_beam_min_mid_moment_ratio=round(float(self.non_frame_beam_min_mom_spin.value()), 4),
            drift_ratio_unit_threshold=round(float(self.drift_unit_thresh_spin.value()), 6),
            live_load_pattern_top_story=int(self.live_pattern_top_spin.value()),
            col_concrete_grade=str(self.col_conc_combo.currentData()),
            beam_concrete_grade=str(self.beam_conc_combo.currentData()),
            wall_concrete_grade=str(self.wall_conc_combo.currentData()),
            main_rebar_grade=str(self.main_rebar_combo.currentData()),
            stirrup_rebar_grade=str(self.stirrup_rebar_combo.currentData()),
            steel_grade=int(self.steel_mat_combo.currentData()),
            concrete_unit_weight_kn_m3=round(float(self.conc_weight_spin.value()), 3),
            steel_unit_weight_kn_m3=round(float(self.steel_weight_spin.value()), 3),
            masonry_unit_weight_kn_m3=round(float(self.masonry_weight_spin.value()), 3),
            lightweight_conc_unit_weight_kn_m3=round(float(self.light_conc_weight_spin.value()), 3),
            steel_net_gross_area_ratio=round(float(self.steel_net_ratio_spin.value()), 4),
            beam_cover_mm=int(self.beam_cover_spin.value()),
            col_cover_mm=int(self.col_cover_spin.value()),
            beam_stirrup_spacing_mm=int(self.beam_stirrup_sp_spin.value()),
            col_stirrup_spacing_mm=int(self.col_stirrup_sp_spin.value()),
            wall_horiz_rebar_max_spacing_mm=int(self.wall_horiz_sp_spin.value()),
            wall_vert_min_rebar_ratio_pct=round(float(self.wall_vert_min_rho_spin.value()), 4),
            wall_horiz_min_rebar_ratio_pct=round(float(self.wall_horiz_min_rho_spin.value()), 4),
            flexural_axial_ratio_limit=round(float(self.flexural_axial_spin.value()), 4),
            importance_factor=round(float(self.importance_factor_spin.value()), 4),
            dead_gamma=round(float(self.dead_gamma_spin.value()), 4),
            live_gamma=round(float(self.live_gamma_spin.value()), 4),
            live_psi_c=round(float(self.live_psi_c_spin.value()), 4),
            live_psi_f=round(float(self.live_psi_f_spin.value()), 4),
            live_psi_q=round(float(self.live_psi_q_spin.value()), 4),
            live_service_life_factor=round(float(self.live_life_factor_spin.value()), 4),
            wind_gamma=round(float(self.wind_gamma_spin.value()), 4),
            wind_psi_c=round(float(self.wind_psi_c_spin.value()), 4),
            wind_psi_f=round(float(self.wind_psi_f_spin.value()), 4),
            wind_in_seismic_comb=bool(self.wind_in_seis_check.isChecked()),
            seismic_horiz_gamma=round(float(self.seismic_gamma_spin.value()), 4),
            gravity_gamma=round(float(self.gravity_gamma_spin.value()), 4),
            soil_m_coeff_mn_m4=round(float(self.soil_m_spin.value()), 4),
            basement_ext_wall_cover_mm=int(self.ext_wall_cover_spin.value()),
            basement_no_soil_floors=int(self.no_soil_floors_spin.value()),
            backfill_unit_weight_kn_m3=round(float(self.backfill_weight_spin.value()), 4),
            backfill_lateral_coeff=round(float(self.backfill_k0_spin.value()), 4),
            outdoor_ground_elev_m=round(float(self.outdoor_elev_spin.value()), 4),
            groundwater_elev_m=round(float(self.groundwater_elev_spin.value()), 4),
            outdoor_surcharge_kn_m2=round(float(self.outdoor_surcharge_spin.value()), 4),
            extra_project_paras=_collect_kv_table(self.extra_proj_table),
            extra_std_flr_paras=_collect_kv_table(self.extra_flr_table),
        )

    def _on_nav_row_changed(self, row: int) -> None:
        if 0 <= row < self.tabs.count() and self.tabs.currentIndex() != row:
            self.tabs.setCurrentIndex(row)

    def _on_tab_changed(self, index: int) -> None:
        if 0 <= index < self.nav_list.count() and self.nav_list.currentRow() != index:
            with QSignalBlocker(self.nav_list):
                self.nav_list.setCurrentRow(index)

    def _on_search_changed(self, text: str) -> None:
        query = text.strip()
        counts: list[int] = []
        for idx in range(self.tabs.count()):
            page = self.tabs.widget(idx)
            count = _filter_container(page, query) if page is not None else 0
            counts.append(count)
            item = self.nav_list.item(idx)
            if item is None:
                continue
            base_title = self._tab_titles[idx]
            if not query:
                item.setText(base_title)
                item.setData(Qt.ItemDataRole.ForegroundRole, None)
            elif count > 0:
                item.setText(f"{base_title} ({count})")
                item.setData(Qt.ItemDataRole.ForegroundRole, None)
            else:
                item.setText(base_title)
                item.setForeground(QColor("#64748b"))

        if query:
            cur = self.tabs.currentIndex()
            if not (0 <= cur < len(counts)) or counts[cur] == 0:
                for idx, cnt in enumerate(counts):
                    if cnt > 0:
                        self.tabs.setCurrentIndex(idx)
                        break

    def _on_reset(self) -> None:
        self.apply_params(YjkPreprocessParams())

    def _on_load_json(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "导入 YJK 前处理参数", self._default_dir, "JSON (*.json);;All Files (*)"
        )
        if not path_str:
            return
        try:
            self.apply_params(load_yjk_params(path_str))
        except Exception as exc:
            QMessageBox.critical(self, "导入参数失败", str(exc))

    def _on_save_json(self) -> None:
        default_file = str(Path(self._default_dir) / "yjk_preprocess_params.json")
        path_str, _ = QFileDialog.getSaveFileName(self, "保存 YJK 前处理参数", default_file, "JSON (*.json)")
        if not path_str:
            return
        try:
            save_yjk_params(self.collect_params(), path_str)
        except Exception as exc:
            QMessageBox.critical(self, "保存参数失败", str(exc))

    def _on_ok(self) -> None:
        params = self.collect_params()
        if self._on_apply is not None:
            self._on_apply(params)
        self.accept()


def launch_yjk_params_dialog(
    initial_params: YjkPreprocessParams | dict[str, Any] | str | Path | None = None,
    *,
    output_json_path: str | Path | None = None,
    headless_test: bool = False,
) -> YjkPreprocessParams | None:
    """Launch ``YjkPreprocessDialog``, returning confirmed parameters or ``None`` if canceled."""
    from PySide6.QtWidgets import QApplication

    prev_qpa = os.environ.get("QT_QPA_PLATFORM")
    if headless_test and not prev_qpa:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    app = QApplication.instance() or QApplication([])
    assert app is not None

    default_dir = Path(output_json_path).parent if output_json_path else None
    dlg = YjkPreprocessDialog(initial_params, default_json_dir=default_dir)
    if headless_test:
        params = dlg.collect_params()
        dlg.close()
        if output_json_path is not None:
            save_yjk_params(params, output_json_path)
        return params

    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    params = dlg.collect_params()
    if output_json_path is not None:
        save_yjk_params(params, output_json_path)
    return params


__all__ = ["YjkPreprocessDialog", "launch_yjk_params_dialog"]
