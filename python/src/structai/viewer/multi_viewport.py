"""Multi-viewport (1x2 / 2x2) side-by-side comparison grid for StructAI VTK Workbench."""

from __future__ import annotations

from typing import Any

import pyvista as pv
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel
from structai.viewer.render import populate_plotter
from structai.viewer.scene import build_scene
from structai.viewer.state import DisplayOptions, ViewerFilter, ViewerMode, available_cases

_PANE_MODES: tuple[tuple[str, str], ...] = (
    ("模型 / Model", ViewerMode.MODEL.value),
    ("变形 / Deformed", ViewerMode.DEFORMED.value),
    ("内力 / Force", ViewerMode.FORCE_DIAGRAM.value),
    ("振型 / Modal", ViewerMode.MODAL.value),
    ("应力比 / Util", ViewerMode.UTILIZATION.value),
)


class _SubViewportPane(QFrame):
    """Single viewport cell inside ``MultiViewportGrid``."""

    def __init__(
        self,
        index: int,
        *,
        headless: bool,
        on_changed: Any,
        on_camera_moved: Any,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.index = index
        self._headless = headless
        self._updating = False
        self._on_changed = on_changed
        self._on_camera_moved = on_camera_moved
        self._iren_observer_tag: int | None = None

        self.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(2)

        bar = QHBoxLayout()
        bar.setContentsMargins(6, 2, 6, 2)
        bar.setSpacing(6)
        bar.addWidget(QLabel(f"视口 {index + 1}", self))

        self.mode_combo = QComboBox(self)
        for label, val in _PANE_MODES:
            self.mode_combo.addItem(label, val)
        self.mode_combo.currentIndexChanged.connect(self._emit_change)
        bar.addWidget(self.mode_combo)

        self.case_combo = QComboBox(self)
        self.case_combo.setMinimumWidth(110)
        self.case_combo.currentIndexChanged.connect(self._emit_change)
        bar.addWidget(self.case_combo, stretch=1)
        layout.addLayout(bar)

        if headless:
            self.placeholder = QLabel(f"Offscreen Pane {index + 1}", self)
            self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(self.placeholder, stretch=1)
            self.plotter: Any = pv.Plotter(off_screen=True, window_size=(640, 480))
        else:
            from pyvistaqt import QtInteractor

            self.plotter = QtInteractor(self)
            layout.addWidget(self.plotter.interactor, stretch=1)
            iren = getattr(self.plotter, "iren", None)
            if iren is not None:
                self._iren_observer_tag = iren.add_observer(
                    "EndInteractionEvent", self._on_end_interaction
                )

    def _emit_change(self) -> None:
        if not self._updating:
            self._on_changed(self.index)

    def _on_end_interaction(self, _obj: Any, _evt: str) -> None:
        self._on_camera_moved(self.index)

    def set_cases(self, cases: list[str], default_case: str, default_mode: str) -> None:
        self._updating = True
        try:
            self.case_combo.clear()
            if cases:
                for c in cases:
                    self.case_combo.addItem(c, c)
                c_idx = self.case_combo.findData(default_case)
                if c_idx >= 0:
                    self.case_combo.setCurrentIndex(c_idx)
            else:
                self.case_combo.addItem("(无工况)", "")

            m_idx = self.mode_combo.findData(default_mode)
            if m_idx >= 0:
                self.mode_combo.setCurrentIndex(m_idx)
        finally:
            self._updating = False

    def selected_mode(self) -> ViewerMode:
        raw = str(self.mode_combo.currentData() or ViewerMode.MODEL.value)
        try:
            return ViewerMode(raw)
        except ValueError:
            return ViewerMode.MODEL

    def selected_case(self) -> str:
        return str(self.case_combo.currentData() or "")

    def render_model(
        self,
        model: UsmModel,
        base_options: DisplayOptions,
        flt: ViewerFilter,
        *,
        reset_camera: bool = True,
    ) -> None:
        opts = base_options.model_copy(
            update={
                "mode": self.selected_mode(),
                "case_name": self.selected_case() or base_options.case_name,
            }
        )
        scene = build_scene(model, options=opts, flt=flt)
        populate_plotter(self.plotter, model, scene, opts, reset_camera=reset_camera)
        if not reset_camera:
            try:
                self.plotter.render()
            except Exception:
                pass

    def close_plotter(self) -> None:
        iren = getattr(self.plotter, "iren", None)
        if iren is not None and self._iren_observer_tag is not None:
            try:
                iren.remove_observer(self._iren_observer_tag)
            except Exception:
                pass
            self._iren_observer_tag = None
        try:
            self.plotter.close()
        except Exception:
            pass


class MultiViewportGrid(QWidget):
    """1x2 or 2x2 split-viewport container for comparing multiple load cases/modes."""

    def __init__(self, *, headless: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._headless = headless
        self._layout_kind: str = "1x1"
        self._panes: list[_SubViewportPane] = []
        self._model: UsmModel | None = None
        self._base_options: DisplayOptions = DisplayOptions()
        self._filter: ViewerFilter = ViewerFilter()
        self._syncing_camera = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(2)

        ctrl = QHBoxLayout()
        ctrl.setContentsMargins(8, 2, 8, 2)
        ctrl.setSpacing(8)
        self.sync_cam_check = QCheckBox("同步视角 / Sync Camera", self)
        self.sync_cam_check.setChecked(False)
        self.sync_cam_check.setToolTip("勾选后在一个视口旋转/缩放时同步更新其他分屏视口")
        ctrl.addWidget(self.sync_cam_check)

        self.sync_now_btn = QPushButton("对齐视角", self)
        self.sync_now_btn.clicked.connect(lambda: self.sync_cameras_from(0))
        ctrl.addWidget(self.sync_now_btn)
        ctrl.addStretch(1)
        root.addLayout(ctrl)

        self._grid_host = QWidget(self)
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(2, 2, 2, 2)
        self._grid.setSpacing(4)
        root.addWidget(self._grid_host, stretch=1)

    @property
    def layout_kind(self) -> str:
        return self._layout_kind

    @property
    def panes(self) -> list[_SubViewportPane]:
        return list(self._panes)

    def set_layout_kind(
        self,
        kind: str,
        model: UsmModel | None,
        base_options: DisplayOptions,
        flt: ViewerFilter,
    ) -> None:
        """Build ``1x2`` or ``2x2`` panes (or tear down for ``1x1``)."""
        self._model = model
        self._base_options = base_options.model_copy(deep=True)
        self._filter = flt.model_copy(deep=True)

        if kind == self._layout_kind and self._panes:
            self.refresh_all(model, base_options, flt)
            return

        self.shutdown()
        self._layout_kind = kind
        if kind not in ("1x2", "2x2"):
            return

        rows, cols = (1, 2) if kind == "1x2" else (2, 2)
        cases = available_cases(model) if model is not None else []
        default_modes = (
            [base_options.mode.value, ViewerMode.DEFORMED.value]
            if kind == "1x2"
            else [
                ViewerMode.MODEL.value,
                ViewerMode.DEFORMED.value,
                ViewerMode.FORCE_DIAGRAM.value,
                ViewerMode.UTILIZATION.value,
            ]
        )

        for idx in range(rows * cols):
            pane = _SubViewportPane(
                idx,
                headless=self._headless,
                on_changed=self._on_pane_changed,
                on_camera_moved=self._on_pane_camera_moved,
                parent=self._grid_host,
            )
            chosen_case = cases[idx % len(cases)] if cases else ""
            pane.set_cases(cases, chosen_case, default_modes[idx])
            self._panes.append(pane)
            self._grid.addWidget(pane, idx // cols, idx % cols)

        if model is not None:
            for pane in self._panes:
                pane.render_model(model, self._base_options, self._filter, reset_camera=True)

    def refresh_all(
        self,
        model: UsmModel | None,
        base_options: DisplayOptions,
        flt: ViewerFilter,
        *,
        reset_camera: bool = False,
    ) -> None:
        self._model = model
        self._base_options = base_options.model_copy(deep=True)
        self._filter = flt.model_copy(deep=True)
        if model is None or not self._panes:
            return
        for pane in self._panes:
            pane.render_model(model, self._base_options, self._filter, reset_camera=reset_camera)

    def sync_cameras_from(self, source_index: int) -> None:
        if self._syncing_camera or not (0 <= source_index < len(self._panes)):
            return
        self._syncing_camera = True
        try:
            src_plotter = self._panes[source_index].plotter
            cam_pos = src_plotter.camera_position
            src_cam = getattr(src_plotter, "camera", None)
            parallel = bool(src_cam.GetParallelProjection()) if src_cam is not None else False
            parallel_scale = float(src_cam.GetParallelScale()) if src_cam is not None else None
            for i, pane in enumerate(self._panes):
                if i == source_index:
                    continue
                try:
                    dst_cam = getattr(pane.plotter, "camera", None)
                    if dst_cam is not None:
                        if parallel:
                            pane.plotter.enable_parallel_projection()
                        else:
                            pane.plotter.disable_parallel_projection()
                    pane.plotter.camera_position = cam_pos
                    if dst_cam is not None and parallel_scale is not None:
                        dst_cam.SetParallelScale(parallel_scale)
                    if getattr(pane.plotter, "renderer", None) is not None:
                        pane.plotter.renderer.ResetCameraClippingRange()
                    pane.plotter.render()
                except Exception:
                    pass
        except Exception:
            pass
        finally:
            self._syncing_camera = False

    def _on_pane_changed(self, index: int) -> None:
        if self._model is None or not (0 <= index < len(self._panes)):
            return
        self._panes[index].render_model(
            self._model, self._base_options, self._filter, reset_camera=False
        )

    def _on_pane_camera_moved(self, index: int) -> None:
        if self.sync_cam_check.isChecked():
            self.sync_cameras_from(index)

    def shutdown(self) -> None:
        for pane in self._panes:
            pane.close_plotter()
            self._grid.removeWidget(pane)
            pane.deleteLater()
        self._panes.clear()


__all__ = ["MultiViewportGrid"]
