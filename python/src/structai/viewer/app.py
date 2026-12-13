"""PySide6 desktop 3D engineering viewer for StructAI USM models."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QDragEnterEvent, QDropEvent, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStatusBar,
    QWidget,
)

from structai.usm import UsmModel, load_usm
from structai.viewer.animation_actions import AnimationActionsMixin
from structai.viewer.control_sync import (
    ControlSyncMixin,
    _call_with_supported_kwargs,
    _import_optional,
    _safe_available_cases,
    _safe_resolve_default_case,
    _safe_story_elevations,
)
from structai.viewer.edit_actions import EditActionsMixin
from structai.viewer.editor import ModelEditSession
from structai.viewer.export_actions import ExportActionsMixin
from structai.viewer.ipc_actions import IpcActionsMixin
from structai.viewer.layout_manager import LayoutActionsMixin, WorkspacePreset
from structai.viewer.menus_docks import MenusDocksMixin
from structai.viewer.session_store import SessionActionsMixin
from structai.viewer.solve_actions import SolveActionsMixin
from structai.viewer.state import (
    GOVERNING_CASE_KEY,
    CameraPreset,
    ColorBy,
    DisplayOptions,
    ForceComponent,
    PickEvent,
    SceneBuildResult,
    ViewerFilter,
    ViewerMode,
    VisualStyle,
    compute_model_bounds,
    extract_grid_axes,
    extract_story_elevations,
    is_light_background,
    resolve_background_color,
)
from structai.viewer.style_actions import StyleActionsMixin
from structai.viewer.tasks import TaskController
from structai.viewer.themes import (
    _DARK_ENGINEERING_QSS,
)
from structai.viewer.viewport_interaction import ViewportInteractionMixin
from structai.viewer.vtu_clip_actions import VtuClipActionsMixin

LARGE_MODEL_MEMBER_THRESHOLD = 2000


class StructAIViewerWindow(
    SessionActionsMixin,
    ViewportInteractionMixin,
    MenusDocksMixin,
    ControlSyncMixin,
    StyleActionsMixin,
    LayoutActionsMixin,
    SolveActionsMixin,
    EditActionsMixin,
    ExportActionsMixin,
    AnimationActionsMixin,
    VtuClipActionsMixin,
    IpcActionsMixin,
    QMainWindow,
):
    """Interactive PySide6 + VTK/PyVista 3D structural viewer window."""

    def __init__(
        self,
        model: UsmModel | None = None,
        model_path: str | Path | None = None,
        *,
        initial_options: DisplayOptions | None = None,
        initial_filter: ViewerFilter | None = None,
        enable_ipc: bool = False,
        headless_test: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._headless = headless_test or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        self._model: UsmModel | None = None
        self._model_path: Path | None = Path(model_path) if model_path is not None else None
        self._options = (
            initial_options.model_copy(deep=True) if initial_options is not None else DisplayOptions()
        )
        self._filter = initial_filter.model_copy(deep=True) if initial_filter is not None else ViewerFilter()
        self._scene: SceneBuildResult | None = None
        self._last_pick: PickEvent | None = None
        self._story_elevations: list[tuple[str, float]] = []
        self._story_list_mode: str = "story"
        self._updating_controls = False
        self._press_pos: tuple[int, int] | None = None
        self._box_start_qt: tuple[float, float] | None = None
        self._box_dragging: bool = False
        self._right_rotating: bool = False
        self._right_press_pos: Any = None
        self._right_moved: bool = False
        self._box_overlay: QFrame | None = None
        self._ipc_bridge: Any | None = None
        self._ipc_timer: QTimer | None = None
        self.edit_session: ModelEditSession | None = None
        self._selected_object: tuple[str, str] | None = None
        self._selected_objects: list[tuple[str, str]] = []
        self._vtu_active_path: Path | None = None
        self._vtu_last_range: tuple[float, float] | None = None
        self._legend_overlay: Any | None = None
        self._modal_overlay: Any | None = None
        self._vtu_legend_spec: Any | None = None
        from structai.viewer.vtu_viewcut import VtuSessionController

        self._vtu_ctrl = VtuSessionController()
        self._orient_widget: Any | None = None
        self._cached_build_scene: Any | None = None
        self._cached_populate_plotter: Any | None = None
        self._camera_initialized: bool = False
        self._interactive_lod_active: bool = False
        self._lod_hidden_label_actors: list[Any] = []
        self._lod_restore_timer: QTimer | None = None
        self._anim_frame: int = 0
        self._anim_frames: int = 24
        self._anim_playing: bool = False
        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self._last_code_report: Any | None = None
        self._last_handoff_path: Path | None = None
        self._last_abaqus_result: Any | None = None
        self._copilot_host: Any | None = None
        self._copilot_controller: Any | None = None
        self._active_workers: list[Any] = []  # legacy alias for tests / plugins
        self._tasks = TaskController(self)

        self.camera_actions: dict[CameraPreset, QAction] = {}
        self.toggle_actions: dict[str, QAction] = {}
        self.workspace_actions: dict[WorkspacePreset, QAction] = {}
        self._active_workspace = WorkspacePreset.ANALYSIS
        self.role_checks: dict[str, QCheckBox] = {}
        self.summary_labels: dict[str, QLabel] = {}
        self.pick_labels: dict[str, QLabel] = {}

        self.setWindowTitle("StructAI 3D Workbench")
        self.setAcceptDrops(True)
        app_icon = _load_app_icon()
        if app_icon is not None:
            self.setWindowIcon(app_icon)
            qapp = QApplication.instance()
            if qapp is not None:
                qapp.setWindowIcon(app_icon)
        self.setStyleSheet(_DARK_ENGINEERING_QSS)

        self._build_menus_and_toolbar()
        self._build_central_area()
        self._build_filter_dock()
        self._build_inspector_dock()
        self._build_log_dock()
        self._wire_workbench_signals()
        if not headless_test:
            self._install_interactive_lod()
        self._init_copilot()
        if hasattr(self, "workbench_panel"):
            bg_hex = resolve_background_color(self._options.background_color)
            self.workbench_panel.apply_theme(is_light_background(bg_hex))
        self.setStatusBar(QStatusBar(self))
        self._disable_wheel_on_inputs()
        if not self.restore_layout_state():
            self._fit_window_to_screen()
        self._tasks.busyChanged.connect(self._on_task_busy_changed)
        self._tasks.taskFailed.connect(lambda label, err: self.log_message(f"{label} failed: {err}"))
        self._tasks.taskCancelled.connect(lambda label: self.log_message(f"{label} cancelled"))
        self._tasks.taskRejected.connect(
            lambda label: self.log_message(f"{label} 未启动：已有后台任务在运行")
        )
        self._install_task_actions()
        self._sync_controls_from_options()
        self._sync_filter_widgets()
        self._sync_workspace_controls()
        self._update_context_strip_visibility()

        if model is not None:
            self.load_model(model, path=model_path, reset_filter=False)
        elif model_path is not None and Path(model_path).exists():
            self.load_model(load_usm(model_path), path=model_path, reset_filter=False)
        else:
            self._update_summary_card(None)
            if hasattr(self, "_sync_project_dir_display"):
                self._sync_project_dir_display()

        if enable_ipc:
            self._init_ipc()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def log_message(self, message: str) -> None:
        """Append a status message to the bottom console drawer and status bar."""
        if hasattr(self, "bottom_drawer"):
            self.bottom_drawer.append_log(message)
        elif hasattr(self, "log_view"):
            self.log_view.appendPlainText(message)
        self.statusBar().showMessage(message)

    # ------------------------------------------------------------------
    # Public Programmatic API
    # ------------------------------------------------------------------

    def load_model(
        self,
        model: UsmModel,
        path: str | Path | None = None,
        *,
        reset_filter: bool = True,
        reset_edit_session: bool = True,
    ) -> SceneBuildResult | None:
        """Load a ``UsmModel`` into the viewer, sync UI controls, and rebuild scene."""
        self._model = model
        if self._lod_restore_timer is not None and self._lod_restore_timer.isActive():
            self._lod_restore_timer.stop()
        self._interactive_lod_active = False
        self._lod_hidden_label_actors = []
        self._leave_vtu_view_for_global_scene()
        self.stop_animation(refresh=False)
        if path is not None:
            self._model_path = Path(path)
            self._add_recent_file(self._model_path)
        if reset_edit_session or self.edit_session is None:
            self.edit_session = ModelEditSession(model)
            self.edit_session.mark_saved()
        if reset_filter:
            self._filter = ViewerFilter()
            self._selected_object = None
            self._selected_objects = []

        self._story_elevations = _safe_story_elevations(model)
        cases = _safe_available_cases(model)
        if not self._options.case_name or (cases and self._options.case_name not in cases):
            self._options.case_name = _safe_resolve_default_case(model, self._options.case_name)

        auto_wireframe = (
            len(model.members) >= LARGE_MODEL_MEMBER_THRESHOLD
            and bool(getattr(self._options, "show_extruded_sections", True))
        )
        if auto_wireframe:
            self._options.show_extruded_sections = False
            self._options.visual_style = VisualStyle.WIREFRAME
            if hasattr(self, "extruded_action"):
                self.extruded_action.blockSignals(True)
                self.extruded_action.setChecked(False)
                self.extruded_action.blockSignals(False)

        self._populate_model_controls(cases)
        self._sync_filter_widgets()
        self._sync_controls_from_options()
        self.workbench_panel.sync_from_model(model)
        if hasattr(self, "model_tree_panel"):
            self.model_tree_panel.sync_from_model(
                model,
                set(self._filter.hidden_member_ids),
                set(self._filter.hidden_area_ids),
            )
        if hasattr(self, "plan_elev_panel"):
            self.plan_elev_panel.sync_from_model(model)
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.populate(model, self._options.case_name)
        if hasattr(self, "layout2d_panel"):
            if reset_edit_session and path is not None:
                self.layout2d_panel.load_custom_grids_for_usm(self._model_path)
            self.layout2d_panel.sync_from_model(model, self.edit_session, fit_view=True)
        if hasattr(self, "multi_viewport") and self.multi_viewport.layout_kind != "1x1":
            self.multi_viewport.set_layout_kind(
                self.multi_viewport.layout_kind, model, self._options, self._filter
            )
        self.handle_pick_event(PickEvent())
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_global_tab()
        if hasattr(self, "pipeline_panel"):
            self.pipeline_panel.sync_from_model(model, vtu_name="", slice_label="", code_summary="")

        self._update_window_title()
        self._update_anim_bar_state()
        if hasattr(self, "_sync_project_dir_display"):
            self._sync_project_dir_display()
        self.log_message(
            f"Loaded USM model '{model.meta.project}' "
            f"({len(model.nodes)} nodes, {len(model.members)} members)."
        )
        if auto_wireframe:
            self.log_message(
                f"大模型（{len(model.members)} 根杆件）已自动启用线框优先模式以保障交互流畅度，"
                "可在 HUD「视觉样式」或「显示 ▾」随时切回实体渲染。"
            )
        self._orient_widget = None
        self._camera_initialized = False
        return self.refresh_scene(reset_camera=True)

    def new_model(self, project_name: str = "Untitled_Model") -> SceneBuildResult | None:
        """Create and load a clean blank USM structural model."""
        from structai.viewer.layout2d.panel import make_blank_usm_model

        blank = make_blank_usm_model(project_name)
        self._model_path = None
        result = self.load_model(blank, path=None, reset_filter=True, reset_edit_session=True)
        if hasattr(self, "layout2d_panel"):
            self.layout2d_panel.load_custom_grids_for_usm(None)
        self._update_window_title()
        self.log_message(f"已新建空白结构模型 '{project_name}'。")
        return result

    def _on_new_model_action(self) -> None:
        if not self._headless and self.edit_session is not None and self.edit_session.is_dirty:
            answer = QMessageBox.question(
                self,
                "未保存的模型修改",
                "当前模型有尚未保存的修改，是否放弃并新建空白模型？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        was_2d = hasattr(self, "doc_tabs") and self.doc_tabs.current_index() == 3
        self.new_model()
        if was_2d and hasattr(self, "doc_tabs"):
            self.doc_tabs.set_current_index(3)

    def _update_window_title(self) -> None:
        if self._model is None:
            self.setWindowTitle("StructAI 3D Workbench")
            return
        project = self._model.meta.project or (self._model_path.name if self._model_path else "USM")
        dirty_mark = " *" if (self.edit_session is not None and self.edit_session.is_dirty) else ""
        self.setWindowTitle(f"StructAI 3D Workbench - {project}{dirty_mark}")

    def _try_autoload_sibling_results(self) -> bool:
        """Auto-load a sibling ``*_results.usm`` or ``*_results.json`` when results are absent."""
        if self._model is None or self._model.results is not None or self._model_path is None:
            return False
        src = Path(self._model_path)
        if not src.parent.is_dir():
            return False
        candidates: list[Path] = [
            src.with_name(f"{src.stem}_results{src.suffix}"),
            src.with_name(f"{src.stem}_results.usm"),
            src.with_name(f"{src.stem}_results.json"),
        ]
        for pattern in (f"{src.stem}*results*.usm", f"{src.stem}*results*.json"):
            for extra in sorted(src.parent.glob(pattern)):
                if extra not in candidates:
                    candidates.append(extra)
        if not any(c.is_file() for c in candidates):
            for pattern in ("*_results.usm", "*_results.json"):
                for extra in sorted(src.parent.glob(pattern)):
                    if extra not in candidates:
                        candidates.append(extra)
        for cand in candidates:
            if cand.is_file() and cand.resolve() != src.resolve():
                try:
                    loaded = load_usm(cand)
                    if loaded.results is not None:
                        cam_pos = getattr(self.plotter, "camera_position", None)
                        self.load_model(loaded, path=cand, reset_filter=False)
                        if cam_pos is not None:
                            try:
                                self.plotter.camera_position = cam_pos
                            except Exception:
                                pass
                        self.log_message(f"已自动切换到同目录结果文件: {cand.name}")
                        return True
                except Exception:
                    continue
        return False

    def _leave_vtu_view_for_global_scene(self) -> None:
        """Clear active VTU submodel overlay state and reset the dedicated VTU canvas."""
        if (
            self._vtu_active_path is None
            and self._vtu_last_range is None
            and self._vtu_legend_spec is None
            and self._vtu_ctrl.active_path is None
            and self._vtu_ctrl.raw_mesh is None
        ):
            return
        self._vtu_ctrl.clear()
        self._vtu_active_path = None
        self._vtu_last_range = None
        self._vtu_legend_spec = None
        vtu_plotter = getattr(self, "vtu_plotter", None)
        if vtu_plotter is not None:
            try:
                vtu_plotter.clear()
            except Exception:
                pass
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.set_vtu_loaded(None)
        if hasattr(self, "pipeline_panel"):
            self.pipeline_panel.set_vtu_status("")
        if hasattr(self, "_update_vtu_legend_overlay"):
            self._update_vtu_legend_overlay()
        if hasattr(self, "workbench_panel"):
            self.workbench_panel.exit_vtu_btn.setEnabled(False)
            self.workbench_panel.vtu_export_cuts_btn.setEnabled(False)

    def _ensure_global_tab_for_global_action(self) -> None:
        doc_tabs = getattr(self, "doc_tabs", None)
        if doc_tabs is None:
            self._leave_vtu_view_for_global_scene()
            return
        if not doc_tabs.is_split_active():
            if doc_tabs.current_index() == 1:
                self._leave_vtu_view_for_global_scene()
            doc_tabs.show_global_tab()

    def set_mode(self, mode: ViewerMode | str) -> SceneBuildResult | None:
        """Switch the active viewer display mode and refresh the scene."""
        self.stop_animation(refresh=False)
        self._ensure_global_tab_for_global_action()
        target_mode = ViewerMode(mode)
        if target_mode != ViewerMode.MODEL:
            self._try_autoload_sibling_results()
        if (
            target_mode == ViewerMode.UTILIZATION
            and self._model is not None
            and self._model.results is not None
        ):
            self._options.case_name = GOVERNING_CASE_KEY
        elif (
            target_mode != ViewerMode.UTILIZATION
            and self._options.case_name == GOVERNING_CASE_KEY
            and self._model is not None
        ):
            self._options.case_name = _safe_resolve_default_case(self._model, "")
        self._options.mode = target_mode
        self._sync_controls_from_options()
        self._update_anim_bar_state()
        if hasattr(self, "results_table_panel") and self._model is not None:
            self.results_table_panel.populate(self._model, self._options.case_name)
        return self.refresh_scene()

    def set_case(self, case_name: str) -> SceneBuildResult | None:
        """Switch the active result/load case and refresh the scene."""
        self._ensure_global_tab_for_global_action()
        self._options.case_name = case_name
        self._sync_controls_from_options()
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.populate(self._model, case_name)
        return self.refresh_scene()

    def set_color_by(self, color_by: ColorBy | str) -> SceneBuildResult | None:
        """Switch attribute coloring scheme (role/section/material/story/dc_band)."""
        self._ensure_global_tab_for_global_action()
        resolved = ColorBy(color_by)
        if resolved == ColorBy.DC_BAND:
            self._try_autoload_sibling_results()
            if self._model is not None and self._model.results is not None:
                self._options.case_name = GOVERNING_CASE_KEY
        elif (
            self._options.mode != ViewerMode.UTILIZATION
            and self._options.case_name == GOVERNING_CASE_KEY
            and self._model is not None
        ):
            self._options.case_name = _safe_resolve_default_case(self._model, "")
        self._options.color_by = resolved
        if self._options.mode != ViewerMode.MODEL:
            self.stop_animation(refresh=False)
            self._options.mode = ViewerMode.MODEL
        self._sync_controls_from_options()
        self._update_anim_bar_state()
        return self.refresh_scene()

    def set_force_component(self, comp: ForceComponent | str) -> SceneBuildResult | None:
        """Switch the active internal force component and refresh the scene."""
        self._ensure_global_tab_for_global_action()
        self._options.force_component = ForceComponent(comp)
        self._sync_controls_from_options()
        return self.refresh_scene()

    def set_single_line_contours(self, enabled: bool) -> SceneBuildResult | None:
        """Toggle single-line contour rendering for post-processing modes."""
        self._options.single_line_contours = bool(enabled)
        self._sync_controls_from_options()
        return self.refresh_scene()

    def set_visual_style(self, style: VisualStyle | str) -> SceneBuildResult | None:
        """Switch the architectural visual style (wireframe / hidden_line / shaded / realistic)."""
        self._ensure_global_tab_for_global_action()
        resolved = VisualStyle(style)
        self._options.visual_style = resolved
        if resolved == VisualStyle.WIREFRAME:
            self._options.show_extruded_sections = False
        else:
            self._options.show_extruded_sections = True
        if self._options.mode != ViewerMode.MODEL:
            self.stop_animation(refresh=False)
            self._options.mode = ViewerMode.MODEL
        self._sync_controls_from_options()
        self._update_anim_bar_state()
        return self.refresh_scene(reset_camera=False)

    def _install_interactive_lod(self) -> None:
        """Pause SSAO and dense 3D text labels during interactive camera orbiting."""
        self._lod_restore_timer = QTimer(self)
        self._lod_restore_timer.setSingleShot(True)
        self._lod_restore_timer.setInterval(150)
        self._lod_restore_timer.timeout.connect(self._on_interactive_lod_end)
        iren = getattr(getattr(self, "plotter", None), "iren", None)
        if iren is not None and hasattr(iren, "add_observer"):
            iren.add_observer("StartInteractionEvent", self._on_interactive_lod_start)
            iren.add_observer("EndInteractionEvent", self._schedule_interactive_lod_end)

    def _on_interactive_lod_start(self, *_args: Any) -> None:
        if self._lod_restore_timer is not None and self._lod_restore_timer.isActive():
            self._lod_restore_timer.stop()
        if self._interactive_lod_active:
            return
        self._interactive_lod_active = True
        try:
            if hasattr(self.plotter, "disable_ssao"):
                self.plotter.disable_ssao()
            if self._model is not None and len(self._model.members) >= 1000:
                actors = getattr(getattr(self.plotter, "renderer", None), "actors", None) or {}
                self._lod_hidden_label_actors = []
                for name in ("value_labels-labels", "load_labels", "load_labels-labels"):
                    act = actors.get(name)
                    if act is not None and hasattr(act, "SetVisibility"):
                        if not hasattr(act, "GetVisibility") or act.GetVisibility():
                            act.SetVisibility(False)
                            self._lod_hidden_label_actors.append(act)
        except Exception:
            pass

    def _schedule_interactive_lod_end(self, *_args: Any) -> None:
        if self._lod_restore_timer is not None:
            self._lod_restore_timer.start()

    def _on_interactive_lod_end(self) -> None:
        if not self._interactive_lod_active:
            return
        self._interactive_lod_active = False
        try:
            for act in self._lod_hidden_label_actors:
                if hasattr(act, "SetVisibility"):
                    act.SetVisibility(True)
            self._lod_hidden_label_actors.clear()
            raw_style = getattr(self._options, "visual_style", VisualStyle.SHADED)
            try:
                style = raw_style if isinstance(raw_style, VisualStyle) else VisualStyle(raw_style)
            except ValueError:
                style = VisualStyle.SHADED
            want_ssao = (
                self._options.mode == ViewerMode.MODEL
                and style in (VisualStyle.HIDDEN_LINE, VisualStyle.REALISTIC)
                and bool(getattr(self._options, "enable_ssao", True))
            )
            if want_ssao:
                stats = getattr(self._scene, "stats", None) if self._scene is not None else None
                span_m = float((stats or {}).get("span_m", 20.0) or 20.0)
                render_mod = _import_optional("structai.viewer.render")
                if render_mod is not None and hasattr(render_mod, "_apply_ssao"):
                    render_mod._apply_ssao(self.plotter, enable=True, span_m=span_m)
                elif hasattr(self.plotter, "enable_ssao"):
                    radius = max(0.35, min(2.5, span_m * 0.018))
                    bias = max(0.01, min(0.08, radius * 0.04))
                    self.plotter.enable_ssao(radius=radius, bias=bias)
            if hasattr(self.plotter, "render"):
                self.plotter.render()
        except Exception:
            pass

    def _apply_plotter_background(self, color: str) -> None:
        bg_hex = resolve_background_color(color)
        render_mod = _import_optional("structai.viewer.render")
        if render_mod is not None and hasattr(render_mod, "apply_viewport_background"):
            render_mod.apply_viewport_background(
                self.plotter,
                bg_hex,
                gradient=bool(getattr(self._options, "gradient_background", True)),
            )
            return
        self.plotter.set_background(bg_hex)

    def _apply_render_quality(self) -> None:
        if self._headless:
            return
        if getattr(self._options, "anti_aliasing", True):
            try:
                self.plotter.enable_anti_aliasing("ssaa")
            except Exception:
                try:
                    self.plotter.enable_anti_aliasing("fxaa")
                except Exception:
                    pass
        if getattr(self._options, "show_orientation_widget", True) and self._orient_widget is None:
            try:
                self._orient_widget = self.plotter.add_camera_orientation_widget()
                rep = self._orient_widget.GetRepresentation()
                if rep is not None and hasattr(rep, "AnchorToUpperLeft"):
                    rep.AnchorToUpperLeft()
            except Exception:
                try:
                    self.plotter.add_axes()
                except Exception:
                    pass

    def _apply_bg_theme(self, color: str) -> None:
        super()._apply_bg_theme(color)
        if hasattr(self, "workbench_panel"):
            bg_hex = resolve_background_color(color)
            self.workbench_panel.apply_theme(is_light_background(bg_hex))

    def set_background_color(self, color: str) -> None:
        """Switch viewport background color and adapt UI/VTK contrast theme without switching tabs."""
        bg_hex = resolve_background_color(color)
        self._options.background_color = bg_hex
        self._apply_bg_theme(bg_hex)
        if hasattr(self, "layout2d_panel"):
            from structai.viewer.state import is_light_background

            self.layout2d_panel.canvas.set_theme_dark(not is_light_background(bg_hex))
        self._sync_bg_controls()
        try:
            self._apply_plotter_background(bg_hex)
        except Exception:
            pass
        if self._model is not None:
            self.refresh_scene(reset_camera=False)
        vtu_path = getattr(self, "_vtu_active_path", None)
        if vtu_path is not None and Path(vtu_path).is_file():
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            try:
                if hasattr(self, "_apply_vtu_plotter_background"):
                    self._apply_vtu_plotter_background(bg_hex)
                self.load_vtu_file(vtu_path, scalar=scalar, reset_camera=False, switch_tab=False)
            except Exception:
                pass

    def set_camera(self, preset: CameraPreset | str) -> None:
        """Apply a standard engineering camera preset to the active plotter."""
        cam = CameraPreset(preset)
        self._options.camera_preset = cam
        render_mod = _import_optional("structai.viewer.render")
        if render_mod is not None and hasattr(render_mod, "apply_camera_preset"):
            bounds = compute_model_bounds(self._model) if self._model is not None else None
            _call_with_supported_kwargs(
                render_mod.apply_camera_preset,
                self.plotter,
                cam,
                bounds=bounds,
            )
            return

        if cam == CameraPreset.TOP:
            self.plotter.view_xy()
        elif cam == CameraPreset.FRONT:
            self.plotter.view_xz()
        elif cam == CameraPreset.RIGHT:
            self.plotter.view_yz()
        else:
            self.plotter.view_isometric()

    def set_filter(self, flt: ViewerFilter) -> SceneBuildResult | None:
        """Apply a new ``ViewerFilter``, sync dock widgets, and rebuild the scene."""
        self._filter = flt.model_copy(deep=True)
        self._sync_filter_widgets()
        return self.refresh_scene()

    def refresh_scene(self, *, reset_camera: bool | None = None) -> SceneBuildResult | None:
        """Rebuild the global 3D scene from current model, options, and filter."""
        if self._model is None:
            self._scene = None
            self.plotter.clear()
            self._orient_widget = None
            self._update_summary_card(None)
            self._update_legend_overlay()
            return None

        self._interactive_lod_active = False
        self._lod_hidden_label_actors.clear()
        should_reset = (not self._camera_initialized) if reset_camera is None else bool(reset_camera)
        if self._cached_build_scene is None:
            scene_mod = _import_optional("structai.viewer.scene")
            if scene_mod is not None and hasattr(scene_mod, "build_scene"):
                self._cached_build_scene = scene_mod.build_scene
        if self._cached_populate_plotter is None:
            render_mod = _import_optional("structai.viewer.render")
            if render_mod is not None and hasattr(render_mod, "populate_plotter"):
                self._cached_populate_plotter = render_mod.populate_plotter

        scene: SceneBuildResult | None = None
        if self._cached_build_scene is not None:
            scene = _call_with_supported_kwargs(
                self._cached_build_scene,
                self._model,
                options=self._options,
                flt=self._filter,
            )

        self._scene = scene
        if scene is not None and self._cached_populate_plotter is not None:
            _call_with_supported_kwargs(
                self._cached_populate_plotter,
                self.plotter,
                self._model,
                scene,
                options=self._options,
                reset_camera=should_reset,
            )
            if should_reset:
                self._camera_initialized = True
            if self._selected_objects:
                self._render_selection_highlights()
            elif self._selected_object is not None:
                self._render_focus_highlight(*self._selected_object, move_camera=False)
            if (
                not self._headless
                and getattr(self._options, "show_orientation_widget", True)
                and self._orient_widget is None
            ):
                try:
                    self._orient_widget = self.plotter.add_camera_orientation_widget()
                    rep = self._orient_widget.GetRepresentation()
                    if rep is not None and hasattr(rep, "AnchorToUpperLeft"):
                        rep.AnchorToUpperLeft()
                except Exception:
                    pass
            if not should_reset:
                try:
                    self.plotter.render()
                except Exception:
                    pass

        self._update_summary_card(scene)
        self._update_status_bar(scene)
        self._update_legend_overlay()
        self._update_anim_bar_state()
        if hasattr(self, "_reposition_overlays"):
            self._reposition_overlays()
        if hasattr(self, "multi_viewport") and self.multi_viewport.layout_kind != "1x1":
            self.multi_viewport.refresh_all(
                self._model, self._options, self._filter, reset_camera=should_reset
            )
        self._emit_ipc_state()
        if getattr(self, "_copilot_controller", None) is not None:
            self._copilot_controller.get_context_snapshot()
        return scene

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
        if event.key() == Qt.Key.Key_Escape:
            self.clear_selection()
            return
        super().keyPressEvent(event)

    def handle_pick_event(self, event: PickEvent, *, multi: bool = False) -> None:
        """Update the Inspector dock, selection set, and status bar from a ``PickEvent``."""
        self._last_pick = event
        if event.object_type == "none":
            if not multi:
                self._selected_object = None
                self._selected_objects = []
                self._update_selection_badge()
                for lbl in self.pick_labels.values():
                    lbl.setText("-")
                if hasattr(self, "floating_inspector"):
                    self.floating_inspector.set_context_kind("none")
                    self.floating_inspector.hide_card()
                if getattr(self, "_copilot_controller", None) is not None:
                    self._copilot_controller.get_context_snapshot()
            return
        key = (event.object_type, event.object_id)
        if multi:
            if key in self._selected_objects:
                self._selected_objects.remove(key)
            else:
                self._selected_objects.append(key)
        else:
            self._selected_objects = [key]
        self._selected_object = self._selected_objects[-1] if self._selected_objects else None
        self._update_selection_badge()

        if hasattr(self, "results_table_panel"):
            mids = [oid for otype, oid in self._selected_objects if otype == "member"]
            self.results_table_panel.select_members(mids)
        if hasattr(self, "layout2d_panel"):
            self.layout2d_panel.set_selected_items(self._selected_objects)
        if event.object_type == "node" and event.object_id and hasattr(self, "workbench_panel"):
            wp = self.workbench_panel
            node = (
                next((n for n in self._model.nodes if n.id == event.object_id), None)
                if self._model is not None
                else None
            )
            if node is not None:
                wp.node_x_spin.setValue(float(node.xyz[0]))
                wp.node_y_spin.setValue(float(node.xyz[1]))
                wp.node_z_spin.setValue(float(node.xyz[2]))
            if wp.pick_connect_btn.isChecked():
                first = wp.member_i_edit.text().strip()
                if not first:
                    wp.member_i_edit.setText(event.object_id)
                    self.log_message(f"连杆起点已选: {event.object_id}，请点击终点节点。")
                elif first != event.object_id:
                    wp.member_j_edit.setText(event.object_id)
                    sec = wp.edit_section_combo.currentText().strip()
                    role = str(wp.edit_role_combo.currentData() or "") or "beam"
                    try:
                        self.add_member_between(first, event.object_id, section_spec=sec, role=role)
                    except Exception as exc:
                        self.log_message(f"点选连杆失败: {exc}")
                    wp.member_i_edit.clear()
                    wp.member_j_edit.clear()

        id_text = event.object_id or "-"
        if event.label and event.label != event.object_id:
            id_text = f"{id_text} ({event.label})"
        self.pick_labels["id"].setText(id_text)
        self.pick_labels["role"].setText(event.role or event.object_type)
        self.pick_labels["story"].setText(event.story or event.group or "-")
        self.pick_labels["section"].setText(event.section_id or "-")
        self.pick_labels["material"].setText(event.material_id or "-")
        if event.world_point is not None:
            x, y, z = event.world_point
            self.pick_labels["coords"].setText(f"({x:.3f}, {y:.3f}, {z:.3f}) m")
        else:
            self.pick_labels["coords"].setText("-")

        if event.metrics:
            lines = []
            for k, v in event.metrics.items():
                lines.append(f"{k}: {v:.4g}" if isinstance(v, float) else f"{k}: {v}")
            self.pick_labels["metrics"].setText("\n".join(lines))
        else:
            self.pick_labels["metrics"].setText("-")

        if hasattr(self, "floating_inspector"):
            self.floating_inspector.set_context_kind(event.object_type)
            self.floating_inspector.show_card()
            if hasattr(self, "_reposition_overlays"):
                self._reposition_overlays()

        picking_mod = _import_optional("structai.viewer.picking")
        if picking_mod is not None and hasattr(picking_mod, "format_pick_summary"):
            summary = picking_mod.format_pick_summary(event)
        else:
            summary = f"{event.object_type}:{event.object_id} ({event.role})"
        self.statusBar().showMessage(summary)

        if self._ipc_bridge is not None:
            ipc_mod = _import_optional("structai.viewer.ipc")
            if ipc_mod is not None and hasattr(ipc_mod, "ViewerEvent"):
                self._publish_ipc_event(ipc_mod.ViewerEvent(event_type="pick", payload=event.model_dump()))
        if getattr(self, "_copilot_controller", None) is not None:
            self._copilot_controller.get_context_snapshot()

    def _extract_drop_paths(self, event: Any) -> list[Path]:
        mime = event.mimeData() if hasattr(event, "mimeData") else None
        if mime is None or not mime.hasUrls():
            return []
        paths: list[Path] = []
        for url in mime.urls():
            local = url.toLocalFile() if hasattr(url, "toLocalFile") else ""
            if local:
                p = Path(local)
                if p.suffix.lower() in {".usm", ".json", ".dxf", ".pdf", ".vtu", ".ydb"}:
                    paths.append(p)
        return paths

    def _load_dropped_underlay(self, path: Path) -> None:
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.set_current_index(3)
        widget = getattr(getattr(self, "doc_tabs", None), "layout2d_widget", None)
        if widget is None:
            widget = getattr(self, "layout2d_panel", None)
        if widget is None:
            return
        from structai.viewer.layout2d import load_underlay

        doc = load_underlay(path)
        if hasattr(widget, "set_underlay"):
            widget.set_underlay(doc, fit_view=True)
        if hasattr(widget, "underlay_drawer_btn"):
            widget.underlay_drawer_btn.setChecked(True)
        if hasattr(widget, "prompt_label"):
            widget.prompt_label.setText(
                f"已加载底图 {path.name}：{doc.segment_count} 条线段, {len(doc.layers)} 个图层"
            )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt naming
        if self._extract_drop_paths(event):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt naming
        paths = self._extract_drop_paths(event)
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        for path in paths:
            ext = path.suffix.lower()
            try:
                if ext in {".usm", ".json"}:
                    self.load_model(load_usm(path), path=path, reset_filter=True)
                elif ext in {".dxf", ".pdf"}:
                    self._load_dropped_underlay(path)
                elif ext == ".vtu":
                    scalar = (
                        str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
                        if hasattr(self, "workbench_panel")
                        else "Mises_MPa"
                    )
                    self.load_vtu_file(path, scalar=scalar, reset_camera=True, switch_tab=True)
                elif ext == ".ydb":
                    if getattr(self, "_headless", False) or not hasattr(
                        self, "_start_import_yjk_ydb"
                    ):
                        self.import_yjk_ydb(path)
                    else:
                        self._start_import_yjk_ydb(path)
                    self._add_recent_file(path)
            except Exception as exc:
                self.log_message(f"拖放加载失败 ({path.name}): {exc}")

    def closeEvent(self, event: QCloseEvent) -> None:
        """Cancel background tasks, shut down timers/IPC/VTK, and never kill a live solver silently."""
        if (
            not self._headless
            and self.edit_session is not None
            and self.edit_session.is_dirty
        ):
            answer = QMessageBox.question(
                self,
                "未保存的模型修改",
                "当前模型有尚未保存的修改，是否放弃修改并关闭？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        if getattr(self, "_copilot_controller", None) is not None:
            try:
                self._copilot_controller.cancel()
            except Exception:
                pass
        stopped = self._tasks.shutdown(2000)
        if not stopped:
            label = self._tasks.current_label or "后台任务"
            self.log_message(f"{label} 仍在运行，求解子进程无法安全中断")
            if self._headless:
                event.ignore()
                return
            answer = QMessageBox.question(
                self,
                "后台任务仍在运行",
                f"{label} 尚未结束（商业软件求解进程无法安全中断）。\n"
                "是否放弃等待并关闭窗口？关闭后可在日志目录继续查看该次运行。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.save_layout_state()
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        if self._lod_restore_timer is not None and self._lod_restore_timer.isActive():
            self._lod_restore_timer.stop()
        if self._ipc_timer is not None:
            self._ipc_timer.stop()
        if self._ipc_bridge is not None:
            for method_name in ("close", "stop"):
                fn = getattr(self._ipc_bridge, method_name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
        if hasattr(self, "multi_viewport"):
            self.multi_viewport.shutdown()
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.shutdown()
        try:
            from structai.viewer.copilot.rhino_bridge import close_rhino_bridge

            close_rhino_bridge()
        except Exception:
            pass
        try:
            self.plotter.close()
        except Exception:
            pass
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # Interactive Workflows (Code Check & Launch)
    # ------------------------------------------------------------------

    def run_code_check_interactive(self) -> Any:
        """Run GB 50017 / GB 50011 / GB 50010 code checks and populate the workbench table."""
        if self._model is None:
            return None
        from structai.codes import run_code_checks

        report = run_code_checks(self._model)
        self._last_code_report = report
        self.workbench_panel.populate_code_table(report)
        if hasattr(self, "_open_rail_page"):
            self._open_rail_page("solve", drawer_open=True)
        self.workbench_panel.tabs.setCurrentIndex(2)
        if hasattr(self, "pipeline_panel"):
            self.pipeline_panel.set_code_status(
                f"{report.overall_status.value} (超限 {len(report.exceedances)})"
            )
        self.log_message(
            f"Code check complete: {report.overall_status.value} "
            f"(exceedances={len(report.exceedances)}, counts={report.counts})."
        )
        return report

    def _init_copilot(self) -> None:
        """Bind the AI Copilot host adapter and controller to the right-hand drawer panel."""
        if not hasattr(self, "copilot_panel"):
            return
        from structai.viewer.copilot.controller import CopilotController
        from structai.viewer.copilot.providers import CopilotConfig

        self._copilot_host = _ViewerCopilotHost(self)
        self._copilot_controller = CopilotController(
            self._copilot_host,
            config=CopilotConfig() if self._headless else None,
            persist_config=not self._headless,
            parent=self,
        )
        self.copilot_panel.bind_controller(self._copilot_controller)
        self.copilot_panel.actionTriggered.connect(self._on_copilot_action_triggered)
        bg_hex = resolve_background_color(self._options.background_color)
        self.copilot_panel.apply_theme(is_light_background(bg_hex))

    def _on_copilot_action_triggered(self, chip: dict[str, Any]) -> None:
        """Execute clickable Copilot action chips (focus members, undo, switch mode)."""
        ctype = str(chip.get("type") or "")
        if ctype == "focus_members":
            mids = [str(x) for x in (chip.get("member_ids") or []) if x]
            if self._copilot_host is not None and mids:
                self._copilot_host.apply_viewport_focus(
                    member_ids=mids,
                    isolate=bool(chip.get("isolate", False)),
                )
        elif ctype == "undo":
            self.undo_edit()
        elif ctype == "set_mode" and chip.get("mode"):
            self.set_mode(str(chip["mode"]))


class _ViewerCopilotHost:
    """Narrow ``CopilotHost`` adapter delegating strictly to public ``StructAIViewerWindow`` APIs."""

    def __init__(self, window: StructAIViewerWindow) -> None:
        self._win = window

    def get_model(self) -> UsmModel | None:
        return self._win._model

    def get_model_path(self) -> Path | None:
        return self._win._model_path

    def get_edit_session(self) -> ModelEditSession | None:
        if self._win.edit_session is not None:
            return self._win.edit_session
        if self._win._model is not None or self.get_underlay() is not None:
            return self._win._ensure_layout2d_edit_session()
        return None

    def get_selection(self) -> list[tuple[str, str]]:
        return list(getattr(self._win, "_selected_objects", []))

    def get_display_state(self) -> dict[str, Any]:
        opts = self._win._options
        comp = getattr(opts, "force_component", None)
        return {
            "mode": opts.mode.value,
            "case_name": opts.case_name,
            "component": (
                comp.value if hasattr(comp, "value") else (str(comp) if comp is not None else "")
            ),
            "show_nodes": bool(opts.show_nodes),
        }

    def get_last_code_report(self) -> Any | None:
        return getattr(self._win, "_last_code_report", None)

    def set_last_code_report(self, report: Any) -> None:
        self._win._last_code_report = report
        if hasattr(self._win, "workbench_panel"):
            self._win.workbench_panel.populate_code_table(report)
        if hasattr(self._win, "pipeline_panel"):
            self._win.pipeline_panel.set_code_status(
                f"{report.overall_status.value} (超限 {len(report.exceedances)})"
            )

    def apply_viewport_focus(
        self,
        *,
        mode: str | None = None,
        case_name: str | None = None,
        component: str | None = None,
        member_ids: list[str] | None = None,
        node_ids: list[str] | None = None,
        isolate: bool = False,
    ) -> None:
        if mode:
            self._win.set_mode(mode)
        if case_name:
            self._win.set_case(case_name)
        if component:
            self._win.set_force_component(component)
        if member_ids is not None or node_ids is not None:
            mids = [str(m) for m in (member_ids or []) if m]
            nids = [str(n) for n in (node_ids or []) if n]
            items = [("member", m) for m in mids] + [("node", n) for n in nids]
            self._win.set_selection(items, append=False)
            if isolate:
                if mids:
                    self._win._filter.member_ids = list(mids)
                self._win.refresh_scene(reset_camera=True)
            elif len(mids) == 1:
                self._win.focus_object("member", mids[0])
            elif len(nids) == 1:
                self._win.focus_object("node", nids[0])
            else:
                self._win.refresh_scene(reset_camera=False)

    def notify_model_edited(self, label: str, *, full_rebuild: bool = False) -> None:
        if full_rebuild:
            self._win.clear_selection()
        self._win._sync_after_model_edit(label)
        if full_rebuild:
            self._win.refresh_scene(reset_camera=True)

    def get_project_output_dir(self) -> Path:
        return self._win.get_project_output_dir()

    def trigger_abaqus_solve(
        self,
        *,
        node_id: str = "",
        case_name: str = "",
        joint_type: str | None = None,
        use_solid_elements: bool = False,
        num_cpus: int = 2,
    ) -> str:
        if self._win._model is None:
            raise RuntimeError("No USM model loaded.")
        if self._win._tasks.is_busy:
            return f"已有后台任务在运行 ({self._win._tasks.current_label})，请稍后重试。"
        _call_with_supported_kwargs(
            self._win._on_run_abaqus_clicked,
            node_id=node_id,
            case_name=case_name or None,
            joint_type=joint_type,
            use_solid_elements=use_solid_elements,
            num_cpus=num_cpus,
        )
        return (
            f"已提交 Abaqus 2025 细部节点有限元后台计算任务"
            f"（目标节点: {node_id or '当前选区/自动'}, 工况: {case_name or '自动包络'}），"
            "完成后将自动加载 VTU 结果。"
        )

    def trigger_etabs_solve(self) -> str:
        if self._win._model is None:
            raise RuntimeError("No USM model loaded.")
        if self._win._tasks.is_busy:
            return f"已有后台任务在运行 ({self._win._tasks.current_label})，请稍后重试。"
        self._win._on_run_etabs_clicked()
        return "已提交 ETABS 22 后台分析任务，求解完成后将自动加载结果并刷新视口。"

    def trigger_report_build(self, output_dir: str | None = None) -> str:
        if self._win._model is None:
            raise RuntimeError("No USM model loaded.")
        if self._win._tasks.is_busy:
            return f"已有后台任务在运行 ({self._win._tasks.current_label})，请稍后重试。"
        if output_dir:
            from structai.report import generate_calculation_book
            from structai.run_manifest import find_manifest_for_usm

            model_snap = self._win._model.model_copy(deep=True)
            code_rep = self._win._last_code_report
            abq_res = self._win._last_abaqus_result
            jgj7 = getattr(abq_res, "jgj7_report", None) if abq_res is not None else None
            model_path = self._win._model_path
            target_dir = Path(output_dir)

            def _task(token: Any) -> Any:
                token.raise_if_cancelled()
                manifest = find_manifest_for_usm(model_path) if model_path else None
                return generate_calculation_book(
                    model_snap,
                    target_dir,
                    code_report=code_rep,
                    jgj7_report=jgj7,
                    auto_render=True,
                    background_color="white",
                    run_manifest=manifest,
                )

            def _done(bundle: Any) -> None:
                self._win.log_message(f"Calculation book saved: {bundle.docx_path}")

            def _failed(error: str) -> None:
                self._win.log_message(f"Calculation book export failed: {error}")

            self._win._launch_background_task("Calculation book export", _task, _done, _failed)
            return f"已启动计算书生成任务，将输出至 {target_dir}。"

        self._win._on_build_report_clicked()
        return "已启动 Word/Markdown 计算书后台生成任务。"

    def load_usm_file(self, path: str | Path) -> None:
        resolved = Path(path)
        loaded = load_usm(resolved)
        self._win.load_model(loaded, path=resolved, reset_filter=True)

    def get_underlay(self) -> Any | None:
        panel = getattr(self._win, "layout2d_panel", None)
        return getattr(panel, "_underlay", None) if panel is not None else None

    def get_layout2d_plane(self) -> Any | None:
        panel = getattr(self._win, "layout2d_panel", None)
        return getattr(panel, "_active_plane", None) if panel is not None else None

    def get_layout2d_candidates(self) -> Any | None:
        panel = getattr(self._win, "layout2d_panel", None)
        return getattr(panel, "_candidate_proposal", None) if panel is not None else None

    def set_layout2d_candidates(self, proposal: Any | None) -> None:
        panel = getattr(self._win, "layout2d_panel", None)
        if panel is None:
            return
        panel._candidate_proposal = proposal
        if hasattr(panel, "canvas"):
            panel.canvas.set_candidate_proposal(proposal)
        if proposal is None:
            panel.prompt_label.setText("已清除候选构件预览")
        else:
            panel.prompt_label.setText(
                f"AI 已识别候选构件：{len(proposal.columns)} 根柱, {len(proposal.walls)} 段墙（青色虚线预览）"
            )

    def select_objects(
        self,
        *,
        member_ids: list[str] | None = None,
        area_ids: list[str] | None = None,
        node_ids: list[str] | None = None,
        append: bool = False,
    ) -> list[tuple[str, str]]:
        """Programmatically select members, areas, and/or nodes in the 3D viewport."""
        items: list[tuple[str, str]] = []
        items.extend(("member", str(m)) for m in (member_ids or []) if str(m).strip())
        items.extend(("area", str(a)) for a in (area_ids or []) if str(a).strip())
        items.extend(("node", str(n)) for n in (node_ids or []) if str(n).strip())
        return self._win.set_selection(items, append=append)

    def set_view_filter(
        self,
        *,
        stories: list[str] | None = None,
        roles: list[str] | None = None,
        section_id: str | None = None,
        plan_story: str | None = None,
        elevation_axis: str | None = None,
        reset: bool = False,
    ) -> dict[str, Any]:
        """Switch story plan / elevation view or update visible story, role, and section filters."""
        if reset:
            self._win._on_reset_filter()
            self._win.reset_3d_view()
            return {"reset": True, "active_story": None, "stories": [], "roles": [], "section_ids": []}

        model = self._win._model
        if plan_story and model is not None:
            elevations = extract_story_elevations(model)
            matched = next(
                ((name, elev) for name, elev in elevations if name.lower() == plan_story.strip().lower()),
                None,
            )
            if matched is None:
                matched = next(
                    ((name, elev) for name, elev in elevations if plan_story.strip().lower() in name.lower()),
                    None,
                )
            if matched is None:
                avail = ", ".join(name for name, _ in elevations) or "无"
                raise ValueError(f"未找到楼层 '{plan_story}'（可用楼层: {avail}）。")
            self._win.set_plan_view(matched[0], matched[1])

        if elevation_axis and model is not None:
            token = elevation_axis.strip().upper()
            xs, ys = extract_grid_axes(model)
            if token.startswith("X") and token[1:].isdigit():
                idx = int(token[1:]) - 1
                if not (0 <= idx < len(xs)):
                    raise ValueError(f"轴线索引 '{elevation_axis}' 超出 X 轴范围 (1..{len(xs)})。")
                self._win.set_elevation_view("X", xs[idx])
            elif token.startswith("Y") and token[1:].isdigit():
                idx = int(token[1:]) - 1
                if not (0 <= idx < len(ys)):
                    raise ValueError(f"轴线索引 '{elevation_axis}' 超出 Y 轴范围 (1..{len(ys)})。")
                self._win.set_elevation_view("Y", ys[idx])
            else:
                raise ValueError(f"无法识别立面轴线 '{elevation_axis}'，请使用如 'X1' 或 'Y2'。")

        updates: dict[str, Any] = {}
        if stories is not None:
            updates["stories"] = [str(s).strip() for s in stories if str(s).strip()]
        if roles is not None:
            updates["roles"] = [str(r).strip().lower() for r in roles if str(r).strip()]
        if section_id is not None:
            sec = section_id.strip()
            updates["section_ids"] = [sec] if sec else []
        if updates:
            new_filter = self._win._filter.model_copy(update=updates)
            self._win.set_filter(new_filter)
            if hasattr(self._win, "_sync_filter_widgets"):
                self._win._sync_filter_widgets()

        f = self._win._filter
        return {
            "active_story": getattr(self._win, "_active_story_name", None),
            "stories": list(f.stories),
            "roles": list(f.roles),
            "section_ids": list(f.section_ids),
        }


def _apply_windows_app_user_model_id() -> None:
    """Set a distinct Windows AppUserModelID so the taskbar shows StructAI's icon instead of Python's."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("StructAI.Hub.Workbench")
    except Exception:
        pass


