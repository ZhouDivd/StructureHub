"""Document-style viewport tabs (Global 3D / Abaqus VTU / Results Table) for StructAI VTK Workbench."""

from __future__ import annotations

from typing import Any

import pyvista as pv
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

_VTU_SCALAR_ITEMS: tuple[tuple[str, str], ...] = (
    ("Mises_MPa", "Mises 包络应力 Env (MPa)"),
    ("Mises_SNEG_MPa", "Mises 下表面 SNEG (MPa)"),
    ("Mises_SPOS_MPa", "Mises 上表面 SPOS (MPa)"),
    ("PEEQ", "等效塑性应变 PEEQ"),
    ("U_mag_mm", "节点位移 U (mm)"),
)


class DocumentViewportTabs(QWidget):
    """Tabbed central viewport for Global 3D, VTU, Results, 2D Layout, Walkthrough, and split views."""

    activeTabChanged = Signal(int)
    splitCompareToggled = Signal(bool)
    layout2dSplitToggled = Signal(bool)
    backToGlobalRequested = Signal()

    def __init__(
        self,
        *,
        global_widget: QWidget,
        results_table_widget: QWidget | None = None,
        layout2d_widget: QWidget | None = None,
        walkthrough_widget: QWidget | None = None,
        headless: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("DocumentViewportTabs")
        self._headless = headless
        self._split_active = False
        self._layout2d_split_active = False
        self._layout2d_split_sizes: list[int] | None = None
        self._global_widget = global_widget

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.tab_widget = QTabWidget(self)
        self.tab_widget.setObjectName("documentTabs")
        self.tab_widget.setDocumentMode(True)
        self.tab_widget.currentChanged.connect(self.activeTabChanged.emit)
        root_layout.addWidget(self.tab_widget)

        # Tab 0: Global 3D (with dynamic right slot for VTU side-by-side comparison)
        self.global_page = QWidget(self.tab_widget)
        global_layout = QVBoxLayout(self.global_page)
        global_layout.setContentsMargins(0, 0, 0, 0)
        global_layout.setSpacing(0)

        self.global_splitter = QSplitter(Qt.Orientation.Horizontal, self.global_page)
        self.global_splitter.setChildrenCollapsible(False)
        self.global_splitter.setHandleWidth(7)
        self.global_splitter.setOpaqueResize(True)
        # The persistent 296px inspector leaves less room for 2D/3D split mode.
        # Ignore the VTK host's large size hint horizontally so the user can
        # still allocate ~70% to the 2D editor while keeping a 250px 3D view.
        global_widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.global_splitter.addWidget(global_widget)
        global_layout.addWidget(self.global_splitter)
        self.tab_widget.addTab(self.global_page, "整体结构 3D")

        # Tab 1: Abaqus Node VTU
        self.vtu_page = QWidget(self.tab_widget)
        vtu_layout = QVBoxLayout(self.vtu_page)
        vtu_layout.setContentsMargins(0, 0, 0, 0)
        vtu_layout.setSpacing(0)

        self.vtu_sub_bar = QFrame(self.vtu_page)
        self.vtu_sub_bar.setObjectName("vtuSubBar")
        sub_bar_layout = QHBoxLayout(self.vtu_sub_bar)
        sub_bar_layout.setContentsMargins(8, 4, 8, 4)
        sub_bar_layout.setSpacing(8)

        self.vtu_path_label = QLabel("未加载 Abaqus VTU", self.vtu_sub_bar)
        sub_bar_layout.addWidget(self.vtu_path_label, stretch=1)

        self.vtu_scalar_combo = QComboBox(self.vtu_sub_bar)
        for key, label in _VTU_SCALAR_ITEMS:
            self.vtu_scalar_combo.addItem(label, key)
        sub_bar_layout.addWidget(self.vtu_scalar_combo)

        self.vtu_cut_quick_check = QCheckBox("剖切", self.vtu_sub_bar)
        sub_bar_layout.addWidget(self.vtu_cut_quick_check)

        self.vtu_split_btn = QPushButton("整体-节点分屏对照", self.vtu_sub_bar)
        self.vtu_split_btn.setCheckable(True)
        self.vtu_split_btn.toggled.connect(self._on_split_btn_toggled)
        sub_bar_layout.addWidget(self.vtu_split_btn)

        self.vtu_back_btn = QPushButton("返回整体", self.vtu_sub_bar)
        self.vtu_back_btn.clicked.connect(self.backToGlobalRequested.emit)
        sub_bar_layout.addWidget(self.vtu_back_btn)

        vtu_layout.addWidget(self.vtu_sub_bar)

        self.vtu_canvas_host = QWidget(self.vtu_page)
        self._vtu_host_layout = QVBoxLayout(self.vtu_canvas_host)
        self._vtu_host_layout.setContentsMargins(0, 0, 0, 0)
        self._vtu_host_layout.setSpacing(0)

        self.vtu_canvas_frame = QFrame(self.vtu_canvas_host)
        vtu_frame_layout = QVBoxLayout(self.vtu_canvas_frame)
        vtu_frame_layout.setContentsMargins(0, 0, 0, 0)
        vtu_frame_layout.setSpacing(0)

        if self._headless:
            self.vtu_placeholder = QLabel("Headless VTU Offscreen Viewport", self.vtu_canvas_frame)
            self.vtu_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.vtu_placeholder.setStyleSheet("color: #64748b; font-size: 13px;")
            vtu_frame_layout.addWidget(self.vtu_placeholder)
            self.vtu_plotter: Any = pv.Plotter(off_screen=True, window_size=(900, 680))
        else:
            from pyvistaqt import QtInteractor

            self.vtu_plotter = QtInteractor(self.vtu_canvas_frame)
            vtu_frame_layout.addWidget(self.vtu_plotter.interactor)

        self._vtu_host_layout.addWidget(self.vtu_canvas_frame)
        vtu_layout.addWidget(self.vtu_canvas_host, stretch=1)
        self.tab_widget.addTab(self.vtu_page, "Abaqus 节点 VTU")

        # Tab 2 (optional): Results Data Table
        self.results_page = results_table_widget
        self._results_tab_index: int | None = None
        if results_table_widget is not None:
            self._results_tab_index = self.tab_widget.addTab(results_table_widget, "结果数据表")

        # 2D Semantic Structural Layout Editor
        self._layout2d_host = QWidget(self.tab_widget)
        self._layout2d_host_layout = QVBoxLayout(self._layout2d_host)
        self._layout2d_host_layout.setContentsMargins(0, 0, 0, 0)
        self._layout2d_host_layout.setSpacing(0)
        self.layout2d_widget = layout2d_widget
        if layout2d_widget is not None:
            self._layout2d_host_layout.addWidget(layout2d_widget)
        self._layout2d_tab_index = self.tab_widget.addTab(self._layout2d_host, "2D 布置")

        # Tab 4 (optional): Interactive 3D Walkthrough
        self.walkthrough_widget = walkthrough_widget
        self._walkthrough_tab_index: int | None = None
        if walkthrough_widget is not None:
            self._walkthrough_tab_index = self.tab_widget.addTab(walkthrough_widget, "游戏漫游")

    def _on_split_btn_toggled(self, checked: bool) -> None:
        self.set_global_vtu_split(checked)
        self.splitCompareToggled.emit(checked)

    def current_index(self) -> int:
        """Return the active tab index."""
        return self.tab_widget.currentIndex()

    def set_current_index(self, index: int) -> None:
        """Switch to the tab at *index*."""
        self.tab_widget.setCurrentIndex(index)

    def show_global_tab(self) -> None:
        """Switch to the Global 3D viewport tab."""
        self.set_current_index(0)

    def show_vtu_tab(self) -> None:
        """Switch to the Abaqus Node VTU viewport tab."""
        self.set_current_index(1)

    def show_results_table_tab(self) -> None:
        """Open results in the bottom Result Center when attached, else legacy tab."""
        result_center = getattr(self, "results_center", None)
        if result_center is not None:
            result_center.show_results()
            return
        if self._results_tab_index is not None:
            self.set_current_index(self._results_tab_index)

    def show_layout2d_tab(self) -> None:
        """Switch to the 2D Semantic Layout tab (or Global split view if active)."""
        if self._layout2d_split_active:
            self.set_current_index(0)
        else:
            self.set_current_index(self._layout2d_tab_index)

    def is_layout2d_tab_active(self) -> bool:
        """Return True when the 2D Semantic Layout tab is currently selected."""
        return self.current_index() == self._layout2d_tab_index

    def show_walkthrough_tab(self) -> None:
        """Switch to the interactive 3D walkthrough tab if attached."""
        if self._walkthrough_tab_index is not None:
            self.set_current_index(self._walkthrough_tab_index)

    def is_walkthrough_tab_active(self) -> bool:
        """Return True when the interactive 3D walkthrough tab is currently selected."""
        return (
            self._walkthrough_tab_index is not None
            and self.current_index() == self._walkthrough_tab_index
        )

    def is_split_active(self) -> bool:
        """Return whether Global 3D + Abaqus VTU side-by-side split is active."""
        return self._split_active

    def is_layout2d_split_active(self) -> bool:
        """Return whether 2D Layout (left) + Global 3D (right) side-by-side split is active."""
        return self._layout2d_split_active

    def set_global_vtu_split(self, enabled: bool) -> None:
        """Toggle side-by-side Global 3D (left) and Abaqus VTU (right) comparison."""
        enabled = bool(enabled)
        if enabled and self._layout2d_split_active:
            self.set_layout2d_split(False)
        self._split_active = enabled
        with QSignalBlocker(self.vtu_split_btn):
            self.vtu_split_btn.setChecked(enabled)

        if enabled:
            self._vtu_host_layout.removeWidget(self.vtu_canvas_frame)
            if self.global_splitter.indexOf(self.vtu_canvas_frame) == -1:
                self.global_splitter.insertWidget(1, self.vtu_canvas_frame)
            self.vtu_canvas_frame.show()
            self.global_splitter.setSizes([600, 500])
            self.set_current_index(0)
        else:
            if self.global_splitter.indexOf(self.vtu_canvas_frame) != -1:
                self.vtu_canvas_frame.setParent(self.vtu_canvas_host)
            if self._vtu_host_layout.indexOf(self.vtu_canvas_frame) == -1:
                self._vtu_host_layout.addWidget(self.vtu_canvas_frame)
            self.vtu_canvas_frame.show()

    def set_layout2d_split(self, enabled: bool) -> None:
        """Toggle side-by-side 2D Layout (left) and Global 3D (right) linked view."""
        if self.layout2d_widget is None:
            return
        enabled = bool(enabled)
        if enabled and self._split_active:
            self.set_global_vtu_split(False)
        self._layout2d_split_active = enabled

        if enabled:
            self._layout2d_host_layout.removeWidget(self.layout2d_widget)
            if self.global_splitter.indexOf(self.layout2d_widget) == -1:
                self.global_splitter.insertWidget(0, self.layout2d_widget)
            self.layout2d_widget.show()
            if self._layout2d_split_sizes and all(s > 100 for s in self._layout2d_split_sizes):
                self.global_splitter.setSizes(self._layout2d_split_sizes)
            else:
                total_w = max(720, self.global_splitter.width() or self.width())
                left_w = total_w // 2
                self.global_splitter.setSizes([left_w, max(260, total_w - left_w)])
            self.set_current_index(0)
        else:
            if self.global_splitter.indexOf(self.layout2d_widget) != -1:
                cur_sizes = self.global_splitter.sizes()
                if len(cur_sizes) >= 2 and all(s > 100 for s in cur_sizes[:2]):
                    self._layout2d_split_sizes = list(cur_sizes[:2])
                self.layout2d_widget.setParent(self._layout2d_host)
            if self._layout2d_host_layout.indexOf(self.layout2d_widget) == -1:
                self._layout2d_host_layout.addWidget(self.layout2d_widget)
            self.layout2d_widget.show()
            self.set_current_index(self._layout2d_tab_index)
        self.layout2dSplitToggled.emit(enabled)

    def set_vtu_loaded(self, vtu_name: str | None) -> None:
        """Update the VTU sub-bar label with the loaded file name or default text."""
        self.vtu_path_label.setText(vtu_name or "未加载 Abaqus VTU")

    def shutdown(self) -> None:
        """Safely close the VTU plotter and walkthrough asset server during teardown."""
        try:
            plotter = getattr(self, "vtu_plotter", None)
            if plotter is not None:
                plotter.close()
        except Exception:
            pass
        try:
            wt = getattr(self, "walkthrough_widget", None)
            if wt is not None and callable(getattr(wt, "cleanup", None)):
                wt.cleanup()
        except Exception:
            pass


__all__ = ["DocumentViewportTabs"]
