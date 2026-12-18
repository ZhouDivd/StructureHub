"""PySide6 desktop 3D engineering viewer for StructAI USM models."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStatusBar,
    QWidget,
)

from structai.usm import UsmModel, load_usm
from structai.viewer.actions import (
    EditActionsMixin,
    ExportActionsMixin,
    MenusDocksMixin,
    WindowIoActionsMixin,
    _ViewerCopilotHost,
)
from structai.viewer.animation_actions import AnimationActionsMixin
from structai.viewer.control_sync import (
    ControlSyncMixin,
    _call_with_supported_kwargs,
    _import_optional,
    _safe_available_cases,
    _safe_resolve_default_case,
    _safe_story_elevations,
)
from structai.viewer.editor import ModelEditSession
from structai.viewer.ipc_actions import IpcActionsMixin
from structai.viewer.layout_manager import LayoutActionsMixin, WorkspacePreset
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
    is_light_background,
    resolve_background_color,
)
from structai.viewer.style_actions import StyleActionsMixin
from structai.viewer.tasks import TaskController
from structai.viewer.themes import (
    _DARK_ENGINEERING_QSS,
    _LIGHT_ENGINEERING_QSS,
)
from structai.viewer.viewport_interaction import ViewportInteractionMixin
from structai.viewer.vtu_clip_actions import VtuClipActionsMixin

LARGE_MODEL_MEMBER_THRESHOLD = 2000


class StructAIViewerWindow(
    SessionActionsMixin,
    ViewportInteractionMixin,
    WindowIoActionsMixin,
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
        self._view_cube_cam_obs_id: int | None = None
        self._observed_vtk_cam: Any | None = None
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
        self._show_scene_assets_overlay: bool = True
        self._scene_asset_actors: list[str] = []
        self._scene_asset_bounds: dict[str, tuple[float, float, float, float, float, float]] = {}
        self._scene_drag_mode: bool = False
        self._scene_asset_mesh_cache: dict[tuple[str, float], tuple[Any, Any, Any]] = {}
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
        bg_hex = resolve_background_color(self._options.background_color)
        self.setStyleSheet(
            _LIGHT_ENGINEERING_QSS if is_light_background(bg_hex) else _DARK_ENGINEERING_QSS
        )

        self._build_menus_and_toolbar()
        self._build_central_area()
        self._build_filter_dock()
        self._build_inspector_dock()
        self._build_log_dock()
        self._install_redesign_actions()
        self._wire_workbench_signals()
        if not headless_test:
            self._install_interactive_lod()
        self._init_copilot()
        self._install_view_cube_camera_observer()
        self._apply_bg_theme(self._options.background_color)
        if hasattr(self, "workbench_panel"):
            bg_hex = resolve_background_color(self._options.background_color)
            light = is_light_background(bg_hex)
            self.workbench_panel.apply_theme(light)
            if hasattr(self, "results_table_panel"):
                self.results_table_panel.apply_theme(light)
        self.setStatusBar(QStatusBar(self))
        self.statusBar().setFixedHeight(24)
        self.status_solve_label = QLabel("未求解", self)
        self.status_solve_label.setObjectName("statusSolveLabel")
        self.status_selection_label = QLabel("未选择", self)
        self.status_selection_label.setObjectName("statusSelectionLabel")
        self.status_view_label = QLabel("单视口", self)
        self.status_view_label.setObjectName("statusViewLabel")
        self.status_ai_btn = QPushButton("✦ AI Copilot  Ctrl+L", self)
        self.status_ai_btn.setObjectName("statusAiBtn")
        self.status_ai_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_ai_btn.clicked.connect(lambda: self.toggle_copilot_panel())
        self.statusBar().addPermanentWidget(self.status_solve_label)
        self.statusBar().addPermanentWidget(self.status_selection_label)
        self.statusBar().addPermanentWidget(self.status_view_label)
        self.statusBar().addPermanentWidget(self.status_ai_btn)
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

    def _install_redesign_actions(self) -> None:
        """Install global panel shortcuts from the finalized workbench design."""
        self.action_toggle_model_tree = QAction("模型树 / Model Tree", self)
        self.action_toggle_model_tree.setShortcut("Alt+1")
        self.action_toggle_model_tree.triggered.connect(self.toggle_side_drawer)
        self.addAction(self.action_toggle_model_tree)

        self.action_toggle_inspector = QAction("检查器 / Inspector", self)
        self.action_toggle_inspector.setShortcut("Alt+3")
        self.action_toggle_inspector.triggered.connect(self.toggle_inspector)
        self.addAction(self.action_toggle_inspector)

        self.action_toggle_result_center = QAction("结果中心 / Result Center", self)
        self.action_toggle_result_center.setShortcuts(["Alt+2", "Alt+0"])
        self.action_toggle_result_center.triggered.connect(
            lambda: self.bottom_drawer.set_expanded(not self.bottom_drawer.is_expanded())
        )
        self.addAction(self.action_toggle_result_center)
        if hasattr(self, "panels_menu"):
            self.panels_menu.addAction(self.action_toggle_model_tree)
            self.panels_menu.addAction(self.action_toggle_result_center)
            self.panels_menu.addAction(self.action_toggle_inspector)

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
        self._unsaved_import: bool = False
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
        if hasattr(self, "scene_assets_panel") and self.scene_assets_panel is not None:
            self.scene_assets_panel.sync_from_model(model)
        if hasattr(self, "walkthrough_widget") and self.walkthrough_widget is not None:
            self.walkthrough_widget.set_model(
                model,
                case_name=self._options.case_name,
                base_dir=self._scene_assets_base_dir(),
            )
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
        if not self._confirm_unsaved_changes("新建空白模型"):
            return
        was_2d = hasattr(self, "doc_tabs") and (
            self.doc_tabs.is_layout2d_tab_active()
            if hasattr(self.doc_tabs, "is_layout2d_tab_active")
            else self.doc_tabs.current_index() == 3
        )
        self.new_model()
        if was_2d and hasattr(self, "doc_tabs"):
            self.doc_tabs.show_layout2d_tab()

    def close_model(self) -> None:
        """Close the current structural model and reset all viewports and panels."""
        scene_mod = _import_optional("structai.viewer.scene")
        if scene_mod is not None and hasattr(scene_mod, "clear_scene_geometry_cache"):
            scene_mod.clear_scene_geometry_cache()

        if self._lod_restore_timer is not None and self._lod_restore_timer.isActive():
            self._lod_restore_timer.stop()
        self._interactive_lod_active = False
        self._lod_hidden_label_actors = []
        self._leave_vtu_view_for_global_scene()
        self.stop_animation(refresh=False)

        self._model = None
        self._model_path = None
        self._unsaved_import = False
        self.edit_session = None
        self._scene = None
        self._filter = ViewerFilter()
        self._selected_object = None
        self._selected_objects = []
        self._story_elevations = []
        self._last_code_report = None
        self._last_abaqus_result = None
        self._options.case_name = ""

        self._populate_model_controls([])
        self._sync_filter_widgets()
        self._sync_controls_from_options()
        self.workbench_panel.sync_from_model(None)
        if hasattr(self, "model_tree_panel"):
            self.model_tree_panel.sync_from_model(None, set(), set())
        if hasattr(self, "plan_elev_panel"):
            self.plan_elev_panel.sync_from_model(None)
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.populate(None, "")
        if hasattr(self, "layout2d_panel"):
            self.layout2d_panel.load_custom_grids_for_usm(None)
            self.layout2d_panel.sync_from_model(None, None, fit_view=True)
        if hasattr(self, "scene_assets_panel") and self.scene_assets_panel is not None:
            self.scene_assets_panel.sync_from_model(None)
        if hasattr(self, "walkthrough_widget") and self.walkthrough_widget is not None:
            self.walkthrough_widget.set_model(None)
        if hasattr(self, "pipeline_panel"):
            self.pipeline_panel.sync_from_model(None, vtu_name="", slice_label="", code_summary="")
        if hasattr(self, "multi_viewport") and self.multi_viewport.layout_kind != "1x1":
            self.multi_viewport.set_layout_kind("1x1", None, self._options, self._filter)

        self.handle_pick_event(PickEvent())
        self._orient_widget = None
        self._camera_initialized = False
        self.refresh_scene(reset_camera=True)
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_global_tab()
        self._update_window_title()
        self._update_anim_bar_state()
        if hasattr(self, "_sync_project_dir_display"):
            self._sync_project_dir_display()
        self.log_message("已关闭当前工程。")

    def _has_unsaved_changes(self) -> bool:
        if self._model is None:
            return False
        dirty_edit = bool(self.edit_session is not None and self.edit_session.is_dirty)
        return dirty_edit or bool(getattr(self, "_unsaved_import", False))

    def _confirm_unsaved_changes(self, action_desc: str = "继续") -> bool:
        """Prompt to Save / Discard / Cancel when the active project has unsaved changes."""
        if self._headless or not self._has_unsaved_changes():
            return True
        project = (
            getattr(self._model.meta, "project", "")
            or (self._model_path.name if self._model_path else "未命名工程")
        )
        answer = QMessageBox.question(
            self,
            "未保存的工程",
            f"当前工程「{project}」有尚未保存的修改或导入内容，是否在{action_desc}前保存？",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if answer == QMessageBox.StandardButton.Save:
            return bool(self._on_save_usm_action())
        return answer in (
            QMessageBox.StandardButton.Discard,
            QMessageBox.StandardButton.Yes,
        )

    def _on_close_model_action(self) -> None:
        if self._model is None:
            self.log_message("当前没有打开的工程。")
            return
        if not self._confirm_unsaved_changes("关闭当前工程"):
            return
        self.close_model()

    def _update_window_title(self) -> None:
        if self._model is None:
            self.setWindowTitle("StructAI 3D Workbench")
            if hasattr(self, "header_bar"):
                self.header_bar.set_project_state("", dirty=False)
            return
        project = self._model.meta.project or (self._model_path.name if self._model_path else "USM")
        is_dirty = self._has_unsaved_changes()
        dirty_mark = " *" if is_dirty else ""
        self.setWindowTitle(f"StructAI 3D Workbench - {project}{dirty_mark}")
        if hasattr(self, "header_bar"):
            self.header_bar.set_project_state(project, dirty=is_dirty)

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
            if hasattr(self, "_update_vtu_cut_label"):
                self._update_vtu_cut_label()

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
            target_mode not in (ViewerMode.UTILIZATION, ViewerMode.FORCE_DIAGRAM)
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
            self._options.mode not in (ViewerMode.UTILIZATION, ViewerMode.FORCE_DIAGRAM)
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
                for name, act in actors.items():
                    if (
                        name.startswith(("value_labels-labels", "load_labels"))
                        and act is not None
                        and hasattr(act, "SetVisibility")
                    ):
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

    def _style_orientation_marker(self) -> None:
        if self._orient_widget is None:
            return
        render_mod = _import_optional("structai.viewer.render")
        styler = getattr(render_mod, "style_orientation_widget", None) if render_mod else None
        if callable(styler):
            styler(self._orient_widget, background_color=self._options.background_color)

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

    def _install_view_cube_camera_observer(self) -> None:
        cam = getattr(self.plotter, "camera", None)
        if cam is None or not hasattr(cam, "AddObserver"):
            return
        if cam is self._observed_vtk_cam and self._view_cube_cam_obs_id is not None:
            return
        try:
            self._view_cube_cam_obs_id = int(
                cam.AddObserver("ModifiedEvent", lambda *_a: self._sync_view_cube_from_plotter())
            )
            self._observed_vtk_cam = cam
        except Exception:
            pass

    def _sync_view_cube_from_plotter(self) -> None:
        vc = getattr(self, "view_cube", None)
        cam = getattr(getattr(self, "plotter", None), "camera", None)
        if vc is None or cam is None:
            return
        try:
            vc.sync_from_camera(cam.GetPosition(), cam.GetFocalPoint(), cam.GetViewUp())
        except Exception:
            pass

    def _apply_bg_theme(self, color: str) -> None:
        super()._apply_bg_theme(color)
        self._style_orientation_marker()
        light = is_light_background(resolve_background_color(color))
        if hasattr(self, "workbench_panel"):
            self.workbench_panel.apply_theme(light)
        if hasattr(self, "model_tree_panel") and hasattr(self.model_tree_panel, "apply_icon_theme"):
            self.model_tree_panel.apply_icon_theme(light)
        if hasattr(self, "inspector_panel") and hasattr(self.inspector_panel, "apply_icon_theme"):
            self.inspector_panel.apply_icon_theme(light)
        if hasattr(self, "view_cube"):
            self.view_cube.apply_theme(light)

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

    def set_camera_face(self, face: str) -> None:
        """Align the VTK camera to one of the 6 ViewCube faces (top/bottom/front/back/left/right)."""
        key = str(face or "").strip().lower()
        face_vectors: dict[str, tuple[tuple[float, float, float], tuple[float, float, float]]] = {
            "top": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
            "bottom": ((0.0, 0.0, -1.0), (0.0, -1.0, 0.0)),
            "front": ((0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
            "back": ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
            "right": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
            "left": ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        }
        spec = face_vectors.get(key)
        if spec is None:
            self.set_camera(CameraPreset.ISO)
            return

        if key == "top":
            self._options.camera_preset = CameraPreset.TOP
        elif key == "front":
            self._options.camera_preset = CameraPreset.FRONT
        elif key == "right":
            self._options.camera_preset = CameraPreset.RIGHT

        bounds = (
            compute_model_bounds(self._model)
            if self._model is not None
            else (-5.0, 5.0, -5.0, 5.0, 0.0, 5.0)
        )
        cx = 0.5 * (bounds[0] + bounds[1])
        cy = 0.5 * (bounds[2] + bounds[3])
        cz = 0.5 * (bounds[4] + bounds[5])
        span = max(
            1.0,
            bounds[1] - bounds[0],
            bounds[3] - bounds[2],
            bounds[5] - bounds[4],
        )
        dist = max(span * 1.8, 1.0)
        normal, view_up = spec
        pos = (cx + normal[0] * dist, cy + normal[1] * dist, cz + normal[2] * dist)
        focal = (cx, cy, cz)
        try:
            self.plotter.camera_position = [pos, focal, view_up]
            self.plotter.reset_camera(bounds=bounds)
            self.plotter.render()
        except Exception:
            pass
        self._sync_view_cube_from_plotter()

    def _on_view_cube_orbit_dragged(self, delta_az_deg: float, delta_el_deg: float) -> None:
        cam = getattr(self.plotter, "camera", None)
        if cam is None:
            return
        try:
            if abs(delta_az_deg) > 1e-4:
                cam.Azimuth(-float(delta_az_deg))
            if abs(delta_el_deg) > 1e-4:
                cam.Elevation(float(delta_el_deg))
            if hasattr(cam, "OrthogonalizeViewUp"):
                cam.OrthogonalizeViewUp()
            self.plotter.render()
        except Exception:
            pass
        self._sync_view_cube_from_plotter()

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
            self._sync_view_cube_from_plotter()
            return

        if cam == CameraPreset.TOP:
            self.plotter.view_xy()
        elif cam == CameraPreset.FRONT:
            self.plotter.view_xz()
        elif cam == CameraPreset.RIGHT:
            self.plotter.view_yz()
        else:
            self.plotter.view_isometric()
        self._sync_view_cube_from_plotter()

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
            if not should_reset:
                try:
                    self.plotter.render()
                except Exception:
                    pass
            self._install_view_cube_camera_observer()
            self._sync_view_cube_from_plotter()

        self._refresh_scene_assets_vtk_overlay()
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

    def closeEvent(self, event: QCloseEvent) -> None:
        """Cancel background tasks, shut down timers/IPC/VTK, and never kill a live solver silently."""
        if not self._confirm_unsaved_changes("退出软件"):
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
        if hasattr(self, "walkthrough_widget") and self.walkthrough_widget is not None:
            try:
                self.walkthrough_widget.cleanup()
            except Exception:
                pass
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.shutdown()
        self._scene_asset_mesh_cache.clear()
        self._scene_asset_actors.clear()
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
        if hasattr(self, "inspector_panel"):
            self.inspector_panel.sync_from_model(self._model, self._scene, report)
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
    if QApplication.instance() is None:
        os.environ.setdefault("QSG_RHI_BACKEND", "opengl")
        QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
        try:
            from PySide6.QtQuick import QQuickWindow, QSGRendererInterface

            QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.OpenGL)
        except Exception:
            pass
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


__all__ = ["StructAIViewerWindow", "_ViewerCopilotHost", "launch_viewer"]
