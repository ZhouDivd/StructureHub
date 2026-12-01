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
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from structai.usm import Material, Meta, UsmModel
from structai.viewer.editor import RESTRAINT_PRESETS, ModelEditSession
from structai.viewer.layout2d.canvas_widget import Layout2DCanvas
from structai.viewer.layout2d.tools_draw import DrawToolKind, parse_cad_coordinate
from structai.viewer.layout2d.topology_ops import (
    copy_or_array_members,
    cut_rectangular_slab_opening,
    draw_beam,
    draw_brace,
    draw_column,
    draw_shear_wall,
    draw_slab,
    generate_orthogonal_frame_grid,
    match_member_properties,
    mirror_members,
    move_2d_selection,
    offset_member_2d,
    trim_or_extend_member_2d,
)
from structai.viewer.layout2d.underlay import UnderlayDocument, load_underlay
from structai.viewer.layout2d.working_plane import (
    WorkingPlane,
    build_working_planes,
    extract_plane_projection,
)

_TOOL_SPECS: tuple[tuple[DrawToolKind, str], ...] = (
    (DrawToolKind.SELECT, "选择"),
    (DrawToolKind.COLUMN, "画柱"),
    (DrawToolKind.BEAM, "画主梁"),
    (DrawToolKind.SECONDARY_BEAM, "画次梁(铰)"),
    (DrawToolKind.WALL, "剪力墙"),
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
    DrawToolKind.COLUMN: "左键点击平面放置柱（自动匹配层高并合并 5mm 容差节点）",
    DrawToolKind.BEAM: "依次点击梁起点、终点（支持 @dx,dy 或 长度<角度，交点自动打断）",
    DrawToolKind.SECONDARY_BEAM: "依次点击次梁起点、终点（自动设两端铰接并在交点打断主梁）",
    DrawToolKind.WALL: "依次点击剪力墙起终点（按当前层高拉伸生成竖向墙面单元）",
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
    """Compact modal dialog to generate an orthogonal multi-bay structural grid."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("生成正交结构轴网")
        form = QFormLayout(self)
        self.x_spans_edit = QLineEdit("6.0, 6.0, 6.0", self)
        self.y_spans_edit = QLineEdit("6.0, 5.0", self)
        self.stories_edit = QLineEdit("3.6, 3.6, 3.6", self)
        self.col_sec_edit = QLineEdit("COL500x500", self)
        self.beam_sec_edit = QLineEdit("BEAM300x600", self)
        form.addRow("X 向开间跨度 (m, 逗号分隔):", self.x_spans_edit)
        form.addRow("Y 向进深跨度 (m, 逗号分隔):", self.y_spans_edit)
        form.addRow("各层层高 (m, 自下而上):", self.stories_edit)
        form.addRow("默认柱截面:", self.col_sec_edit)
        form.addRow("默认梁截面:", self.beam_sec_edit)

        row = QHBoxLayout()
        ok_btn = QPushButton("生成轴网与框架", self)
        cancel_btn = QPushButton("取消", self)
        ok_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(ok_btn)
        row.addWidget(cancel_btn)
        form.addRow(row)

    @staticmethod
    def _parse_floats(txt: str) -> list[float]:
        return [float(tok.strip()) for tok in txt.replace("，", ",").split(",") if tok.strip()]

    def values(self) -> tuple[list[float], list[float], list[float], str, str]:
        return (
            self._parse_floats(self.x_spans_edit.text()),
            self._parse_floats(self.y_spans_edit.text()),
            self._parse_floats(self.stories_edit.text()),
            self.col_sec_edit.text().strip() or "COL500x500",
            self.beam_sec_edit.text().strip() or "BEAM300x600",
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
        self._ensure_session = ensure_session
        self._model: UsmModel | None = None
        self._edit_session: ModelEditSession | None = None
        self._underlay: UnderlayDocument | None = None
        self._planes: list[WorkingPlane] = build_working_planes(None)
        self._active_plane: WorkingPlane = self._planes[0]
        self._selected_items: list[tuple[str, str]] = []
        self._pending_member_id: str | None = None  # Used by EXTEND / TRIM first pick

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(2)

        # --- Row 1: Working Plane + Underlay + Split Controls ---
        top_bar = QFrame(self)
        top_bar.setObjectName("layout2dTopBar")
        top_lay = QHBoxLayout(top_bar)
        top_lay.setContentsMargins(6, 4, 6, 4)
        top_lay.setSpacing(6)

        top_lay.addWidget(QLabel("工作面:", top_bar))
        self.plane_combo = QComboBox(top_bar)
        self.plane_combo.setMinimumWidth(170)
        self.plane_combo.currentIndexChanged.connect(self._on_plane_changed)
        top_lay.addWidget(self.plane_combo)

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

        top_lay.addStretch(1)

        self.fit_btn = QPushButton("全图适配", top_bar)
        self.fit_btn.clicked.connect(lambda: self.canvas.fit_extents())
        top_lay.addWidget(self.fit_btn)

        self.split_2d3d_btn = QPushButton("2D-3D 分屏对照", top_bar)
        self.split_2d3d_btn.setCheckable(True)
        self.split_2d3d_btn.toggled.connect(self.split2d3dToggled.emit)
        top_lay.addWidget(self.split_2d3d_btn)
        root.addWidget(top_bar)

        # --- Row 2: CAD Draw & Modify Toolbar ---
        tool_bar = QFrame(self)
        tool_bar.setObjectName("layout2dToolBar")
        t_lay = QHBoxLayout(tool_bar)
        t_lay.setContentsMargins(6, 2, 6, 2)
        t_lay.setSpacing(4)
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
        t_lay.addStretch(1)
        root.addWidget(tool_bar)

        # --- Row 3: Quick Semantic Properties Bar ---
        prop_bar = QFrame(self)
        prop_lay = QHBoxLayout(prop_bar)
        prop_lay.setContentsMargins(6, 2, 6, 2)
        prop_lay.setSpacing(6)

        prop_lay.addWidget(QLabel("截面:", prop_bar))
        self.section_combo = QComboBox(prop_bar)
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
        prop_lay.addWidget(self.section_combo)

        prop_lay.addWidget(QLabel("板/墙厚:", prop_bar))
        self.thickness_spin = QSpinBox(prop_bar)
        self.thickness_spin.setRange(60, 1200)
        self.thickness_spin.setSingleStep(20)
        self.thickness_spin.setValue(120)
        self.thickness_spin.setSuffix(" mm")
        prop_lay.addWidget(self.thickness_spin)

        prop_lay.addWidget(QLabel("支座:", prop_bar))
        self.restraint_combo = QComboBox(prop_bar)
        for key in ("FIXED", "PINNED", "ROLLER_Z", "FREE"):
            self.restraint_combo.addItem(key, key)
        prop_lay.addWidget(self.restraint_combo)

        prop_lay.addWidget(QLabel("偏移距:", prop_bar))
        self.offset_spin = QDoubleSpinBox(prop_bar)
        self.offset_spin.setRange(0.05, 50.0)
        self.offset_spin.setSingleStep(0.5)
        self.offset_spin.setValue(3.0)
        self.offset_spin.setSuffix(" m")
        prop_lay.addWidget(self.offset_spin)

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

        prop_lay.addStretch(1)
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
        c_lay.setSpacing(8)
        self.prompt_label = QLabel(_TOOL_PROMPTS[DrawToolKind.SELECT], cmd_bar)
        c_lay.addWidget(self.prompt_label, stretch=1)

        self.coord_label = QLabel("(0.000, 0.000)", cmd_bar)
        self.coord_label.setMinimumWidth(185)
        c_lay.addWidget(self.coord_label)

        self.coord_input = QLineEdit(cmd_bar)
        self.coord_input.setPlaceholderText("坐标输入: @dx,dy 或 6.0<0")
        self.coord_input.setFixedWidth(185)
        self.coord_input.returnPressed.connect(self._on_coord_input_submitted)
        c_lay.addWidget(self.coord_input)

        self.coord_ok_btn = QPushButton("输入", cmd_bar)
        self.coord_ok_btn.clicked.connect(self._on_coord_input_submitted)
        c_lay.addWidget(self.coord_ok_btn)
        root.addWidget(cmd_bar)

        self._updating_layer_table = False
        self._sync_plane_combo(keep_name=None)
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
        )
        self.canvas.set_scene_data(proj, self._underlay, fit_view=fit_view)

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
            kind in (DrawToolKind.BEAM, DrawToolKind.SECONDARY_BEAM)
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
            if len(sm.points) < 2:
                return
            p1, p2 = sm.points[0], sm.points[1]

            if tool in (DrawToolKind.BEAM, DrawToolKind.SECONDARY_BEAM):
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

    def _on_generate_grid_dialog(self) -> None:
        dlg = _QuickGridDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            xs, ys, zs, col_sec, beam_sec = dlg.values()
            sess = self._active_session()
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

            rep = export_layout_dxf(model, path_str, plane=self._active_plane, export_all_plans=True)
            self.prompt_label.setText(
                f"已导出提资 DXF -> {rep.output_dxf.name} "
                f"(平面={rep.plane_count}, 柱={rep.column_count}, 梁={rep.beam_count}, 墙={rep.wall_count})"
            )
        except Exception as exc:
            QMessageBox.critical(self, "导出 DXF 失败", str(exc))


__all__ = ["Layout2DPanel", "make_blank_usm_model"]
