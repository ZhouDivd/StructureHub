"""PySide6 interactive manual-operation workbench widgets and background QThread worker."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel
from structai.viewer.editor import RELEASE_PRESETS, RESTRAINT_PRESETS, Dof6
from structai.viewer.themes import get_theme_tokens


class _CompactDoubleSpinBox(QDoubleSpinBox):
    """QDoubleSpinBox that shrinks cleanly inside narrow side drawers."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(0)
        sp = self.sizePolicy()
        sp.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
        self.setSizePolicy(sp)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        sh = super().minimumSizeHint()
        return QSize(min(sh.width(), 44), sh.height())


class _CompactSpinBox(QSpinBox):
    """QSpinBox that shrinks cleanly inside narrow side drawers."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(0)
        sp = self.sizePolicy()
        sp.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
        self.setSizePolicy(sp)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        sh = super().minimumSizeHint()
        return QSize(min(sh.width(), 44), sh.height())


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


class _CollapsibleSection(QFrame):
    """Borderless modern accordion section card with clickable header and collapsible body."""

    def __init__(
        self,
        title: str,
        parent: QWidget | None = None,
        *,
        expanded: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("collapsibleSection")
        self._title = title
        self._expanded = bool(expanded)

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 6)
        root.setSpacing(4)

        self.header_btn = QPushButton(self)
        self.header_btn.setObjectName("sectionHeaderBtn")
        self.header_btn.setCheckable(True)
        self.header_btn.setChecked(self._expanded)
        self.header_btn.clicked.connect(self.set_expanded)
        root.addWidget(self.header_btn)

        self.body = QWidget(self)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(6, 2, 6, 4)
        self.body_layout.setSpacing(6)
        root.addWidget(self.body)

        self.set_expanded(self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.body.setVisible(self._expanded)
        self.header_btn.setChecked(self._expanded)
        arrow = "▾" if self._expanded else "▸"
        self.header_btn.setText(f"{arrow}  {self._title}")

    def is_expanded(self) -> bool:
        return self._expanded


class _RailTabsProxy:
    """Adapter preserving ``workbench_panel.tabs`` API after pages move into the single-layer rail."""

    def __init__(self, pages: list[QWidget], on_set_index: Any) -> None:
        self._pages = pages
        self._on_set_index = on_set_index
        self._index = 0

    def count(self) -> int:
        return len(self._pages)

    def currentIndex(self) -> int:  # noqa: N802 - Qt naming
        return self._index

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802 - Qt naming
        if 0 <= index < len(self._pages):
            self._index = int(index)
            self._on_set_index(self._index)

    def sync_index(self, index: int) -> None:
        if 0 <= index < len(self._pages):
            self._index = int(index)

    def widget(self, index: int) -> QWidget | None:
        return self._pages[index] if 0 <= index < len(self._pages) else None


class ManualOpsPanel(QWidget):
    """Three-page interactive panel for manual editing, clipping/VTU, and solve/code-check."""

    code_row_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._light_theme: bool = False
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        self.edit_page = self._build_edit_tab()
        self.clip_vtu_page = self._build_clip_vtu_tab()
        self.solve_page = self._build_solve_tab()
        for page in (self.edit_page, self.clip_vtu_page, self.solve_page):
            self._make_page_compact_responsive(page)

        self.tabs: Any = QTabWidget(self)
        self.tabs.addTab(self.edit_page, "模型编辑 / Edit")
        self.tabs.addTab(self.clip_vtu_page, "剖切与 VTU")
        self.tabs.addTab(self.solve_page, "求解与校核")
        root.addWidget(self.tabs)

    def detach_pages_for_rail(self, on_index_changed: Any) -> tuple[QWidget, QWidget, QWidget]:
        """Extract the 3 sub-pages into an external single-layer stack and proxy ``self.tabs``."""
        pages = [self.edit_page, self.clip_vtu_page, self.solve_page]
        if isinstance(self.tabs, QTabWidget):
            self.tabs.clear()
            self.tabs.hide()
        self.tabs = _RailTabsProxy(pages, on_index_changed)
        return self.edit_page, self.clip_vtu_page, self.solve_page

    @staticmethod
    def _make_page_compact_responsive(page: QWidget) -> None:
        """Prevent inner combos/spins/buttons from forcing horizontal overflow inside the side drawer."""
        for combo in page.findChildren(QComboBox):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(6)
            combo.setMinimumWidth(0)
            sp = combo.sizePolicy()
            sp.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
            combo.setSizePolicy(sp)
        for cls in (QDoubleSpinBox, QSpinBox, QLineEdit):
            for widget in page.findChildren(cls):
                widget.setMinimumWidth(0)
                sp = widget.sizePolicy()
                sp.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
                widget.setSizePolicy(sp)
        for btn in page.findChildren(QPushButton):
            if btn.objectName() != "sectionHeaderBtn":
                btn.setMinimumWidth(0)
                sp = btn.sizePolicy()
                if sp.horizontalPolicy() == QSizePolicy.Policy.Minimum:
                    sp.setHorizontalPolicy(QSizePolicy.Policy.Preferred)
                    btn.setSizePolicy(sp)
            btn.updateGeometry()
        for form in page.findChildren(QFormLayout):
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

    # ------------------------------------------------------------------
    # Tab 1: Manual Edit (Accordion Sections + Sticky Action Bar)
    # ------------------------------------------------------------------

    def _build_edit_tab(self) -> QWidget:
        wrapper = QWidget(self)
        wrapper_layout = QVBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 0)
        wrapper_layout.setSpacing(6)

        scroll = QScrollArea(wrapper)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel = QWidget(scroll)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 2, 6, 2)
        layout.setSpacing(6)

        # 1. Selection & Visibility (Expanded by default)
        vis_sec = _CollapsibleSection("对象定位与可见性", panel, expanded=True)
        vis_layout = vis_sec.body_layout

        search_row = QHBoxLayout()
        search_row.setSpacing(4)
        self.search_edit = QLineEdit(vis_sec)
        self.search_edit.setPlaceholderText("输入杆件/节点/面 ID...")
        self.locate_btn = QPushButton("定位", vis_sec)
        search_row.addWidget(self.search_edit, stretch=1)
        search_row.addWidget(self.locate_btn)
        vis_layout.addLayout(search_row)

        vis_grid = QGridLayout()
        vis_grid.setSpacing(4)
        self.isolate_btn = QPushButton("隔离选中", vis_sec)
        self.hide_btn = QPushButton("隐藏选中", vis_sec)
        self.show_all_btn = QPushButton("显示全部", vis_sec)
        self.clear_sel_btn = QPushButton("清空选择", vis_sec)
        vis_grid.addWidget(self.isolate_btn, 0, 0)
        vis_grid.addWidget(self.hide_btn, 0, 1)
        vis_grid.addWidget(self.show_all_btn, 1, 0)
        vis_grid.addWidget(self.clear_sel_btn, 1, 1)
        vis_layout.addLayout(vis_grid)

        sel_row = QHBoxLayout()
        sel_row.setSpacing(6)
        self.multi_select_btn = QPushButton("多选模式 (Ctrl)", vis_sec)
        self.multi_select_btn.setCheckable(True)
        self.multi_select_btn.setToolTip("开启后左键单击自动追加/反选，也可随时按住 Ctrl + 左键多选")
        self.selection_count_label = QLabel("已选: 0", vis_sec)
        sel_row.addWidget(self.multi_select_btn, stretch=1)
        sel_row.addWidget(self.selection_count_label)
        vis_layout.addLayout(sel_row)
        layout.addWidget(vis_sec)

        # 2. Geometry Editing (Expanded by default)
        geo_sec = _CollapsibleSection("几何节点与杆件编辑", panel, expanded=True)
        geo_layout = geo_sec.body_layout

        xyz_row = QHBoxLayout()
        xyz_row.setSpacing(4)
        self.node_x_spin = _CompactDoubleSpinBox(geo_sec)
        self.node_y_spin = _CompactDoubleSpinBox(geo_sec)
        self.node_z_spin = _CompactDoubleSpinBox(geo_sec)
        for axis, prefix, sp in (
            ("X", "X: ", self.node_x_spin),
            ("Y", "Y: ", self.node_y_spin),
            ("Z", "Z: ", self.node_z_spin),
        ):
            sp.setObjectName("compactCoordSpin")
            sp.setRange(-10000.0, 10000.0)
            sp.setDecimals(2)
            sp.setSingleStep(0.5)
            sp.setPrefix(prefix)
            sp.setToolTip(
                f"节点 {axis} 坐标 (m)：用于「移动节点」或「新增节点」，在视口点选节点时会自动回填"
            )
            xyz_row.addWidget(sp, stretch=1)
        geo_layout.addLayout(xyz_row)

        node_btn_grid = QGridLayout()
        node_btn_grid.setSpacing(4)
        self.move_node_btn = QPushButton("移动节点", geo_sec)
        self.add_node_btn = QPushButton("新增节点", geo_sec)
        self.delete_node_btn = QPushButton("删除节点", geo_sec)
        self.pick_connect_btn = QPushButton("视口连杆", geo_sec)
        self.pick_connect_btn.setCheckable(True)
        self.pick_connect_btn.setToolTip("开启后在 3D 视口依次点击两个节点直接生成杆件")
        node_btn_grid.addWidget(self.move_node_btn, 0, 0)
        node_btn_grid.addWidget(self.add_node_btn, 0, 1)
        node_btn_grid.addWidget(self.delete_node_btn, 1, 0)
        node_btn_grid.addWidget(self.pick_connect_btn, 1, 1)
        geo_layout.addLayout(node_btn_grid)

        conn_row = QHBoxLayout()
        conn_row.setSpacing(4)
        self.member_i_edit = QLineEdit(geo_sec)
        self.member_i_edit.setPlaceholderText("起点 ID")
        self.member_j_edit = QLineEdit(geo_sec)
        self.member_j_edit.setPlaceholderText("终点 ID")
        self.add_member_btn = QPushButton("连杆", geo_sec)
        conn_row.addWidget(self.member_i_edit, stretch=1)
        conn_row.addWidget(self.member_j_edit, stretch=1)
        conn_row.addWidget(self.add_member_btn)
        geo_layout.addLayout(conn_row)

        split_row = QHBoxLayout()
        split_row.setSpacing(4)
        self.split_segments_spin = _CompactSpinBox(geo_sec)
        self.split_segments_spin.setRange(2, 20)
        self.split_segments_spin.setValue(2)
        self.split_segments_spin.setSuffix(" 段")
        self.split_member_btn = QPushButton("打断杆件", geo_sec)
        self.delete_member_btn = QPushButton("删除杆件", geo_sec)
        split_row.addWidget(self.split_segments_spin)
        split_row.addWidget(self.split_member_btn, stretch=1)
        split_row.addWidget(self.delete_member_btn, stretch=1)
        geo_layout.addLayout(split_row)
        layout.addWidget(geo_sec)

        # 3. Section & role (Collapsed by default)
        sec_acc = _CollapsibleSection("截面与角色指派", panel, expanded=False)
        sec_form = QFormLayout()
        sec_form.setContentsMargins(0, 0, 0, 0)
        sec_form.setSpacing(6)
        sec_row = QHBoxLayout()
        sec_row.setSpacing(4)
        self.edit_section_combo = QComboBox(sec_acc)
        self.edit_section_combo.setEditable(True)
        self.edit_section_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.add_section_btn = QPushButton("新建...", sec_acc)
        self.add_section_btn.setToolTip("打开截面编辑器创建自定义 USM 截面")
        sec_row.addWidget(self.edit_section_combo, stretch=1)
        sec_row.addWidget(self.add_section_btn)
        self.edit_role_combo = QComboBox(sec_acc)
        self.edit_role_combo.addItem("(保持原角色)", "")
        for role_id, label in (
            ("column", "column (柱)"),
            ("beam", "beam (梁)"),
            ("brace", "brace (支撑)"),
            ("truss", "truss (桁架杆)"),
            ("other", "other (其他)"),
        ):
            self.edit_role_combo.addItem(label, role_id)
        self.apply_section_btn = QPushButton("应用截面/角色", sec_acc)
        self.edit_cardinal_combo = QComboBox(sec_acc)
        for cp_val, cp_label in (
            ("", "(保持原对齐)"),
            (8, "8: 顶中心 (梁)"),
            (10, "10: 形心 (柱/撑)"),
            (7, "7: 左上"),
            (9, "9: 右上"),
            (2, "2: 底中心"),
            (5, "5: 中中心"),
        ):
            self.edit_cardinal_combo.addItem(cp_label, cp_val)
        self.edit_beta_spin = QDoubleSpinBox(sec_acc)
        self.edit_beta_spin.setRange(-180.0, 180.0)
        self.edit_beta_spin.setDecimals(1)
        self.edit_beta_spin.setSingleStep(15.0)
        self.edit_beta_spin.setValue(0.0)
        self.edit_beta_spin.setSuffix("°")
        self.apply_alignment_btn = QPushButton("应用对齐/转角", sec_acc)

        sec_form.addRow("截面:", sec_row)
        sec_form.addRow("角色:", self.edit_role_combo)
        sec_form.addRow("对齐:", self.edit_cardinal_combo)
        sec_form.addRow("转角 β:", self.edit_beta_spin)
        sec_acc.body_layout.addLayout(sec_form)
        sec_acc.body_layout.addWidget(self.apply_section_btn)
        sec_acc.body_layout.addWidget(self.apply_alignment_btn)
        layout.addWidget(sec_acc)

        # 4. Node restraints (Collapsed by default)
        rest_acc = _CollapsibleSection("节点支座约束", panel, expanded=False)
        preset_row = QHBoxLayout()
        preset_row.setSpacing(4)
        preset_row.addWidget(QLabel("预设:", rest_acc))
        self.restraint_preset_combo = QComboBox(rest_acc)
        for key, label in (
            ("FIXED", "刚接 FIXED (全约束)"),
            ("PINNED", "铰接 PINNED (U1,U2,U3)"),
            ("ROLLER_Z", "竖向支承 ROLLER_Z (U3)"),
            ("FREE", "自由 FREE (释放全部)"),
        ):
            self.restraint_preset_combo.addItem(label, key)
        self.restraint_preset_combo.currentIndexChanged.connect(self._on_restraint_preset_changed)
        preset_row.addWidget(self.restraint_preset_combo, stretch=1)
        rest_acc.body_layout.addLayout(preset_row)

        dof_grid = QGridLayout()
        dof_grid.setSpacing(4)
        self.dof_checks: dict[str, QCheckBox] = {}
        for idx, dof_name in enumerate(("Ux", "Uy", "Uz", "Rx", "Ry", "Rz")):
            cb = QCheckBox(dof_name, rest_acc)
            cb.setChecked(True)
            self.dof_checks[dof_name] = cb
            dof_grid.addWidget(cb, idx // 3, idx % 3)
        rest_acc.body_layout.addLayout(dof_grid)
        self.apply_restraint_btn = QPushButton("应用支座到选中节点", rest_acc)
        rest_acc.body_layout.addWidget(self.apply_restraint_btn)
        layout.addWidget(rest_acc)

        # 5. Member end releases (Collapsed by default)
        rel_acc = _CollapsibleSection("杆端释放", panel, expanded=False)
        self.release_preset_combo = QComboBox(rel_acc)
        for key, label in (
            ("FIXED_FIXED", "两端刚接 (FIXED_FIXED)"),
            ("PIN_PIN", "两端铰接 (PIN_PIN)"),
            ("PIN_I", "i 端铰接 (PIN_I)"),
            ("PIN_J", "j 端铰接 (PIN_J)"),
        ):
            self.release_preset_combo.addItem(label, key)
        self.apply_release_btn = QPushButton("应用杆端释放", rel_acc)
        rel_acc.body_layout.addWidget(self.release_preset_combo)
        rel_acc.body_layout.addWidget(self.apply_release_btn)
        layout.addWidget(rel_acc)

        # 6. Loads (Point / Line / Area, collapsed by default)
        load_acc = _CollapsibleSection("荷载施加 (节点 / 线 / 面)", panel, expanded=False)
        self.load_acc = load_acc
        load_form = QFormLayout()
        load_form.setContentsMargins(0, 0, 0, 0)
        load_form.setSpacing(6)
        self.load_kind_combo = QComboBox(load_acc)
        self.load_kind_combo.addItem("节点荷载 (kN)", "point")
        self.load_kind_combo.addItem("梁线荷载 (kN/m)", "line")
        self.load_kind_combo.addItem("板面荷载 (kPa)", "area")

        self.load_scope_combo = QComboBox(load_acc)
        for scope_label, scope_key in (
            ("当前选区 (自动按类型)", "selected"),
            ("当前楼层全部同类", "current_story"),
            ("同截面全部构件", "same_section"),
            ("全模型全部同类", "all_model"),
        ):
            self.load_scope_combo.addItem(scope_label, scope_key)

        self.load_pattern_combo = QComboBox(load_acc)
        self.load_pattern_combo.setEditable(True)
        for pat in ("DEAD", "LIVE", "WIND_X", "WIND_Y"):
            self.load_pattern_combo.addItem(pat, pat)

        load_form.addRow("荷载类型:", self.load_kind_combo)
        load_form.addRow("作用范围:", self.load_scope_combo)
        load_form.addRow("工况:", self.load_pattern_combo)
        load_acc.body_layout.addLayout(load_form)

        self.load_inputs_stack = QStackedWidget(load_acc)

        # Page 0: Point load (kN)
        pt_page = QWidget(self.load_inputs_stack)
        pt_form = QFormLayout(pt_page)
        pt_form.setContentsMargins(0, 0, 0, 0)
        pt_form.setSpacing(6)
        self.fx_spin = _CompactDoubleSpinBox(pt_page)
        self.fy_spin = _CompactDoubleSpinBox(pt_page)
        self.fz_spin = _CompactDoubleSpinBox(pt_page)
        for sp in (self.fx_spin, self.fy_spin, self.fz_spin):
            sp.setRange(-100000.0, 100000.0)
            sp.setDecimals(2)
            sp.setSingleStep(5.0)
        self.fz_spin.setValue(-10.0)
        pt_form.addRow("Fx:", self.fx_spin)
        pt_form.addRow("Fy:", self.fy_spin)
        pt_form.addRow("Fz:", self.fz_spin)
        self.load_inputs_stack.addWidget(pt_page)

        # Page 1: Beam line load (kN/m, gravity downward positive)
        line_page = QWidget(self.load_inputs_stack)
        line_form = QFormLayout(line_page)
        line_form.setContentsMargins(0, 0, 0, 0)
        line_form.setSpacing(6)
        self.line_load_spin = _CompactDoubleSpinBox(line_page)
        self.line_load_spin.setRange(-100000.0, 100000.0)
        self.line_load_spin.setDecimals(2)
        self.line_load_spin.setSingleStep(1.0)
        self.line_load_spin.setValue(5.0)
        self.line_load_spin.setSuffix(" kN/m")
        line_form.addRow("线荷载(向下+):", self.line_load_spin)
        self.load_inputs_stack.addWidget(line_page)

        # Page 2: Slab/area surface load (kPa, gravity downward positive)
        area_page = QWidget(self.load_inputs_stack)
        area_form = QFormLayout(area_page)
        area_form.setContentsMargins(0, 0, 0, 0)
        area_form.setSpacing(6)
        self.area_load_spin = _CompactDoubleSpinBox(area_page)
        self.area_load_spin.setRange(-100000.0, 100000.0)
        self.area_load_spin.setDecimals(2)
        self.area_load_spin.setSingleStep(0.5)
        self.area_load_spin.setValue(2.0)
        self.area_load_spin.setSuffix(" kPa")
        area_form.addRow("面荷载(向下+):", self.area_load_spin)
        self.load_inputs_stack.addWidget(area_page)

        self.load_kind_combo.currentIndexChanged.connect(self.load_inputs_stack.setCurrentIndex)
        load_acc.body_layout.addWidget(self.load_inputs_stack)

        load_btn_row = QHBoxLayout()
        load_btn_row.setSpacing(4)
        self.apply_load_btn = QPushButton("施加荷载", load_acc)
        self.clear_load_btn = QPushButton("清除荷载", load_acc)
        load_btn_row.addWidget(self.apply_load_btn, stretch=1)
        load_btn_row.addWidget(self.clear_load_btn, stretch=1)
        load_acc.body_layout.addLayout(load_btn_row)
        layout.addWidget(load_acc)

        layout.addStretch(1)
        scroll.setWidget(panel)
        wrapper_layout.addWidget(scroll, stretch=1)

        # Sticky bottom session bar
        act_bar = QFrame(wrapper)
        act_bar.setObjectName("collapsibleSection")
        act_layout = QHBoxLayout(act_bar)
        act_layout.setContentsMargins(6, 6, 6, 6)
        act_layout.setSpacing(4)
        self.undo_btn = QPushButton("撤销", act_bar)
        self.redo_btn = QPushButton("重做", act_bar)
        self.validate_btn = QPushButton("校验", act_bar)
        self.save_usm_btn = QPushButton("保存", act_bar)
        act_layout.addWidget(self.undo_btn, stretch=1)
        act_layout.addWidget(self.redo_btn, stretch=1)
        act_layout.addWidget(self.validate_btn, stretch=1)
        act_layout.addWidget(self.save_usm_btn, stretch=1)
        wrapper_layout.addWidget(act_bar)

        return wrapper

    # ------------------------------------------------------------------
    # Tab 2: Abaqus VTU & Clip Box
    # ------------------------------------------------------------------

    def _build_clip_vtu_tab(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel = QWidget(scroll)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 2, 6, 2)
        layout.setSpacing(6)

        # 1. Abaqus VTU (Primary, expanded by default)
        vtu_acc = _CollapsibleSection("Abaqus VTU 局部应力与剖切", panel, expanded=True)
        vtu_layout = vtu_acc.body_layout
        vtu_form = QFormLayout()
        vtu_form.setContentsMargins(0, 0, 0, 0)
        vtu_form.setSpacing(6)
        self.vtu_scalar_combo = QComboBox(vtu_acc)
        for key, label in (
            ("Mises_MPa", "Mises 包络应力 Env (MPa)"),
            ("Mises_SNEG_MPa", "Mises 下表面 SNEG (MPa)"),
            ("Mises_SPOS_MPa", "Mises 上表面 SPOS (MPa)"),
            ("PEEQ", "等效塑性应变 PEEQ"),
            ("U_mag_mm", "节点位移 U (mm)"),
        ):
            self.vtu_scalar_combo.addItem(label, key)
        vtu_form.addRow("物理场:", self.vtu_scalar_combo)
        vtu_layout.addLayout(vtu_form)

        vtu_btn_row = QHBoxLayout()
        vtu_btn_row.setSpacing(4)
        self.load_vtu_btn = QPushButton("加载 VTU...", vtu_acc)
        self.exit_vtu_btn = QPushButton("返回整体", vtu_acc)
        self.exit_vtu_btn.setEnabled(False)
        vtu_btn_row.addWidget(self.load_vtu_btn, stretch=1)
        vtu_btn_row.addWidget(self.exit_vtu_btn, stretch=1)
        vtu_layout.addLayout(vtu_btn_row)

        vtu_cut_row = QHBoxLayout()
        vtu_cut_row.setSpacing(4)
        self.vtu_cut_enable_check = QCheckBox("剖切", vtu_acc)
        self.vtu_cut_invert_check = QCheckBox("反转", vtu_acc)
        self.vtu_deform_check = QCheckBox("变形", vtu_acc)
        self.vtu_deform_check.setChecked(False)
        vtu_cut_row.addWidget(self.vtu_cut_enable_check)
        vtu_cut_row.addWidget(self.vtu_cut_invert_check)
        vtu_cut_row.addWidget(self.vtu_deform_check)
        vtu_layout.addLayout(vtu_cut_row)

        cut_form = QFormLayout()
        cut_form.setContentsMargins(0, 0, 0, 0)
        cut_form.setSpacing(6)
        self.vtu_cut_axis_combo = QComboBox(vtu_acc)
        for ax_key, ax_label in (
            ("x", "X 平面 (YZ 纵剖)"),
            ("y", "Y 平面 (XZ 纵剖)"),
            ("z", "Z 平面 (XY 水平剖)"),
        ):
            self.vtu_cut_axis_combo.addItem(ax_label, ax_key)
        cut_form.addRow("剖切面:", self.vtu_cut_axis_combo)

        slider_row = QHBoxLayout()
        slider_row.setSpacing(4)
        self.vtu_cut_slider = QSlider(Qt.Orientation.Horizontal, vtu_acc)
        self.vtu_cut_slider.setRange(1, 99)
        self.vtu_cut_slider.setValue(50)
        self.vtu_cut_pos_label = QLabel("50%", vtu_acc)
        slider_row.addWidget(self.vtu_cut_slider, stretch=1)
        slider_row.addWidget(self.vtu_cut_pos_label)
        cut_form.addRow("位置:", slider_row)
        vtu_layout.addLayout(cut_form)

        self.vtu_export_cuts_btn = QPushButton("导出四向剖切图...", vtu_acc)
        self.vtu_export_cuts_btn.setEnabled(False)
        vtu_layout.addWidget(self.vtu_export_cuts_btn)
        layout.addWidget(vtu_acc)

        # 2. 3D Clipping Box (Collapsed by default)
        clip_acc = _CollapsibleSection("三维盒体剖切", panel, expanded=False)
        clip_layout = clip_acc.body_layout

        top_row = QHBoxLayout()
        self.clip_enable_check = QCheckBox("启用剖切", clip_acc)
        self.reset_clip_btn = QPushButton("重置剖切", clip_acc)
        top_row.addWidget(self.clip_enable_check)
        top_row.addStretch(1)
        top_row.addWidget(self.reset_clip_btn)
        clip_layout.addLayout(top_row)

        self.clip_spins: dict[str, QSpinBox] = {}
        clip_form = QFormLayout()
        clip_form.setContentsMargins(0, 0, 0, 0)
        clip_form.setSpacing(4)
        for axis_key, label, default_val in (
            ("x_min", "X 下限 (%)", 0),
            ("x_max", "X 上限 (%)", 100),
            ("y_min", "Y 下限 (%)", 0),
            ("y_max", "Y 上限 (%)", 100),
            ("z_min", "Z 下限 (%)", 0),
            ("z_max", "Z 上限 (%)", 100),
        ):
            sp = _CompactSpinBox(clip_acc)
            sp.setRange(0, 100)
            sp.setValue(default_val)
            sp.setSingleStep(5)
            self.clip_spins[axis_key] = sp
            clip_form.addRow(label, sp)
        clip_layout.addLayout(clip_form)
        layout.addWidget(clip_acc)

        # 3. Fine render style (Collapsed by default)
        style_acc = _CollapsibleSection("显示精细调节", panel, expanded=False)
        style_form = QFormLayout()
        style_form.setContentsMargins(0, 0, 0, 0)
        style_form.setSpacing(6)
        self.line_width_spin = QDoubleSpinBox(style_acc)
        self.line_width_spin.setRange(1.0, 12.0)
        self.line_width_spin.setDecimals(1)
        self.line_width_spin.setSingleStep(0.5)
        self.line_width_spin.setValue(4.5)

        self.area_opacity_slider = QSlider(Qt.Orientation.Horizontal, style_acc)
        self.area_opacity_slider.setRange(0, 100)
        self.area_opacity_slider.setValue(55)

        self.show_all_labels_check = QCheckBox("显示全部构件数值", style_acc)
        self.show_all_labels_check.setChecked(True)

        self.label_font_size_spin = QSpinBox(style_acc)
        self.label_font_size_spin.setRange(6, 32)
        self.label_font_size_spin.setValue(10)
        self.label_font_size_spin.setSuffix(" pt")

        self.label_font_family_combo = QComboBox(style_acc)
        for fam_key, fam_label in (
            ("arial", "Arial (无衬线)"),
            ("courier", "Courier (等宽)"),
            ("times", "Times (衬线)"),
        ):
            self.label_font_family_combo.addItem(fam_label, fam_key)

        self.export_scale_combo = QComboBox(style_acc)
        for sc_val, sc_label in (
            (1, "1x (视口原始分辨率)"),
            (2, "2x (高清 · 推荐)"),
            (3, "3x (超清 4K)"),
        ):
            self.export_scale_combo.addItem(sc_label, sc_val)
        self.export_scale_combo.setCurrentIndex(1)

        style_form.addRow("线宽:", self.line_width_spin)
        style_form.addRow("板透明度:", self.area_opacity_slider)
        style_form.addRow("标注:", self.show_all_labels_check)
        style_form.addRow("字号:", self.label_font_size_spin)
        style_form.addRow("字体:", self.label_font_family_combo)
        style_form.addRow("导出:", self.export_scale_combo)
        style_acc.body_layout.addLayout(style_form)
        layout.addWidget(style_acc)

        layout.addStretch(1)
        scroll.setWidget(panel)
        return scroll

    # ------------------------------------------------------------------
    # Tab 3: Solve, Code Check & Calculation Book
    # ------------------------------------------------------------------

    def _build_solve_tab(self) -> QWidget:
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(6)

        wf_sec = _CollapsibleSection("工程分析与报告联动", panel, expanded=True)
        proj_dir_row = QHBoxLayout()
        proj_dir_row.setSpacing(4)
        proj_dir_row.addWidget(QLabel("工程目录:", wf_sec))
        self.project_dir_edit = QLineEdit(wf_sec)
        self.project_dir_edit.setReadOnly(True)
        self.project_dir_edit.setPlaceholderText("默认跟随当前模型目录")
        self.browse_project_dir_btn = QPushButton("选择...", wf_sec)
        self.browse_project_dir_btn.setMaximumWidth(56)
        self.open_project_dir_btn = QPushButton("打开", wf_sec)
        self.open_project_dir_btn.setMaximumWidth(48)
        proj_dir_row.addWidget(self.project_dir_edit, stretch=1)
        proj_dir_row.addWidget(self.browse_project_dir_btn)
        proj_dir_row.addWidget(self.open_project_dir_btn)
        wf_sec.body_layout.addLayout(proj_dir_row)

        wf_grid = QGridLayout()
        wf_grid.setSpacing(4)
        self.etabs_solve_btn = QPushButton("ETABS 求解", wf_sec)
        self.yjk_solve_btn = QPushButton("YJK 求解", wf_sec)
        self.yjk_params_btn = QPushButton("YJK 前处理参数", wf_sec)
        self.yjk_export_btn = QPushButton("YJK 导出 (.ydb)", wf_sec)
        self.handoff_btn = QPushButton("节点下传", wf_sec)
        self.abaqus_run_btn = QPushButton("Abaqus 求解", wf_sec)
        self.code_check_btn = QPushButton("GB 规范校核", wf_sec)
        self.report_btn = QPushButton("生成计算书", wf_sec)
        wf_grid.addWidget(self.etabs_solve_btn, 0, 0)
        wf_grid.addWidget(self.yjk_solve_btn, 0, 1)
        wf_grid.addWidget(self.yjk_params_btn, 1, 0)
        wf_grid.addWidget(self.yjk_export_btn, 1, 1)
        wf_grid.addWidget(self.handoff_btn, 2, 0)
        wf_grid.addWidget(self.abaqus_run_btn, 2, 1)
        wf_grid.addWidget(self.code_check_btn, 3, 0)
        wf_grid.addWidget(self.report_btn, 3, 1)
        wf_sec.body_layout.addLayout(wf_grid)
        layout.addWidget(wf_sec)

        tbl_sec = _CollapsibleSection("规范校核明细 (点击定位)", panel, expanded=True)
        self.code_table = QTableWidget(0, 4, tbl_sec)
        self.code_table.setHorizontalHeaderLabels(["构件", "截面", "比值", "状态"])
        self.code_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.code_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.code_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.code_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.code_table.cellClicked.connect(self._on_code_table_clicked)
        tbl_sec.body_layout.addWidget(self.code_table)
        layout.addWidget(tbl_sec, stretch=1)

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
        current_pat = self.load_pattern_combo.currentText().strip()
        self.edit_section_combo.clear()
        self.load_pattern_combo.clear()
        default_patterns = ("DEAD", "LIVE", "WIND_X", "WIND_Y")
        patterns: list[str] = []
        if model is not None:
            for sec in model.sections:
                self.edit_section_combo.addItem(sec.id, sec.id)
            if current_sec and self.edit_section_combo.findText(current_sec) >= 0:
                self.edit_section_combo.setCurrentText(current_sec)
            for lp in model.load_patterns:
                if lp.id not in patterns:
                    patterns.append(lp.id)
        for pat in default_patterns:
            if pat not in patterns:
                patterns.append(pat)
        for pat in patterns:
            self.load_pattern_combo.addItem(pat, pat)
        if current_pat:
            idx = self.load_pattern_combo.findText(current_pat)
            if idx >= 0:
                self.load_pattern_combo.setCurrentIndex(idx)
            else:
                self.load_pattern_combo.setCurrentText(current_pat)

    @staticmethod
    def _style_code_status_item(
        item: QTableWidgetItem,
        status: str,
        tokens: dict[str, str],
    ) -> None:
        if status == "FAIL":
            bg_key, fg_key = "status_err_bg", "status_err_fg"
        elif status == "WARN":
            bg_key, fg_key = "status_warn_bg", "status_warn_fg"
        else:
            bg_key, fg_key = "status_ok_bg", "status_ok_fg"
        item.setBackground(QColor(tokens[bg_key]))
        item.setForeground(QColor(tokens[fg_key]))

    def apply_theme(self, light: bool) -> None:
        """Update theme polarity and re-color status badges in ``code_table``."""
        self._light_theme = bool(light)
        tokens = get_theme_tokens(self._light_theme)
        for r_idx in range(self.code_table.rowCount()):
            st_item = self.code_table.item(r_idx, 3)
            if st_item is not None:
                self._style_code_status_item(st_item, st_item.text(), tokens)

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

        tokens = get_theme_tokens(self._light_theme)
        self.code_table.setRowCount(len(rows))
        for r_idx, (mid, desc, ratio, status) in enumerate(rows):
            self.code_table.setItem(r_idx, 0, QTableWidgetItem(mid))
            self.code_table.setItem(r_idx, 1, QTableWidgetItem(desc))
            ratio_item = QTableWidgetItem(f"{ratio:.3f}")
            ratio_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.code_table.setItem(r_idx, 2, ratio_item)

            st_item = QTableWidgetItem(status)
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._style_code_status_item(st_item, status, tokens)
            self.code_table.setItem(r_idx, 3, st_item)

    def _on_code_table_clicked(self, row: int, _col: int) -> None:
        item = self.code_table.item(row, 0)
        if item is not None:
            self.code_row_selected.emit(item.text())


__all__ = ["BackgroundTaskWorker", "ManualOpsPanel"]
