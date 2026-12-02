"""Interactive 2D semantic layout workbench panel (toolbar, properties, underlay drawer, canvas)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from structai.usm import Material, Meta, UsmModel
from structai.viewer.editor import RESTRAINT_PRESETS, ModelEditSession
from structai.viewer.layout2d.canvas_widget import Layout2DCanvas
from structai.viewer.layout2d.grids import CustomGridStore, parse_span_expression
from structai.viewer.layout2d.section_dialog import AddSectionDialog
from structai.viewer.layout2d.tools_draw import DrawToolKind, parse_cad_coordinate
from structai.viewer.layout2d.topology_ops import (
    add_custom_section,
    align_beams_cardinal_point,
    auto_generate_slabs_on_plane,
    batch_infill_secondary_beams,
    copy_or_array_members,
    cut_rectangular_slab_opening,
    draw_arc_beam,
    draw_arc_shear_wall,
    draw_beam,
    draw_brace,
    draw_column,
    draw_shear_wall,
    draw_slab,
    find_closed_bays_on_plane,
    generate_orthogonal_frame_grid,
    infill_secondary_beams_between_members,
    match_member_properties,
    mirror_members,
    move_2d_selection,
    offset_member_2d,
    trim_or_extend_member_2d,
)
from structai.viewer.layout2d.underlay import UnderlayDocument, load_underlay
from structai.viewer.layout2d.underlay_detect import auto_infill_secondary_beams_in_bay
from structai.viewer.layout2d.working_plane import (
    WorkingPlane,
    build_working_planes,
    extract_plane_projection,
)
from structai.viewer.viewport_hud import FlowLayout

_TOOL_SPECS: tuple[tuple[DrawToolKind, str], ...] = (
    (DrawToolKind.SELECT, "选择"),
    (DrawToolKind.GRID_LINE, "直线轴网"),
    (DrawToolKind.GRID_ARC, "弧形轴网"),
    (DrawToolKind.COLUMN, "画柱"),
    (DrawToolKind.BEAM, "画主梁"),
    (DrawToolKind.SECONDARY_BEAM, "画次梁(铰)"),
    (DrawToolKind.BAY_INFILL, "跨内布次梁"),
    (DrawToolKind.ARC_BEAM, "弧形梁"),
    (DrawToolKind.WALL, "剪力墙"),
    (DrawToolKind.ARC_WALL, "弧形墙"),
    (DrawToolKind.SLAB, "画楼板"),
    (DrawToolKind.OPENING, "板开洞"),
    (DrawToolKind.BRACE, "斜撑"),
    (DrawToolKind.SUPPORT, "设支座"),
    (DrawToolKind.MOVE, "移动(M)"),
    (DrawToolKind.COPY, "复制(CO)"),
    (DrawToolKind.MIRROR, "镜像(MI)"),
    (DrawToolKind.OFFSET, "偏移(O)"),
    (DrawToolKind.EXTEND, "延伸(EX)"),
    (DrawToolKind.TRIM, "修剪(TR)"),
    (DrawToolKind.MATCH_PROP, "格式刷"),
)

_TOOL_PROMPTS: dict[DrawToolKind, str] = {
    DrawToolKind.SELECT: (
        "左键点选 / 从左向右实框(全包含) / 从右向左虚框(交叉) | Del 删除 | Space 重复上条命令"
    ),
    DrawToolKind.GRID_LINE: "依次点击直线轴网起点、终点（支持 F8 正交与 @dx,dy，捕捉自动吸附轴网交点）",
    DrawToolKind.GRID_ARC: "三点画弧形轴网：依次点击「起点 → 弧上经过点 → 终点」生成可捕捉圆弧轴网",
    DrawToolKind.COLUMN: "左键点击平面放置柱（自动匹配层高并合并 5mm 容差节点）",
    DrawToolKind.BEAM: "依次点击梁起点、终点（支持 @dx,dy 或 长度<角度，交点自动打断）",
    DrawToolKind.SECONDARY_BEAM: "依次点击次梁起点、终点（自动设两端铰接并在交点打断主梁）",
    DrawToolKind.BAY_INFILL: "依次点击矩形板跨的两个对角点，按上方「次梁等分」自动均布铰接次梁并打断边界主梁",
    DrawToolKind.ARC_BEAM: "三点画弧形梁：依次点击「起点 → 弧上经过点 → 终点」（离散折线单元并可撤销）",
    DrawToolKind.WALL: "依次点击剪力墙起终点（按当前层高拉伸生成竖向墙面单元）",
    DrawToolKind.ARC_WALL: "三点画弧形剪力墙：依次点击「起点 → 弧上经过点 → 终点」（沿圆弧生成连续墙单元）",
    DrawToolKind.SLAB: "依次点击多边形顶点（至少 3 点），右键或 Enter 闭合生成楼板",
    DrawToolKind.OPENING: "依次点击矩形洞口对角两点，自动对所在楼板做开洞拆分",
    DrawToolKind.BRACE: "依次点击斜撑起点与终点（建议切换至立面或空间切面工作面）",
    DrawToolKind.SUPPORT: "点击节点赋予当前约束预设（默认底端固接 FIXED）",
    DrawToolKind.MOVE: "先选中构件/节点，再点击移动基点与目标点（可开启竖向柱联动）",
    DrawToolKind.COPY: "先选中构件，再点击复制基点与目标点",
    DrawToolKind.MIRROR: "先选中构件，再点击镜像轴线的两个端点",
    DrawToolKind.OFFSET: "点击目标梁后，偏移复制出一根平行梁（距离见上方偏移框）",
    DrawToolKind.EXTEND: "依次点击「要延伸的梁端附近」与「边界梁」",
    DrawToolKind.TRIM: "依次点击「要修剪截断的梁端附近」与「剪切边界梁」",
    DrawToolKind.MATCH_PROP: "先点击源构件吸取截面/角色/释放/偏心，再点击目标构件刷入",
}


def make_blank_usm_model(project: str = "layout2d_model") -> UsmModel:
    """Create a minimal valid blank USM model with standard C30 concrete & Q355 steel."""
    return UsmModel(
        meta=Meta(project=project, units="kN_m_C", source="layout2d"),
        materials=[
            Material(
                id="C30",
                type="concrete",
                grade="C30",
                e=3.00e7,
                nu=0.20,
                density=25.0,
                fc=14300.0,
            ),
            Material(
                id="Q355",
                type="steel",
                grade="Q355",
                e=2.06e8,
                nu=0.30,
                density=78.5,
                fy=305000.0,
            ),
        ],
    )


class _QuickGridDialog(QDialog):
    """Compact modal dialog to generate orthogonal frame grids or polar/arc grids."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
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
            pbtn.clicked.connect(lambda _c=False, xp=xv, yp=yv, zp=zv: self._apply_preset(xp, yp, zp))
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
            sp.valueChanged.connect(lambda _v, s=sp, c=cnt, e=expr: self._sync_spin_to_expr(s, c, e))
            cnt.valueChanged.connect(lambda _v, s=sp, c=cnt, e=expr: self._sync_spin_to_expr(s, c, e))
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

        self.preview_label = QLabel(ortho_tab)
        self.preview_label.setStyleSheet("color: #38bdf8; font-size: 12px;")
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