def _load_app_icon() -> QIcon | None:
    """Load the multi-resolution ``.ico`` (or fallback ``.png``) application icon."""
    assets_dir = Path(__file__).resolve().parent / "assets"
    for name in ("structai_icon.ico", "structai_icon.png"):
        icon_path = assets_dir / name
        if icon_path.is_file():
            return QIcon(str(icon_path))
    return None


def launch_viewer(
    model: UsmModel | None = None,
    model_path: str | Path | None = None,
    *,
    initial_options: DisplayOptions | None = None,
    initial_filter: ViewerFilter | None = None,
    enable_ipc: bool = False,
    headless_test: bool = False,
    title: str | None = None,
    argv: list[str] | None = None,
) -> int:
    """Create/reuse ``QApplication``, open ``StructAIViewerWindow``, and run event loop."""
    _apply_windows_app_user_model_id()
    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app_icon = _load_app_icon()
    if app_icon is not None:
        app.setWindowIcon(app_icon)
    window = StructAIViewerWindow(
        model=model,
        model_path=model_path,
        initial_options=initial_options,
        initial_filter=initial_filter,
        enable_ipc=enable_ipc,
        headless_test=headless_test,
    )
    if title:
        window.setWindowTitle(title)
    window.show()
    return int(app.exec())


__all__ = ["StructAIViewerWindow", "launch_viewer"]
