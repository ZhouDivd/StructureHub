"""Interactive 2D semantic layout workbench panel (toolbar, properties, underlay drawer, canvas)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from structai.usm import Material, Meta, UsmModel
from structai.viewer.editor import RESTRAINT_PRESETS, ModelEditSession
from structai.viewer.layout2d.canvas_widget import Layout2DCanvas
from structai.viewer.layout2d.dialogs import (
    _BatchSecondaryBeamDialog,
    _QuickGridDialog,
)
from structai.viewer.layout2d.grids import CustomGridStore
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
    offset_area_2d,
    offset_member_2d,
    trim_or_extend_member_2d,
)
from structai.viewer.layout2d.underlay import UnderlayDocument, load_underlay
from structai.viewer.layout2d.underlay_detect import auto_infill_secondary_beams_in_bay
from structai.viewer.layout2d.underlay_drawer import UnderlayDrawerWidget
from structai.viewer.layout2d.working_plane import (
    WorkingPlane,
    build_working_planes,
    extract_plane_projection,
)
from structai.viewer.svg_icons import svg_icon
from structai.viewer.themes import get_theme_tokens
from structai.viewer.viewport_hud import FlowLayout

_RAIL_DRAW_SPECS: tuple[tuple[DrawToolKind, str, str, str], ...] = (
    (DrawToolKind.SELECT, "select", "选择", "选择 (Esc)"),
    (DrawToolKind.GRID_LINE, "grid_line", "直轴", "直线轴网"),
    (DrawToolKind.GRID_ARC, "grid_arc", "弧轴", "弧形轴网"),
    (DrawToolKind.COLUMN, "column", "柱", "画柱"),
    (DrawToolKind.BEAM, "beam", "主梁", "画主梁"),
    (DrawToolKind.SECONDARY_BEAM, "sec_beam", "次梁", "画次梁(铰)"),
    (DrawToolKind.BAY_INFILL, "infill", "布梁", "跨内布次梁"),
    (DrawToolKind.ARC_BEAM, "arc_beam", "弧梁", "弧形梁"),
    (DrawToolKind.WALL, "wall", "剪力墙", "剪力墙"),
    (DrawToolKind.ARC_WALL, "arc_wall", "弧墙", "弧形墙"),
    (DrawToolKind.SLAB, "slab", "楼板", "画楼板"),
    (DrawToolKind.OPENING, "opening", "开洞", "板开洞"),
    (DrawToolKind.BRACE, "brace", "斜撑", "斜撑"),
    (DrawToolKind.SUPPORT, "support", "支座", "设支座"),
)

_RAIL_MODIFY_SPECS: tuple[tuple[DrawToolKind, str, str, str], ...] = (
    (DrawToolKind.MOVE, "move", "移动", "移动(M)"),
    (DrawToolKind.COPY, "copy", "复制", "复制(CO)"),
    (DrawToolKind.MIRROR, "mirror", "镜像", "镜像(MI)"),
    (DrawToolKind.OFFSET, "offset", "偏移", "偏移(O)"),
    (DrawToolKind.EXTEND, "extend", "延伸", "延伸(EX)"),
    (DrawToolKind.TRIM, "trim", "修剪", "修剪(TR)"),
    (DrawToolKind.MATCH_PROP, "match", "格式刷", "格式刷"),
)

_TOOL_SPECS: tuple[tuple[DrawToolKind, str], ...] = tuple(
    (kind, tip) for kind, _ico, _short, tip in (*_RAIL_DRAW_SPECS, *_RAIL_MODIFY_SPECS)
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


def _pair_widget(parent: QWidget, label_text: str, field_widget: QWidget) -> QWidget:
    pair = QWidget(parent)
    lay = QHBoxLayout(pair)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lay.addWidget(QLabel(label_text, pair))
    lay.addWidget(field_widget)
    return pair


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
        self._pending_member_id: str | None = None  # Used by EXTEND / TRIM / MATCH first pick
        self._pending_offset_target: tuple[str, str] | None = None
        self._light_theme: bool = False
        self._last_non_select_tool: DrawToolKind = DrawToolKind.BEAM
        self._rail_section_labels: list[QLabel] = []
        self._icon_buttons: list[tuple[QPushButton, str]] = []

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
        self.auto_slab_btn.setIconSize(QSize(14, 14))
        self.auto_slab_btn.setToolTip("自动识别当前平面所有梁/墙封闭房间并一次性生成楼板")
        self.auto_slab_btn.clicked.connect(self.auto_generate_slabs)
        self._icon_buttons.append((self.auto_slab_btn, "slab_auto"))
        top_lay.addWidget(self.auto_slab_btn)

        self.clear_grids_btn = QPushButton("清空自绘轴网", top_bar)
        self.clear_grids_btn.clicked.connect(self.clear_custom_grids)
        top_lay.addWidget(self.clear_grids_btn)

        self.split_2d3d_btn = QPushButton("2D-3D 分屏对照", top_bar)
        self.split_2d3d_btn.setCheckable(True)
        self.split_2d3d_btn.toggled.connect(self.split2d3dToggled.emit)
        top_lay.addWidget(self.split_2d3d_btn)
        root.addWidget(top_bar)

        # --- Row 2: Quick Semantic Properties Bar (auto-wraps in narrow split view) ---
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
        self.infill_selected_btn.setIconSize(QSize(14, 14))
        self.infill_selected_btn.setToolTip("选中 2 根平行边界梁或 1 块楼板后点击，按所选等分数自动布次梁")
        self.infill_selected_btn.clicked.connect(self.infill_selected_bay_or_beams)
        self._icon_buttons.append((self.infill_selected_btn, "infill"))
        prop_lay.addWidget(self.infill_selected_btn)

        self.batch_infill_btn = QPushButton("批量布次梁...", prop_bar)
        self.batch_infill_btn.setToolTip("设置 X向/Y向 次梁道数（如 2道×2道），批量应用到所选或全部柱跨")
        self.batch_infill_btn.clicked.connect(self._on_batch_infill_dialog)
        prop_lay.addWidget(self.batch_infill_btn)

        self.align_beam_top_btn = QPushButton("梁顶平齐", prop_bar)
        self.align_beam_top_btn.setIconSize(QSize(14, 14))
        self.align_beam_top_btn.setToolTip(
            "将所选梁（未选则对全模型所有梁）设为顶中心对齐 (cardinal_point=8)，使主次梁顶面处于同一标高"
        )
        self.align_beam_top_btn.clicked.connect(self.align_beams_top)
        self._icon_buttons.append((self.align_beam_top_btn, "align_top"))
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

        # --- Middle Area: Left CAD Tool Rail + Canvas + Collapsible Underlay Drawer ---
        mid_row = QHBoxLayout()
        mid_row.setContentsMargins(0, 0, 0, 0)
        mid_row.setSpacing(4)

        self.tool_rail = QScrollArea(self)
        self.tool_rail.setObjectName("layout2dToolRail")
        self.tool_rail.setFixedWidth(116)
        self.tool_rail.setWidgetResizable(True)
        self.tool_rail.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tool_rail.setFrameShape(QFrame.Shape.NoFrame)

        tool_bar = QFrame(self.tool_rail)
        tool_bar.setObjectName("layout2dToolBar")
        rail_lay = QVBoxLayout(tool_bar)
        rail_lay.setContentsMargins(3, 4, 3, 4)
        rail_lay.setSpacing(4)
        self.tool_buttons: dict[DrawToolKind, QPushButton] = {}

        def _make_rail_btn(
            icon_key: str,
            text: str,
            tooltip: str,
            *,
            checkable: bool = False,
        ) -> QPushButton:
            btn = QPushButton(text, tool_bar)
            btn.setCheckable(checkable)
            btn.setToolTip(tooltip)
            btn.setIconSize(QSize(14, 14))
            btn.setMinimumWidth(0)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setStyleSheet("padding: 3px 3px; font-size: 11px;")
            self._icon_buttons.append((btn, icon_key))
            return btn

        def _add_rail_section(title: str) -> QGridLayout:
            hdr = QLabel(title, tool_bar)
            self._rail_section_labels.append(hdr)
            rail_lay.addWidget(hdr)
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 2)
            grid.setHorizontalSpacing(3)
            grid.setVerticalSpacing(3)
            rail_lay.addLayout(grid)
            return grid

        draw_grid = _add_rail_section("绘制")
        for idx, (kind, icon_key, short_lbl, tip) in enumerate(_RAIL_DRAW_SPECS):
            btn = _make_rail_btn(icon_key, short_lbl, tip, checkable=True)
            btn.clicked.connect(lambda _chk=False, k=kind: self.set_tool(k))
            self.tool_buttons[kind] = btn
            draw_grid.addWidget(btn, idx // 2, idx % 2)

        mod_grid = _add_rail_section("修改")
        for idx, (kind, icon_key, short_lbl, tip) in enumerate(_RAIL_MODIFY_SPECS):
            btn = _make_rail_btn(icon_key, short_lbl, tip, checkable=True)
            btn.clicked.connect(lambda _chk=False, k=kind: self.set_tool(k))
            self.tool_buttons[kind] = btn
            mod_grid.addWidget(btn, idx // 2, idx % 2)

        view_grid = _add_rail_section("视图")
        self.grid_gen_btn = _make_rail_btn("grid_gen", "轴网", "轴网生成...")
        self.grid_gen_btn.clicked.connect(self._on_generate_grid_dialog)
        view_grid.addWidget(self.grid_gen_btn, 0, 0)

        self.fit_btn = _make_rail_btn("fit", "适配", "全图适配")
        self.fit_btn.clicked.connect(lambda: self.canvas.fit_extents())
        view_grid.addWidget(self.fit_btn, 0, 1)

        self.undo_btn = _make_rail_btn("undo", "撤销", "撤销 (Ctrl+Z)")
        self.undo_btn.clicked.connect(self.undoRequested.emit)
        view_grid.addWidget(self.undo_btn, 1, 0)

        self.redo_btn = _make_rail_btn("redo", "重做", "重做 (Ctrl+Y)")
        self.redo_btn.clicked.connect(self.redoRequested.emit)
        view_grid.addWidget(self.redo_btn, 1, 1)

        rail_lay.addStretch(1)
        self.tool_rail.setWidget(tool_bar)
        mid_row.addWidget(self.tool_rail)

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
        self.canvas.repeatLastToolRequested.connect(self._on_repeat_last_tool_requested)
        mid_row.addWidget(self.canvas, stretch=1)

        self.underlay_drawer = UnderlayDrawerWidget(self)
        self.underlay_drawer.underlayChanged.connect(self._on_underlay_changed)
        self.underlay_drawer.transformApplied.connect(
            lambda: self.prompt_label.setText("已应用底图校准变换")
        )
        self.underlay_drawer.detectRequested.connect(self.detect_underlay_candidates)
        self.underlay_drawer.acceptCandidatesRequested.connect(self.accept_detected_candidates)
        self.underlay_drawer.clearCandidatesRequested.connect(self.clear_detected_candidates)
        self.layer_table = self.underlay_drawer.layer_table
        self.opacity_slider = self.underlay_drawer.opacity_slider
        self.dx_spin = self.underlay_drawer.dx_spin
        self.dy_spin = self.underlay_drawer.dy_spin
        self.rot_spin = self.underlay_drawer.rot_spin
        self.scale_spin = self.underlay_drawer.scale_spin
        self.detect_cand_btn = self.underlay_drawer.detect_cand_btn
        self.accept_cand_btn = self.underlay_drawer.accept_cand_btn
        self.clear_cand_btn = self.underlay_drawer.clear_cand_btn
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

        self._sync_plane_combo(keep_name=None)
        self._on_infill_div_changed()
        self.set_tool(DrawToolKind.SELECT)
        self.apply_theme(self._light_theme)

    def apply_theme(self, light: bool) -> None:
        self._light_theme = bool(light)
        self.canvas.apply_theme(self._light_theme)
        tokens = get_theme_tokens(self._light_theme)
        hdr_style = (
            f"color: {tokens['accent']}; font-size: 10px; "
            f"font-weight: 700; padding: 2px 2px 0 2px;"
        )
        for lbl in self._rail_section_labels:
            lbl.setStyleSheet(hdr_style)
        icon_color = tokens["text_secondary"]
        for btn, icon_key in self._icon_buttons:
            btn.setIcon(svg_icon(icon_key, color=icon_color, size=14))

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
        if kind != DrawToolKind.SELECT:
            self._last_non_select_tool = kind
        self.canvas.state_machine.set_tool(kind)
        self.canvas.set_last_draw_tool(self._last_non_select_tool)
        self._pending_member_id = None
        self._pending_offset_target = None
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

    def _on_repeat_last_tool_requested(self) -> None:
        self.set_tool(self._last_non_select_tool)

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
                node_hit = self.canvas._pick_at_world(u, v, allowed_types={"node"})
                if node_hit is not None and node_hit[0] == "node":
                    preset = str(self.restraint_combo.currentData() or "FIXED")
                    sess.assign_node_restraint([node_hit[1]], RESTRAINT_PRESETS[preset])
                    self._finish_edit(f"已将节点 {node_hit[1]} 支座设为 {preset}")
                else:
                    self.prompt_label.setText("未点中节点，请点击柱底或梁端节点以设置支座")
                return

            if tool == DrawToolKind.SLAB:
                sm.points.append((u, v))
                return

            need_pick = (
                tool in (DrawToolKind.MOVE, DrawToolKind.COPY, DrawToolKind.MIRROR)
                and not self._selected_items
            )
            if need_pick:
                hit = self.canvas._pick_at_world(u, v)
                if hit is not None:
                    self.set_selected_items([hit])
                    self.selectionCommitted.emit([hit])
                    step_hint = (
                        "请点击镜像轴起点，再点击终点"
                        if tool == DrawToolKind.MIRROR
                        else "请点击基点，再点击目标点"
                    )
                    self.prompt_label.setText(f"已选中 {hit[1]}，{step_hint}")
                else:
                    self.prompt_label.setText("请先点击要修改的构件/节点（或先用「选择」框选），再点击操作点")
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
                if tool in (DrawToolKind.MOVE, DrawToolKind.COPY):
                    self.prompt_label.setText("已定基点，请点击目标位置完成操作")
                elif tool == DrawToolKind.MIRROR:
                    self.prompt_label.setText("已定镜像轴起点，请点击镜像轴终点")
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
                aids = [oid for t, oid in self._selected_items if t == "area"]
                cnt = move_2d_selection(
                    sess,
                    self._active_plane,
                    nids,
                    mids,
                    p2[0] - p1[0],
                    p2[1] - p1[1],
                    area_ids=aids,
                    sync_vertical_columns=sync_col,
                )
                self._finish_edit(f"已移动 {cnt} 个节点及相关构件")
            elif tool == DrawToolKind.COPY:
                sm.points.clear()
                mids = [oid for t, oid in self._selected_items if t == "member"]
                aids = [oid for t, oid in self._selected_items if t == "area"]
                created = copy_or_array_members(
                    sess,
                    self._active_plane,
                    mids,
                    p2[0] - p1[0],
                    p2[1] - p1[1],
                    area_ids=aids,
                )
                self._finish_edit(f"已复制生成 {len(created)} 个构件")
            elif tool == DrawToolKind.MIRROR:
                sm.points.clear()
                mids = [oid for t, oid in self._selected_items if t == "member"]
                aids = [oid for t, oid in self._selected_items if t == "area"]
                created = mirror_members(sess, self._active_plane, mids, p1, p2, area_ids=aids)
                self._finish_edit(f"已镜像生成 {len(created)} 个构件")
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
                if self._pending_offset_target is None:
                    if not member_id:
                        self.prompt_label.setText("未点中梁或剪力墙，请点击要偏移的目标构件")
                        return
                    if ":" in member_id:
                        otype, oid = member_id.split(":", 1)
                    else:
                        otype, oid = "member", member_id
                    self._pending_offset_target = (otype, oid)
                    self.canvas.set_selected_items([(otype, oid)])
                    self.prompt_label.setText(
                        f"已选中 {oid}（偏移距 {dist:.2f}m），请在目标侧点击确认方向"
                    )
                    return
                otype, oid = self._pending_offset_target
                self._pending_offset_target = None
                if otype == "area":
                    created = offset_area_2d(sess, self._active_plane, oid, dist, (u, v))
                else:
                    created = offset_member_2d(sess, self._active_plane, oid, dist, (u, v))
                self._finish_edit(f"已偏移 {dist:.2f}m 生成 {', '.join(created)}")
            elif tool in (DrawToolKind.EXTEND, DrawToolKind.TRIM):
                if not member_id:
                    self.prompt_label.setText("未点中梁/柱构件，请点击构件中心线")
                    return
                if self._pending_member_id is None:
                    self._pending_member_id = member_id
                    self._pending_click_uv = (u, v)
                    self.canvas.set_selected_items([("member", member_id)])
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
                if not member_id:
                    self.prompt_label.setText("未点中构件，请点击源构件或目标构件")
                    return
                if self._pending_member_id is None:
                    self._pending_member_id = member_id
                    self.canvas.set_selected_items([("member", member_id)])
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
            tool = self.canvas.state_machine.tool
            if tool == DrawToolKind.SLAB:
                default_shape = "slab"
            elif tool in (DrawToolKind.WALL, DrawToolKind.ARC_WALL):
                default_shape = "wall"
            else:
                default_shape = "rect"
            dlg = AddSectionDialog(
                existing_materials=mats,
                default_shape=default_shape,
                parent=self,
            )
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
            if sec.shape in ("slab", "wall") and "thickness" in sec.dims:
                t_mm = int(round(sec.dims["thickness"] * 1000.0))
                clamped = max(self.thickness_spin.minimum(), min(self.thickness_spin.maximum(), t_mm))
                self.thickness_spin.setValue(clamped)
            else:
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
                light_theme=self._light_theme,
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
            n_created = len(created)  # type: ignore[arg-type]
            self._finish_edit(
                f"已批量布置次梁（X向{nx}道, Y向{ny}道）："
                f"共 {bay_cnt} 跨，新增 {n_created} 段梁 ({sec})"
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
        dlg = _QuickGridDialog(self, light_theme=self._light_theme)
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
        self.underlay_drawer.set_underlay(doc)
        self.refresh_projection(fit_view=fit_view)

    def clear_underlay(self) -> None:
        self.set_underlay(None, fit_view=False)
        self.prompt_label.setText("已清空底图")

    def _populate_layer_table(self) -> None:
        self.underlay_drawer.set_underlay(self._underlay)

    def _on_underlay_changed(self, rebuild_snap: bool) -> None:
        if rebuild_snap:
            self.canvas.rebuild_snap_index()
        self.canvas.invalidate_underlay_cache()
        self.canvas.update()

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


__all__ = [
    "Layout2DPanel",
    "UnderlayDrawerWidget",
    "_BatchSecondaryBeamDialog",
    "_QuickGridDialog",
    "make_blank_usm_model",
]