def _pair_widget(parent: QWidget, label_text: str, field_widget: QWidget) -> QWidget:
    pair = QWidget(parent)
    lay = QHBoxLayout(pair)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lay.addWidget(QLabel(label_text, pair))
    lay.addWidget(field_widget)
    return pair


class _BatchSecondaryBeamDialog(QDialog):
    """Modal dialog to batch-create X/Y secondary beams in selected bays or all bays."""

    def __init__(
        self,
        *,
        selected_bay_count: int,
        total_bay_count: int,
        section_items: list[str],
        default_section: str = "H350x175x7x11",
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
        self.scope_label = QLabel(scope_text, self)
        self.scope_label.setStyleSheet("color: #38bdf8; font-size: 12px;")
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
        for item in [default_section, "H350x175x7x11", "BEAM250x500", "BEAM300x600"] + section_items:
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
        self.all_bays_check.toggled.connect(lambda _c: self._update_hint(selected_bay_count, total_bay_count))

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


class Layout2DPanel(QWidget):
    """Complete 2D structural layout workspace tab with underlay manager & 3D sync hooks."""

    split2d3dToggled = Signal(bool)
    selectionCommitted = Signal(list)
    modelMutated = Signal(str)
    undoRequested = Signal()
    redoRequested = Signal()
    deleteRequested = Signal()

    def __init__(
        self,
        *,
        ensure_session: Callable[[], ModelEditSession] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Layout2DPanel")
        self.setMinimumWidth(220)
        self._ensure_session = ensure_session
        self._model: UsmModel | None = None
        self._edit_session: ModelEditSession | None = None
        self._underlay: UnderlayDocument | None = None
        self.custom_grids = CustomGridStore()
        self._planes: list[WorkingPlane] = build_working_planes(None)
        self._active_plane: WorkingPlane = self._planes[0]
        self._selected_items: list[tuple[str, str]] = []
        self._pending_member_id: str | None = None  # Used by EXTEND / TRIM first pick

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(2)

        # --- Row 1: Working Plane + Underlay + Split Controls (auto-wraps in narrow split view) ---
        top_bar = QFrame(self)
        top_bar.setObjectName("layout2dTopBar")
        top_lay = FlowLayout(top_bar, margins=(6, 4, 6, 4), h_spacing=6, v_spacing=4)

        self.plane_combo = QComboBox(top_bar)
        self.plane_combo.setMinimumWidth(145)
        self.plane_combo.currentIndexChanged.connect(self._on_plane_changed)
        top_lay.addWidget(_pair_widget(top_bar, "工作面:", self.plane_combo))

        self.ghost_below_check = QCheckBox("叠显下层柱墙", top_bar)
        self.ghost_below_check.setChecked(True)
        self.ghost_below_check.toggled.connect(lambda _c: self.refresh_projection())
        top_lay.addWidget(self.ghost_below_check)

        self.load_underlay_btn = QPushButton("导入底图(DXF/PDF)...", top_bar)
        self.load_underlay_btn.clicked.connect(self._on_load_underlay_dialog)
        top_lay.addWidget(self.load_underlay_btn)

        self.underlay_drawer_btn = QPushButton("底图图层与校准", top_bar)
        self.underlay_drawer_btn.setCheckable(True)
        self.underlay_drawer_btn.toggled.connect(lambda on: self.underlay_drawer.setVisible(on))
        top_lay.addWidget(self.underlay_drawer_btn)

        self.clear_underlay_btn = QPushButton("清空底图", top_bar)
        self.clear_underlay_btn.clicked.connect(self.clear_underlay)
        top_lay.addWidget(self.clear_underlay_btn)

        self.export_dxf_btn = QPushButton("导出 DXF...", top_bar)
        self.export_dxf_btn.clicked.connect(self._on_export_dxf_dialog)
        top_lay.addWidget(self.export_dxf_btn)

        self.auto_slab_btn = QPushButton("自动生成楼板", top_bar)
        self.auto_slab_btn.setToolTip("自动识别当前平面所有梁/墙封闭房间并一次性生成楼板")
        self.auto_slab_btn.clicked.connect(self.auto_generate_slabs)
        top_lay.addWidget(self.auto_slab_btn)

        self.clear_grids_btn = QPushButton("清空自绘轴网", top_bar)
        self.clear_grids_btn.clicked.connect(self.clear_custom_grids)
        top_lay.addWidget(self.clear_grids_btn)

        self.fit_btn = QPushButton("全图适配", top_bar)
        self.fit_btn.clicked.connect(lambda: self.canvas.fit_extents())
        top_lay.addWidget(self.fit_btn)

        self.split_2d3d_btn = QPushButton("2D-3D 分屏对照", top_bar)
        self.split_2d3d_btn.setCheckable(True)
        self.split_2d3d_btn.toggled.connect(self.split2d3dToggled.emit)
        top_lay.addWidget(self.split_2d3d_btn)
        root.addWidget(top_bar)

        # --- Row 2: CAD Draw & Modify Toolbar (auto-wraps in narrow split view) ---
        tool_bar = QFrame(self)
        tool_bar.setObjectName("layout2dToolBar")
        t_lay = FlowLayout(tool_bar, margins=(6, 2, 6, 2), h_spacing=4, v_spacing=3)
        self.tool_buttons: dict[DrawToolKind, QPushButton] = {}
        for kind, label in _TOOL_SPECS:
            btn = QPushButton(label, tool_bar)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _chk=False, k=kind: self.set_tool(k))
            self.tool_buttons[kind] = btn
            t_lay.addWidget(btn)

        self.grid_gen_btn = QPushButton("轴网生成...", tool_bar)
        self.grid_gen_btn.clicked.connect(self._on_generate_grid_dialog)
        t_lay.addWidget(self.grid_gen_btn)

        self.undo_btn = QPushButton("撤销", tool_bar)
        self.undo_btn.clicked.connect(self.undoRequested.emit)
        t_lay.addWidget(self.undo_btn)

        self.redo_btn = QPushButton("重做", tool_bar)
        self.redo_btn.clicked.connect(self.redoRequested.emit)
        t_lay.addWidget(self.redo_btn)
        root.addWidget(tool_bar)

        # --- Row 3: Quick Semantic Properties Bar (auto-wraps in narrow split view) ---
        prop_bar = QFrame(self)
        prop_lay = FlowLayout(prop_bar, margins=(6, 2, 6, 2), h_spacing=6, v_spacing=3)

        sec_wrap = QWidget(prop_bar)
        sec_row = QHBoxLayout(sec_wrap)
        sec_row.setContentsMargins(0, 0, 0, 0)
        sec_row.setSpacing(3)
        self.section_combo = QComboBox(sec_wrap)
        self.section_combo.setEditable(True)
        self.section_combo.addItems(
            [
                "BEAM300x600",
                "BEAM250x500",
                "COL400x400",
                "COL500x500",
                "H400x200x8x12",
                "H250x250x9x14",
                "P219x8",
            ]
        )
        self.add_section_btn = QPushButton("+截面", sec_wrap)
        self.add_section_btn.setToolTip("手动参数化新建矩形 / H型钢 / 箱形 / 圆管 / 变截面并保存")
        self.add_section_btn.clicked.connect(self._on_add_section_dialog)
        sec_row.addWidget(self.section_combo)
        sec_row.addWidget(self.add_section_btn)
        prop_lay.addWidget(_pair_widget(prop_bar, "截面:", sec_wrap))

        self.infill_div_combo = QComboBox(prop_bar)
        for div_val, label in (
            (None, "按间距自动"),
            (2, "2 等分 (1根)"),
            (3, "3 等分 (2根)"),
            (4, "4 等分 (3根)"),
            (5, "5 等分 (4根)"),
            (6, "6 等分 (5根)"),
        ):
            self.infill_div_combo.addItem(label, div_val)
        self.infill_div_combo.setCurrentIndex(2)  # default 3 等分
        self.infill_div_combo.currentIndexChanged.connect(self._on_infill_div_changed)
        prop_lay.addWidget(_pair_widget(prop_bar, "次梁等分:", self.infill_div_combo))

        self.infill_selected_btn = QPushButton("双梁/板等分次梁", prop_bar)
        self.infill_selected_btn.setToolTip("选中 2 根平行边界梁或 1 块楼板后点击，按所选等分数自动布次梁")
        self.infill_selected_btn.clicked.connect(self.infill_selected_bay_or_beams)
        prop_lay.addWidget(self.infill_selected_btn)

        self.batch_infill_btn = QPushButton("批量布次梁...", prop_bar)
        self.batch_infill_btn.setToolTip("设置 X向/Y向 次梁道数（如 2道×2道），批量应用到所选或全部柱跨")
        self.batch_infill_btn.clicked.connect(self._on_batch_infill_dialog)
        prop_lay.addWidget(self.batch_infill_btn)

        self.align_beam_top_btn = QPushButton("梁顶平齐", prop_bar)
        self.align_beam_top_btn.setToolTip(
            "将所选梁（未选则对全模型所有梁）设为顶中心对齐 (cardinal_point=8)，使主次梁顶面处于同一标高"
        )
        self.align_beam_top_btn.clicked.connect(self.align_beams_top)
        prop_lay.addWidget(self.align_beam_top_btn)

        self.thickness_spin = QSpinBox(prop_bar)
        self.thickness_spin.setRange(60, 1200)
        self.thickness_spin.setSingleStep(20)
        self.thickness_spin.setValue(120)
        self.thickness_spin.setSuffix(" mm")
        prop_lay.addWidget(_pair_widget(prop_bar, "板/墙厚:", self.thickness_spin))

        self.restraint_combo = QComboBox(prop_bar)
        for key in ("FIXED", "PINNED", "ROLLER_Z", "FREE"):
            self.restraint_combo.addItem(key, key)
        prop_lay.addWidget(_pair_widget(prop_bar, "支座:", self.restraint_combo))

        self.offset_spin = QDoubleSpinBox(prop_bar)
        self.offset_spin.setRange(0.05, 50.0)
        self.offset_spin.setSingleStep(0.5)
        self.offset_spin.setValue(3.0)
        self.offset_spin.setSuffix(" m")
        prop_lay.addWidget(_pair_widget(prop_bar, "偏移距:", self.offset_spin))

        self.auto_split_check = QCheckBox("交点打断", prop_bar)
        self.auto_split_check.setChecked(True)
        prop_lay.addWidget(self.auto_split_check)

        self.sync_col_check = QCheckBox("竖向柱联动", prop_bar)
        self.sync_col_check.setChecked(True)
        prop_lay.addWidget(self.sync_col_check)

        self.ortho_check = QCheckBox("正交(F8)", prop_bar)
        self.ortho_check.toggled.connect(self._on_ortho_toggled)
        prop_lay.addWidget(self.ortho_check)

        self.snap_check = QCheckBox("对象捕捉", prop_bar)
        self.snap_check.setChecked(True)
        self.snap_check.toggled.connect(self._on_snap_toggled)
        prop_lay.addWidget(self.snap_check)

        root.addWidget(prop_bar)

        # --- Middle Area: Canvas + Collapsible Underlay Drawer ---
        mid_row = QHBoxLayout()
        mid_row.setContentsMargins(0, 0, 0, 0)
        mid_row.setSpacing(4)

        self.canvas = Layout2DCanvas(self)
        self.canvas.cursorMoved.connect(self._on_canvas_cursor_moved)
        self.canvas.selectionChanged.connect(self._on_canvas_selection_changed)
        self.canvas.pointCommitted.connect(self._on_canvas_point_committed)
        self.canvas.polygonFinished.connect(self._on_canvas_polygon_finished)
        self.canvas.memberActionRequested.connect(self._on_canvas_member_action)
        self.canvas.deleteRequested.connect(self.deleteRequested.emit)
        self.canvas.undoRequested.connect(self.undoRequested.emit)
        self.canvas.redoRequested.connect(self.redoRequested.emit)
        self.canvas.orthoToggled.connect(lambda on: self.ortho_check.setChecked(on))
        self.canvas.toolChanged.connect(lambda t: self.set_tool(DrawToolKind(t)))
        mid_row.addWidget(self.canvas, stretch=1)

        self.underlay_drawer = QFrame(self)
        self.underlay_drawer.setFixedWidth(250)
        self.underlay_drawer.hide()
        u_lay = QVBoxLayout(self.underlay_drawer)
        u_lay.setContentsMargins(6, 6, 6, 6)
        u_lay.setSpacing(6)
        u_lay.addWidget(QLabel("底图图层控制", self.underlay_drawer))

        self.layer_table = QTableWidget(0, 4, self.underlay_drawer)
        self.layer_table.setHorizontalHeaderLabels(["显", "灰", "图层", "线数"])
        self.layer_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.layer_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.layer_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.layer_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.layer_table.itemChanged.connect(self._on_layer_item_changed)
        u_lay.addWidget(self.layer_table, stretch=1)

        op_row = QHBoxLayout()
        op_row.addWidget(QLabel("透明度:", self.underlay_drawer))
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal, self.underlay_drawer)
        self.opacity_slider.setRange(10, 100)
        self.opacity_slider.setValue(65)
        self.opacity_slider.valueChanged.connect(self._on_underlay_opacity_changed)
        op_row.addWidget(self.opacity_slider, stretch=1)
        u_lay.addLayout(op_row)

        dim_btn = QPushButton("一键灰显 / 恢复全部底图", self.underlay_drawer)
        dim_btn.clicked.connect(self._on_toggle_all_dimmed)
        u_lay.addWidget(dim_btn)

        cal_form = QFormLayout()
        self.dx_spin = QDoubleSpinBox(self.underlay_drawer)
        self.dx_spin.setRange(-10000.0, 10000.0)
        self.dy_spin = QDoubleSpinBox(self.underlay_drawer)
        self.dy_spin.setRange(-10000.0, 10000.0)
        self.rot_spin = QDoubleSpinBox(self.underlay_drawer)
        self.rot_spin.setRange(-360.0, 360.0)
        self.scale_spin = QDoubleSpinBox(self.underlay_drawer)
        self.scale_spin.setRange(0.0001, 1000.0)
        self.scale_spin.setDecimals(4)
        self.scale_spin.setValue(1.0)
        cal_form.addRow("平移 X(m):", self.dx_spin)
        cal_form.addRow("平移 Y(m):", self.dy_spin)
        cal_form.addRow("旋转(deg):", self.rot_spin)
        cal_form.addRow("倍率 Scale:", self.scale_spin)
        u_lay.addLayout(cal_form)

        apply_cal_btn = QPushButton("应用底图校准矩阵", self.underlay_drawer)
        apply_cal_btn.clicked.connect(self._on_apply_underlay_transform)
        u_lay.addWidget(apply_cal_btn)

        self.detect_cand_btn = QPushButton("识别底图柱/墙预览", self.underlay_drawer)
        self.detect_cand_btn.clicked.connect(self.detect_underlay_candidates)
        u_lay.addWidget(self.detect_cand_btn)

        cand_row = QHBoxLayout()
        self.accept_cand_btn = QPushButton("写入模型", self.underlay_drawer)
        self.accept_cand_btn.clicked.connect(self.accept_detected_candidates)
        self.clear_cand_btn = QPushButton("清除预览", self.underlay_drawer)
        self.clear_cand_btn.clicked.connect(self.clear_detected_candidates)
        cand_row.addWidget(self.accept_cand_btn)
        cand_row.addWidget(self.clear_cand_btn)
        u_lay.addLayout(cand_row)
        mid_row.addWidget(self.underlay_drawer)
        root.addLayout(mid_row, stretch=1)

        # --- Bottom Status & CAD Command Input Bar ---
        cmd_bar = QFrame(self)
        c_lay = QHBoxLayout(cmd_bar)
        c_lay.setContentsMargins(6, 3, 6, 3)
        c_lay.setSpacing(6)
        self.prompt_label = QLabel(_TOOL_PROMPTS[DrawToolKind.SELECT], cmd_bar)
        self.prompt_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.prompt_label.setMinimumWidth(40)
        c_lay.addWidget(self.prompt_label, stretch=1)

        self.coord_label = QLabel("(0.000, 0.000)", cmd_bar)
        self.coord_label.setMinimumWidth(105)
        self.coord_label.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        c_lay.addWidget(self.coord_label)

        self.coord_input = QLineEdit(cmd_bar)
        self.coord_input.setPlaceholderText("坐标输入: @dx,dy 或 6.0<0")
        self.coord_input.setMinimumWidth(90)
        self.coord_input.setMaximumWidth(185)
        self.coord_input.returnPressed.connect(self._on_coord_input_submitted)
        c_lay.addWidget(self.coord_input)

        self.coord_ok_btn = QPushButton("输入", cmd_bar)
        self.coord_ok_btn.clicked.connect(self._on_coord_input_submitted)
        c_lay.addWidget(self.coord_ok_btn)
        root.addWidget(cmd_bar)

        self._updating_layer_table = False
        self._sync_plane_combo(keep_name=None)
        self._on_infill_div_changed()
        self.set_tool(DrawToolKind.SELECT)

    # ------------------------------------------------------------------
    # Model / Session Sync
    # ------------------------------------------------------------------
    def sync_from_model(
        self,
        model: UsmModel | None,
        edit_session: ModelEditSession | None,
        *,
        fit_view: bool = False,
    ) -> None:
        self._model = model
        self._edit_session = edit_session
        prev_name = self._active_plane.name if self._active_plane else None
        self._planes = build_working_planes(model)
        self._sync_plane_combo(keep_name=prev_name)

        if model is not None and model.sections:
            existing = {self.section_combo.itemText(i) for i in range(self.section_combo.count())}
            for sec in model.sections:
                if sec.id not in existing:
                    self.section_combo.addItem(sec.id)
                    existing.add(sec.id)
        self.refresh_projection(fit_view=fit_view)

    def _sync_plane_combo(self, keep_name: str | None) -> None:
        self.plane_combo.blockSignals(True)
        try:
            self.plane_combo.clear()
            for pl in self._planes:
                self.plane_combo.addItem(pl.name, pl)
            target_idx = 0
            if keep_name:
                for i, pl in enumerate(self._planes):
                    if pl.name == keep_name:
                        target_idx = i
                        break
            self.plane_combo.setCurrentIndex(target_idx)
            self._active_plane = self._planes[target_idx]
        finally:
            self.plane_combo.blockSignals(False)

    def _on_plane_changed(self, idx: int) -> None:
        if 0 <= idx < len(self._planes):
            self._active_plane = self._planes[idx]
            self.refresh_projection(fit_view=False)

    def refresh_projection(self, *, fit_view: bool = False) -> None:
        proj = extract_plane_projection(
            self._model,
            self._active_plane,
            show_below_ghost=bool(self.ghost_below_check.isChecked()),
            custom_grids=self.custom_grids,
        )
        self.canvas.set_scene_data(proj, self._underlay, fit_view=fit_view)

    def load_custom_grids_for_usm(self, usm_path: Path | None) -> None:
        if usm_path is None:
            self.custom_grids.clear()
        else:
            loaded = CustomGridStore.load_sidecar(usm_path)
            self.custom_grids = loaded if loaded is not None else CustomGridStore()
        self.refresh_projection(fit_view=False)

    def save_custom_grids_for_usm(self, usm_path: Path) -> None:
        if self.custom_grids.lines or self.custom_grids.arcs:
            self.custom_grids.save_sidecar(usm_path)

    def clear_custom_grids(self) -> None:
        self.custom_grids.clear()
        self.refresh_projection(fit_view=False)
        self.prompt_label.setText("已清空自绘直线/弧形轴网")

    def _on_infill_div_changed(self) -> None:
        div = self.infill_div_combo.currentData()
        self.canvas.state_machine.infill_divisions = int(div) if div is not None else 3
        self.canvas.update()

    def set_selected_items(self, items: list[tuple[str, str]]) -> None:
        self._selected_items = list(items)
        self.canvas.set_selected_items(items)

    # ------------------------------------------------------------------
    # Tools & Dynamic Input
    # ------------------------------------------------------------------
    def set_tool(self, tool: DrawToolKind | str) -> None:
        kind = DrawToolKind(tool)
        self.canvas.state_machine.set_tool(kind)
        self._pending_member_id = None
        for k, btn in self.tool_buttons.items():
            btn.setChecked(k == kind)
        # Auto-pick sensible default section when switching column/beam/brace
        if kind == DrawToolKind.COLUMN and "BEAM" in self.section_combo.currentText().upper():
            idx = self.section_combo.findText("COL400x400")
            if idx >= 0:
                self.section_combo.setCurrentIndex(idx)
        elif (
            kind
            in (
                DrawToolKind.BEAM,
                DrawToolKind.SECONDARY_BEAM,
                DrawToolKind.ARC_BEAM,
                DrawToolKind.BAY_INFILL,
            )
            and "COL" in self.section_combo.currentText().upper()
        ):
            idx = self.section_combo.findText("BEAM300x600")
            if idx >= 0:
                self.section_combo.setCurrentIndex(idx)
        elif kind == DrawToolKind.BRACE and not self.section_combo.currentText().upper().startswith(
            ("H", "P")
        ):
            idx = self.section_combo.findText("H250x250x9x14")
            if idx >= 0:
                self.section_combo.setCurrentIndex(idx)
        self.prompt_label.setText(_TOOL_PROMPTS.get(kind, ""))
        self.canvas.update()

    def _active_session(self) -> ModelEditSession:
        if self._edit_session is not None:
            return self._edit_session
        if self._ensure_session is not None:
            self._edit_session = self._ensure_session()
            self._model = self._edit_session.model
            return self._edit_session
        raise RuntimeError("No active ModelEditSession.")

    def _on_ortho_toggled(self, checked: bool) -> None:
        self.canvas.state_machine.ortho_enabled = bool(checked)
        self.canvas.update()

    def _on_snap_toggled(self, checked: bool) -> None:
        self.canvas.snap_enabled = bool(checked)
        self.canvas.update()

    def _on_canvas_cursor_moved(self, u: float, v: float, snap_text: str) -> None:
        suffix = f"  [{snap_text}]" if snap_text else ""
        self.coord_label.setText(f"({u:.3f}, {v:.3f}){suffix}")

    def _on_canvas_selection_changed(self, items: list[tuple[str, str]]) -> None:
        self._selected_items = list(items)
        self.selectionCommitted.emit(items)

    def _on_coord_input_submitted(self) -> None:
        txt = self.coord_input.text().strip()
        if not txt:
            return
        sm = self.canvas.state_machine
        base = sm.points[-1] if sm.points else None
        try:
            u, v = parse_cad_coordinate(txt, base)
        except Exception as exc:
            self.prompt_label.setText(f"坐标格式错误: {exc}")
            return
        self.coord_input.clear()
        self._on_canvas_point_committed(u, v)

    def _on_canvas_point_committed(self, u: float, v: float) -> None:
        sm = self.canvas.state_machine
        tool = sm.tool
        try:
            sess = self._active_session()
            sec = self.section_combo.currentText().strip()
            thick_m = max(0.05, float(self.thickness_spin.value()) / 1000.0)
            auto_split = bool(self.auto_split_check.isChecked())
            sync_col = bool(self.sync_col_check.isChecked())

            if tool == DrawToolKind.COLUMN:
                restraint = self.restraint_combo.currentData() if self._active_plane.z_bot_m <= 0.05 else None
                cid = draw_column(sess, self._active_plane, (u, v), section_spec=sec, restraint=restraint)
                self._finish_edit(f"已在 ({u:.2f}, {v:.2f}) 布置柱 {cid}")
                return

            if tool == DrawToolKind.SUPPORT:
                node_hit = self.canvas._pick_at_world(u, v)
                if node_hit is not None and node_hit[0] == "node":
                    preset = str(self.restraint_combo.currentData() or "FIXED")
                    sess.assign_node_restraint([node_hit[1]], RESTRAINT_PRESETS[preset])
                    self._finish_edit(f"已将节点 {node_hit[1]} 支座设为 {preset}")
                return

            if tool == DrawToolKind.SLAB:
                sm.points.append((u, v))
                return

            sm.points.append((u, v))
            if tool in (DrawToolKind.GRID_ARC, DrawToolKind.ARC_BEAM, DrawToolKind.ARC_WALL):
                if len(sm.points) == 1:
                    self.prompt_label.setText("已定起点，请点击圆弧经过的第二点")
                    return
                if len(sm.points) == 2:
                    self.prompt_label.setText("请点击圆弧终点完成绘制")
                    return
                p1, p2, p3 = sm.points[0], sm.points[1], sm.points[2]
                sm.points.clear()
                if tool == DrawToolKind.GRID_ARC:
                    arc = self.custom_grids.add_arc_3pt(p1, p2, p3)
                    self.refresh_projection(fit_view=False)
                    self.prompt_label.setText(
                        f"已绘制弧形轴网 {arc.label} (R={arc.radius_m:.2f} m, Δθ={abs(arc.sweep_deg):.1f}°)"
                    )
                elif tool == DrawToolKind.ARC_BEAM:
                    mids = draw_arc_beam(
                        sess,
                        self._active_plane,
                        p1,
                        p2,
                        p3,
                        section_spec=sec,
                        auto_split=auto_split,
                    )
                    self._finish_edit(f"已绘制弧形梁 ({len(mids)} 段: {', '.join(mids[:4])})")
                else:
                    wids = draw_arc_shear_wall(
                        sess,
                        self._active_plane,
                        p1,
                        p2,
                        p3,
                        thickness_m=thick_m,
                    )
                    self._finish_edit(f"已绘制弧形剪力墙 ({len(wids)} 片, 厚 {int(thick_m * 1000)} mm)")
                return

            if len(sm.points) < 2:
                return
            p1, p2 = sm.points[0], sm.points[1]

            if tool == DrawToolKind.GRID_LINE:
                sm.points.clear()
                grid_line = self.custom_grids.add_line(p1, p2)
                self.refresh_projection(fit_view=False)
                self.prompt_label.setText(f"已绘制直线轴网 {grid_line.label}")
            elif tool == DrawToolKind.BAY_INFILL:
                sm.points.clear()
                div = self.infill_div_combo.currentData()
                poly_uv = [(p1[0], p1[1]), (p2[0], p1[1]), (p2[0], p2[1]), (p1[0], p2[1])]
                mids = auto_infill_secondary_beams_in_bay(
                    sess,
                    self._active_plane,
                    poly_uv,
                    max_spacing_m=2.8,
                    n_divisions=int(div) if div is not None else None,
                    section_spec=sec,
                    pin_ends=True,
                    along_short_span=True,
                )
                self._finish_edit(f"已在跨内布置 {len(mids)} 段等分次梁 ({sec})")
            elif tool in (DrawToolKind.BEAM, DrawToolKind.SECONDARY_BEAM):
                pin = tool == DrawToolKind.SECONDARY_BEAM
                mids = draw_beam(
                    sess,
                    self._active_plane,
                    p1,
                    p2,
                    section_spec=sec,
                    role="beam",
                    auto_split=auto_split,
                    pin_ends=pin,
                )
                # Chain continuous primary beam drawing; reset secondary beam each span
                sm.points = [p2] if tool == DrawToolKind.BEAM else []
                self._finish_edit(f"已绘制梁 {', '.join(mids)}")
            elif tool == DrawToolKind.WALL:
                wid = draw_shear_wall(sess, self._active_plane, p1, p2, thickness_m=thick_m)
                sm.points = [p2]
                self._finish_edit(f"已绘制剪力墙 {wid} (厚 {int(thick_m * 1000)} mm)")
            elif tool == DrawToolKind.OPENING:
                sm.points.clear()
                panels = cut_rectangular_slab_opening(sess, self._active_plane, p1, p2)
                self._finish_edit(f"已完成楼板开洞拆分（生成 {len(panels)} 块板）")
            elif tool == DrawToolKind.BRACE:
                sm.points.clear()
                mids = draw_brace(sess, self._active_plane, p1, p2, section_spec=sec)
                self._finish_edit(f"已绘制斜撑 {', '.join(mids)}")
            elif tool == DrawToolKind.MOVE:
                sm.points.clear()
                nids = [oid for t, oid in self._selected_items if t == "node"]
                mids = [oid for t, oid in self._selected_items if t == "member"]
                cnt = move_2d_selection(
                    sess,
                    self._active_plane,
                    nids,
                    mids,
                    p2[0] - p1[0],
                    p2[1] - p1[1],
                    sync_vertical_columns=sync_col,
                )
                self._finish_edit(f"已移动 {cnt} 个节点及相关构件")
            elif tool == DrawToolKind.COPY:
                sm.points.clear()
                mids = [oid for t, oid in self._selected_items if t == "member"]
                created = copy_or_array_members(sess, self._active_plane, mids, p2[0] - p1[0], p2[1] - p1[1])
                self._finish_edit(f"已复制生成 {len(created)} 根构件")
            elif tool == DrawToolKind.MIRROR:
                sm.points.clear()
                mids = [oid for t, oid in self._selected_items if t == "member"]
                created = mirror_members(sess, self._active_plane, mids, p1, p2)
                self._finish_edit(f"已镜像生成 {len(created)} 根构件")
        except Exception as exc:
            sm.points.clear()
            self.prompt_label.setText(f"操作提示: {exc}")

    def _on_canvas_polygon_finished(self, pts: list[tuple[float, float]]) -> None:
        try:
            sess = self._active_session()
            thick_m = max(0.05, float(self.thickness_spin.value()) / 1000.0)
            aid = draw_slab(sess, self._active_plane, pts, thickness_m=thick_m)
            self._finish_edit(f"已生成楼板 {aid} ({len(pts)} 顶点, 厚 {int(thick_m * 1000)} mm)")
        except Exception as exc:
            self.prompt_label.setText(f"生成楼板失败: {exc}")

    def _on_canvas_member_action(self, tool_str: str, member_id: str, u: float, v: float) -> None:
        try:
            sess = self._active_session()
            tool = DrawToolKind(tool_str)
            if tool == DrawToolKind.OFFSET:
                dist = float(self.offset_spin.value())
                created = offset_member_2d(sess, self._active_plane, member_id, dist, (u, v))
                self._finish_edit(f"已偏移 {dist:.2f}m 生成构件 {', '.join(created)}")
            elif tool in (DrawToolKind.EXTEND, DrawToolKind.TRIM):
                if self._pending_member_id is None:
                    self._pending_member_id = member_id
                    self._pending_click_uv = (u, v)
                    self.prompt_label.setText(f"已选中目标构件 {member_id}，请继续点击边界梁")
                else:
                    ok = trim_or_extend_member_2d(
                        sess,
                        self._active_plane,
                        self._pending_member_id,
                        member_id,
                        getattr(self, "_pending_click_uv", (u, v)),
                        mode="trim" if tool == DrawToolKind.TRIM else "extend",
                    )
                    self._pending_member_id = None
                    if ok:
                        self._finish_edit(f"已完成 {tool.value} 操作")
                    else:
                        self.prompt_label.setText("未找到有效交点或几何无法延伸/修剪")
            elif tool == DrawToolKind.MATCH_PROP:
                if self._pending_member_id is None:
                    self._pending_member_id = member_id
                    self.prompt_label.setText(f"已吸取源构件 {member_id} 属性，请点击目标构件")
                else:
                    cnt = match_member_properties(sess, self._pending_member_id, [member_id])
                    if cnt > 0:
                        self._finish_edit(f"格式刷已将 {self._pending_member_id} 属性赋予 {member_id}")
        except Exception as exc:
            self._pending_member_id = None
            self.prompt_label.setText(f"修改命令异常: {exc}")

    def _on_add_section_dialog(self) -> None:
        try:
            sess = self._active_session()
            mats = [m.id for m in sess.model.materials]
            dlg = AddSectionDialog(existing_materials=mats, parent=self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            sec_id, shape, dims_m, mat_id = dlg.values()
            sec = add_custom_section(
                sess,
                section_id=sec_id,
                shape=shape,
                dims_m=dims_m,
                material_id=mat_id,
            )
            if self.section_combo.findText(sec.id) < 0:
                self.section_combo.addItem(sec.id)
            self.section_combo.setCurrentText(sec.id)
            self._finish_edit(f"已手动添加自定义截面 {sec.id} ({sec.shape}, {sec.material_id})")
        except Exception as exc:
            QMessageBox.critical(self, "新建截面失败", str(exc))

    def auto_generate_slabs(self) -> list[str]:
        try:
            sess = self._active_session()
            thick_m = max(0.05, float(self.thickness_spin.value()) / 1000.0)
            created = auto_generate_slabs_on_plane(
                sess,
                self._active_plane,
                thickness_m=thick_m,
                material_id="C30",
            )
            if created:
                self._finish_edit(
                    f"已自动识别封闭跨并生成 {len(created)} 块楼板 (厚 {int(thick_m * 1000)} mm)"
                )
            else:
                self.prompt_label.setText("当前平面未发现尚未生板的封闭梁/墙房间")
            return created
        except Exception as exc:
            self.prompt_label.setText(f"自动生成楼板失败: {exc}")
            return []

    def infill_selected_bay_or_beams(self) -> list[str]:
        try:
            sess = self._active_session()
            sec = self.section_combo.currentText().strip() or "H350x175x7x11"
            div = self.infill_div_combo.currentData()
            n_div = int(div) if div is not None else 3
            mids = [oid for t, oid in self._selected_items if t == "member"]
            aids = [oid for t, oid in self._selected_items if t == "area"]
            if len(mids) >= 2:
                created = infill_secondary_beams_between_members(
                    sess,
                    self._active_plane,
                    mids[0],
                    mids[1],
                    n_divisions=n_div,
                    section_spec=sec,
                    pin_ends=True,
                )
                self._finish_edit(f"已在选定双梁间 {n_div} 等分生成 {len(created)} 段次梁")
                return created
            if aids:
                node_map = {n.id: n for n in sess.model.nodes}
                area = next((a for a in sess.model.areas if a.id == aids[0]), None)
                if area is not None:
                    poly = [
                        self._active_plane.project_point(node_map[nid].xyz)
                        for nid in area.node_ids
                        if nid in node_map
                    ]
                    created = auto_infill_secondary_beams_in_bay(
                        sess,
                        self._active_plane,
                        poly,
                        n_divisions=int(div) if div is not None else None,
                        max_spacing_m=2.8,
                        section_spec=sec,
                        pin_ends=True,
                        along_short_span=True,
                    )
                    self._finish_edit(f"已在选定板跨 {n_div} 等分生成 {len(created)} 段次梁")
                    return created
            self.prompt_label.setText("请先选中 2 根平行边界梁或 1 块楼板，或切换至「跨内布次梁」框选")
            return []
        except Exception as exc:
            self.prompt_label.setText(f"次梁等分布置失败: {exc}")
            return []

    def _on_batch_infill_dialog(self) -> None:
        try:
            sess = self._active_session()
            all_bays = find_closed_bays_on_plane(sess.model, self._active_plane)
            aids = [oid for t, oid in self._selected_items if t == "area"]
            mids = [oid for t, oid in self._selected_items if t == "member"]
            sel_cnt = len(aids) if aids else (1 if len(mids) >= 3 else 0)
            sec_items = [self.section_combo.itemText(i) for i in range(self.section_combo.count())]
            cur_sec = self.section_combo.currentText().strip()
            default_sec = cur_sec if ("COL" not in cur_sec.upper()) else "H350x175x7x11"
            dlg = _BatchSecondaryBeamDialog(
                selected_bay_count=sel_cnt,
                total_bay_count=len(all_bays),
                section_items=sec_items,
                default_section=default_sec,
                parent=self,
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            nx, ny, sec, pin_ends, force_all = dlg.values()
            if nx == 0 and ny == 0:
                self.prompt_label.setText("X 向和 Y 向次梁道数不能同时为 0")
                return
            res = batch_infill_secondary_beams(
                sess,
                self._active_plane,
                area_ids=None if force_all else (aids or None),
                member_ids=None if force_all else (mids or None),
                x_beam_count=nx,
                y_beam_count=ny,
                section_spec=sec,
                pin_ends=pin_ends,
            )
            created = res["created_members"]
            bay_cnt = res["bay_count"]
            self._finish_edit(
                f"已批量布置次梁（X向{nx}道, Y向{ny}道）：共 {bay_cnt} 跨，新增 {len(created)} 段梁 ({sec})"  # type: ignore[arg-type]
            )
        except Exception as exc:
            QMessageBox.critical(self, "批量布置次梁失败", str(exc))

    def align_beams_top(self) -> None:
        try:
            sess = self._active_session()
            mids = [oid for kind, oid in self._selected_items if kind == "member"]
            changed = align_beams_cardinal_point(sess, mids or None, cardinal_point=8)
            if changed <= 0:
                self.prompt_label.setText("当前目标梁已全部保持顶中心平齐 (cardinal_point=8)")
                return
            self._finish_edit(f"已将 {changed} 根梁设为顶面平齐 (cardinal_point=8)")
        except Exception as exc:
            QMessageBox.critical(self, "梁顶平齐失败", str(exc))

    def _on_generate_grid_dialog(self) -> None:
        dlg = _QuickGridDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            sess = self._active_session()
            if dlg.mode() == "polar":
                center, radii, angles, make_beams = dlg.polar_values()
                arcs, lines = self.custom_grids.generate_polar_grids(center, radii, angles)
                if make_beams and radii and angles:
                    from structai.viewer.layout2d.topology_ops import draw_arc_beam_by_center

                    sec = self.section_combo.currentText().strip() or "BEAM300x600"
                    a_min, a_max = min(angles), max(angles)
                    sweep = (
                        360.0 if len(angles) >= 2 and abs((a_max - a_min) - 360.0) < 1e-3 else (a_max - a_min)
                    )
                    for r in radii:
                        if sweep > 1e-3:
                            draw_arc_beam_by_center(
                                sess,
                                self._active_plane,
                                center,
                                r,
                                a_min,
                                sweep,
                                section_spec=sec,
                            )
                self._finish_edit(
                    f"已生成极坐标/弧形轴网：{len(arcs)} 道弧线, {len(lines)} 道射线",
                    fit=True,
                )
                return

            xs, ys, zs, col_sec, beam_sec = dlg.values()
            if dlg.grid_only():
                gx, gy = self.custom_grids.generate_orthogonal_grids(xs, ys)
                self.refresh_projection(fit_view=True)
                self.prompt_label.setText(
                    f"已生成正交辅助轴网：{len(gx)} 道 X 轴 × {len(gy)} 道 Y 轴（可直接捕捉画柱/梁）"
                )
                return
            stats = generate_orthogonal_frame_grid(
                sess,
                x_spans=xs,
                y_spans=ys,
                story_heights=zs,
                col_section=col_sec,
                beam_section=beam_sec,
            )
            self._finish_edit(
                f"已生成正交框架轴网：+{stats['nodes']} 节点, +{stats['members']} 杆件", fit=True
            )
        except Exception as exc:
            QMessageBox.critical(self, "生成轴网失败", str(exc))

    def _finish_edit(self, note: str, *, fit: bool = False) -> None:
        if self._edit_session is not None:
            self._model = self._edit_session.model
        self.prompt_label.setText(note)
        self.modelMutated.emit(note)
        self.sync_from_model(self._model, self._edit_session, fit_view=fit)

    # ------------------------------------------------------------------
    # Underlay Load / Layers / Calibration
    # ------------------------------------------------------------------
    def _on_load_underlay_dialog(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "导入参考底图 (DXF / 矢量 PDF)",
            ".",
            "Underlay (*.dxf *.pdf);;DXF (*.dxf);;Vector PDF (*.pdf)",
        )
        if not path_str:
            return
        try:
            doc = load_underlay(Path(path_str))
            self.set_underlay(doc, fit_view=True)
            self.underlay_drawer_btn.setChecked(True)
            self.prompt_label.setText(
                f"已加载底图 {Path(path_str).name}：{doc.segment_count} 条线段, {len(doc.layers)} 个图层"
            )
        except Exception as exc:
            QMessageBox.critical(self, "导入底图失败", str(exc))

    def set_underlay(self, doc: UnderlayDocument | None, *, fit_view: bool = False) -> None:
        self._underlay = doc
        self._populate_layer_table()
        self.canvas.set_scene_data(
            extract_plane_projection(
                self._model, self._active_plane, show_below_ghost=bool(self.ghost_below_check.isChecked())
            ),
            self._underlay,
            fit_view=fit_view,
        )

    def clear_underlay(self) -> None:
        self.set_underlay(None, fit_view=False)
        self.prompt_label.setText("已清空底图")

    def _populate_layer_table(self) -> None:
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
                vis_item.setCheckState(Qt.CheckState.Checked if st.visible else Qt.CheckState.Unchecked)
                vis_item.setData(Qt.ItemDataRole.UserRole, name)
                dim_item = QTableWidgetItem()
                dim_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                dim_item.setCheckState(Qt.CheckState.Checked if st.dimmed else Qt.CheckState.Unchecked)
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
        self.canvas.rebuild_snap_index()
        self.canvas.invalidate_underlay_cache()
        self.canvas.update()

    def _on_underlay_opacity_changed(self, val: int) -> None:
        if self._underlay is None:
            return
        self._underlay.set_global_opacity(val / 100.0)
        self.canvas.invalidate_underlay_cache()
        self.canvas.update()

    def _on_toggle_all_dimmed(self) -> None:
        if self._underlay is None:
            return
        self._underlay.set_all_dimmed(not self._underlay.global_dimmed)
        self._populate_layer_table()
        self.canvas.invalidate_underlay_cache()
        self.canvas.update()

    def _on_apply_underlay_transform(self) -> None:
        if self._underlay is None:
            return
        self._underlay.apply_base_alignment(
            (0.0, 0.0),
            (float(self.dx_spin.value()), float(self.dy_spin.value())),
            rotation_deg=float(self.rot_spin.value()),
            scale=float(self.scale_spin.value()),
        )
        self.canvas.rebuild_snap_index()
        self.canvas.invalidate_underlay_cache()
        self.canvas.update()
        self.prompt_label.setText("已应用底图校准变换")

    def detect_underlay_candidates(self) -> Any:
        if self._underlay is None:
            self.prompt_label.setText("请先导入 DXF / PDF 底图后再识别柱墙")
            return None
        from structai.viewer.layout2d.underlay_detect import detect_columns_and_walls_from_underlay

        proposal = detect_columns_and_walls_from_underlay(self._underlay)
        self._candidate_proposal = proposal
        self.canvas.set_candidate_proposal(proposal)
        self.prompt_label.setText(
            f"已识别候选构件：{len(proposal.columns)} 根柱, {len(proposal.walls)} 段墙"
            "（青色虚线预览，点「写入模型」确认）"
        )
        return proposal

    def accept_detected_candidates(self) -> dict[str, list[str]]:
        proposal = getattr(self, "_candidate_proposal", None)
        if proposal is None:
            return {"columns": [], "walls": []}
        from structai.viewer.layout2d.underlay_detect import apply_detected_candidates

        sess = self._active_session()
        res = apply_detected_candidates(sess, self._active_plane, proposal)
        self._candidate_proposal = None
        self.canvas.set_candidate_proposal(None)
        self._finish_edit(
            f"已接受并写入 {len(res['columns'])} 根柱、{len(res['walls'])} 段剪力墙",
            fit=False,
        )
        return res

    def clear_detected_candidates(self) -> None:
        self._candidate_proposal = None
        self.canvas.set_candidate_proposal(None)
        self.prompt_label.setText("已清除候选构件预览")

    def _on_export_dxf_dialog(self) -> None:
        if self._model is None and self._edit_session is None:
            QMessageBox.information(self, "导出 DXF", "当前无结构模型可导出，请先建模或加载 USM 模型。")
            return
        model = self._edit_session.model if self._edit_session is not None else self._model
        assert model is not None
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "导出结构布置图 (DXF)",
            "structural_layout.dxf",
            "AutoCAD DXF (*.dxf)",
        )
        if not path_str:
            return
        if not path_str.lower().endswith(".dxf"):
            path_str += ".dxf"
        try:
            from structai.viewer.layout2d.dxf_export import export_layout_dxf

            rep = export_layout_dxf(
                model,
                path_str,
                plane=self._active_plane,
                export_all_plans=True,
                custom_grids=self.custom_grids,
            )
            self.prompt_label.setText(
                f"已导出提资 DXF -> {rep.output_dxf.name} "
                f"(平面={rep.plane_count}, 柱={rep.column_count}, 梁={rep.beam_count}, 墙={rep.wall_count})"
            )
        except Exception as exc:
            QMessageBox.critical(self, "导出 DXF 失败", str(exc))


__all__ = ["Layout2DPanel", "make_blank_usm_model"]
