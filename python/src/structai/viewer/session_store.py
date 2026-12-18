"""Persistent viewer session state (.structai-session.json) and Recent Files mixin."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field
from PySide6.QtCore import QSettings
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFileDialog, QMessageBox

from structai.usm import load_usm
from structai.viewer.state import DisplayOptions, ViewerFilter


class ViewerSessionState(BaseModel):
    """Serializable workbench session capturing model, camera, filter, colormap, and layout."""

    version: str = "1.0"
    model_path: str = ""
    vtu_path: str = ""
    vtu_scalar: str = "Mises_MPa"
    options: DisplayOptions = Field(default_factory=DisplayOptions)
    filter: ViewerFilter = Field(default_factory=ViewerFilter)
    camera_position: list[list[float]] | None = None
    parallel_projection: bool = False
    viewport_layout: str = "1x1"
    legend_custom_pos: tuple[int, int] | None = None


class SessionActionsMixin:
    """Save/restore workbench sessions and manage persistent Recent Files."""

    def capture_session_state(self) -> ViewerSessionState:
        """Snapshot the active workbench state (model, options, filter, camera, layout)."""
        cam_list: list[list[float]] | None = None
        parallel = False
        try:
            cam = self.plotter.camera_position
            if cam is not None:
                if hasattr(cam, "position") and hasattr(cam, "focal_point") and hasattr(cam, "viewup"):
                    cam_list = [
                        [float(v) for v in cam.position],
                        [float(v) for v in cam.focal_point],
                        [float(v) for v in cam.viewup],
                    ]
                else:
                    seq = list(cam)
                    if len(seq) == 3:
                        cam_list = [[float(v) for v in vec] for vec in seq]
            vtk_cam = getattr(self.plotter, "camera", None)
            if vtk_cam is not None and hasattr(vtk_cam, "GetParallelProjection"):
                parallel = bool(vtk_cam.GetParallelProjection())
        except Exception:
            pass

        vtu_scalar = "Mises_MPa"
        if hasattr(self, "workbench_panel") and hasattr(self.workbench_panel, "vtu_scalar_combo"):
            vtu_scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")

        layout_kind = (
            self.multi_viewport.layout_kind
            if hasattr(self, "multi_viewport")
            else "1x1"
        )
        legend_pos: tuple[int, int] | None = None
        if self._legend_overlay is not None:
            raw_pos = getattr(self._legend_overlay, "_custom_pos", None)
            if isinstance(raw_pos, tuple) and len(raw_pos) == 2:
                legend_pos = (int(raw_pos[0]), int(raw_pos[1]))

        return ViewerSessionState(
            model_path=str(self._model_path.resolve()) if self._model_path is not None else "",
            vtu_path=str(self._vtu_active_path.resolve()) if self._vtu_active_path is not None else "",
            vtu_scalar=vtu_scalar,
            options=self._options.model_copy(deep=True),
            filter=self._filter.model_copy(deep=True),
            camera_position=cam_list,
            parallel_projection=parallel,
            viewport_layout=layout_kind,
            legend_custom_pos=legend_pos,
        )

    def save_session(self, path: str | Path) -> Path:
        """Persist the active workbench session to a JSON file."""
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        state = self.capture_session_state()
        out.write_text(state.model_dump_json(indent=2), encoding="utf-8")
        self._add_recent_file(out)
        self.log_message(f"Saved workbench session to {out}")
        return out

    def load_session(self, path: str | Path) -> ViewerSessionState:
        """Restore model, options, colormap, filter, layout, and camera from a session JSON."""
        src = Path(path)
        state = ViewerSessionState.model_validate_json(src.read_text(encoding="utf-8"))

        if state.model_path and Path(state.model_path).is_file():
            need_reload = (
                self._model is None
                or self._model_path is None
                or Path(state.model_path).resolve() != self._model_path.resolve()
            )
            if need_reload:
                self.load_model(load_usm(state.model_path), path=state.model_path, reset_filter=False)

        self._options = state.options.model_copy(deep=True)
        self._filter = state.filter.model_copy(deep=True)
        self._apply_bg_theme(self._options.background_color)
        self._sync_controls_from_options()
        self._sync_filter_widgets()
        if hasattr(self, "model_tree_panel") and self._model is not None:
            self.model_tree_panel.sync_from_model(
                self._model,
                set(self._filter.hidden_member_ids),
                set(self._filter.hidden_area_ids),
            )

        if state.vtu_path and Path(state.vtu_path).is_file():
            self.load_vtu_file(state.vtu_path, scalar=state.vtu_scalar)
        elif self._model is not None:
            self.refresh_scene(reset_camera=False)

        if state.viewport_layout in ("1x1", "1x2", "2x2"):
            self.set_viewport_layout(state.viewport_layout)

        if state.camera_position is not None and len(state.camera_position) == 3:
            try:
                if state.parallel_projection:
                    self.plotter.enable_parallel_projection()
                else:
                    self.plotter.disable_parallel_projection()
                self.plotter.camera_position = [tuple(vec) for vec in state.camera_position]
                self._camera_initialized = True
                self.plotter.render()
            except Exception:
                pass

        if self._legend_overlay is not None and state.legend_custom_pos is not None:
            self._legend_overlay._custom_pos = (
                int(state.legend_custom_pos[0]),
                int(state.legend_custom_pos[1]),
            )
            self._legend_overlay.reposition_in_host()

        self._add_recent_file(src)
        self.log_message(f"Restored workbench session from {src.name}")
        return state

    def _on_save_session_dialog(self) -> None:
        default_name = (
            str(self._model_path.with_suffix(".session.json"))
            if self._model_path is not None
            else "workbench.session.json"
        )
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "保存工作台会话 / Save Session",
            default_name,
            "StructAI Session (*.session.json *.json)",
        )
        if path_str:
            try:
                self.save_session(path_str)
            except Exception as exc:
                QMessageBox.critical(self, "保存会话失败", str(exc))

    def _on_load_session_dialog(self) -> None:
        start_dir = str(self._model_path.parent) if self._model_path is not None else ""
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "加载工作台会话 / Load Session",
            start_dir,
            "StructAI Session (*.session.json *.json);;All Files (*)",
        )
        if path_str:
            try:
                self.load_session(path_str)
            except Exception as exc:
                QMessageBox.critical(self, "加载会话失败", str(exc))

    # ------------------------------------------------------------------
    # Persistent Recent Files (QSettings)
    # ------------------------------------------------------------------

    def _recent_files_list(self) -> list[str]:
        settings = QSettings("StructAI", "VTKWorkbench")
        raw = settings.value("recent_files", [])
        if isinstance(raw, str):
            items = [raw] if raw else []
        elif isinstance(raw, (list, tuple)):
            items = [str(x) for x in raw if x]
        else:
            items = []
        return items[:10]

    def _add_recent_file(self, path: str | Path) -> None:
        resolved = str(Path(path).resolve())
        items = [p for p in self._recent_files_list() if p.lower() != resolved.lower()]
        items.insert(0, resolved)
        settings = QSettings("StructAI", "VTKWorkbench")
        settings.setValue("recent_files", items[:10])
        self._rebuild_recent_menu()

    def _clear_recent_files(self) -> None:
        settings = QSettings("StructAI", "VTKWorkbench")
        settings.setValue("recent_files", [])
        self._rebuild_recent_menu()

    def _rebuild_recent_menu(self) -> None:
        if not hasattr(self, "recent_menu"):
            return
        self.recent_menu.clear()
        items = self._recent_files_list()
        if not items:
            empty_act = QAction("(暂无最近工程)", self.recent_menu)
            empty_act.setEnabled(False)
            self.recent_menu.addAction(empty_act)
            return
        for idx, file_path in enumerate(items, start=1):
            p = Path(file_path)
            label = f"{idx}. {p.name}   [{p.parent}]"
            act = QAction(label, self.recent_menu)
            act.setToolTip(file_path)
            act.triggered.connect(lambda _checked=False, fp=file_path: self._open_recent_file(fp))
            self.recent_menu.addAction(act)
        self.recent_menu.addSeparator()
        clear_act = QAction("清空最近记录 / Clear Recent", self.recent_menu)
        clear_act.triggered.connect(self._clear_recent_files)
        self.recent_menu.addAction(clear_act)

    def _open_recent_file(self, file_path: str) -> None:
        p = Path(file_path)
        if not p.is_file():
            self.log_message(f"最近文件不存在: {file_path}")
            items = [x for x in self._recent_files_list() if x.lower() != file_path.lower()]
            QSettings("StructAI", "VTKWorkbench").setValue("recent_files", items)
            self._rebuild_recent_menu()
            return
        try:
            lower_name = p.name.lower()
            if (
                lower_name.endswith(".session.json")
                or p.suffix.lower() in {".usm", ".json", ".ydb"}
            ) and hasattr(self, "_confirm_unsaved_changes"):
                if not self._confirm_unsaved_changes("打开最近工程"):
                    return
            if lower_name.endswith(".session.json"):
                self.load_session(p)
            elif p.suffix.lower() == ".vtu":
                scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
                self.load_vtu_file(p, scalar=scalar)
            elif p.suffix.lower() == ".ydb":
                self.import_yjk_ydb(p)
            else:
                self.load_model(load_usm(p), path=p)
        except Exception as exc:
            QMessageBox.critical(self, "打开失败", str(exc))


__all__ = ["SessionActionsMixin", "ViewerSessionState"]
