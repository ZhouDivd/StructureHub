"""PySide6 desktop 3D engineering viewer for StructAI USM models."""

from __future__ import annotations

import inspect
import math
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pyvista as pv
from PySide6.QtCore import QEvent, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QColor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QStatusBar,
    QStyle,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from structai.usm import UsmModel, UsmResults, load_usm
from structai.viewer.edit_actions import EditActionsMixin
from structai.viewer.editor import ModelEditSession
from structai.viewer.menus_docks import MenusDocksMixin
from structai.viewer.session_store import SessionActionsMixin, ViewerSessionState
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
    available_cases,
    compute_model_bounds,
    extract_story_elevations,
    is_light_background,
    model_characteristic_span,
    resolve_background_color,
    resolve_default_case,
)
from structai.viewer.tasks import TaskController
from structai.viewer.themes import (
    _BG_PRESET_ITEMS,
    _DARK_ENGINEERING_QSS,
    _LIGHT_ENGINEERING_QSS,
    _MODE_LABELS,
    _ROLE_OPTIONS,
    _TOGGLE_SPECS,
    _VTU_SCALAR_LABELS,
)
from structai.viewer.viewport_interaction import ViewportInteractionMixin, _infer_actor_kind


# Display labels for the Abaqus VTU scalars the submodel view understands.


def _import_optional(module_name: str) -> Any | None:
    try:
        return __import__(module_name, fromlist=["*"])
    except ImportError:
        return None


def _call_with_supported_kwargs(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Invoke ``fn`` passing only keyword arguments accepted by its signature."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(*args, **kwargs)

    params = sig.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return fn(*args, **kwargs)

    filtered = {k: v for k, v in kwargs.items() if k in params}
    if "filter" in params and "flt" in kwargs and "filter" not in filtered:
        filtered["filter"] = kwargs["flt"]
    if "path" in params and "output_path" in kwargs and "path" not in filtered:
        filtered["path"] = kwargs["output_path"]
    return fn(*args, **filtered)


def _model_with_results(model: UsmModel) -> UsmModel:
    if model.results is not None:
        return model
    return model.model_copy(update={"results": UsmResults()})


def _safe_story_elevations(model: UsmModel) -> list[tuple[str, float]]:
    return extract_story_elevations(_model_with_results(model))


def _safe_available_cases(model: UsmModel) -> list[str]:
    proxy = _model_with_results(model)
    try:
        return available_cases(proxy)
    except AttributeError:
        ordered: list[str] = []
        seen: set[str] = set()

        def _add(name: str) -> None:
            if name and name not in seen:
                seen.add(name)
                ordered.append(name)

        res = proxy.results
        if res is not None:
            for key in res.node_displacements:
                _add(key)
            for key in res.member_forces:
                _add(key)
            for key in res.story_drifts:
                _add(key)
            for key in res.base_reactions:
                _add(key)
        for combo in proxy.combinations:
            _add(getattr(combo, "name", getattr(combo, "id", "")))
        for lp in proxy.load_patterns:
            _add(getattr(lp, "name", getattr(lp, "id", "")))
        return ordered


def _safe_resolve_default_case(model: UsmModel, requested: str = "") -> str:
    proxy = _model_with_results(model)
    try:
        return resolve_default_case(proxy, requested)
    except AttributeError:
        cases = _safe_available_cases(model)
        if requested and requested in cases:
            return requested
        return cases[0] if cases else ""


class StructAIViewerWindow(
    SessionActionsMixin,
    ViewportInteractionMixin,
    MenusDocksMixin,
    SolveActionsMixin,
    EditActionsMixin,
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
        self._headless = (
            headless_test or os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        )
        self._model: UsmModel | None = None
        self._model_path: Path | None = Path(model_path) if model_path is not None else None
        self._options = (
            initial_options.model_copy(deep=True)
            if initial_options is not None
            else DisplayOptions()
        )
        self._filter = (
            initial_filter.model_copy(deep=True)
            if initial_filter is not None
            else ViewerFilter()
        )
        self._scene: SceneBuildResult | None = None
        self._last_pick: PickEvent | None = None
        self._story_elevations: list[tuple[str, float]] = []
        self._updating_controls = False
        self._press_pos: tuple[int, int] | None = None
        self._box_start_qt: tuple[float, float] | None = None
        self._box_dragging: bool = False
        self._right_rotating: bool = False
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
        self._camera_initialized: bool = False
        self._anim_frame: int = 0
        self._anim_frames: int = 24
        self._anim_playing: bool = False
        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self._last_code_report: Any | None = None
        self._last_handoff_path: Path | None = None
        self._last_abaqus_result: Any | None = None
        self._active_workers: list[Any] = []  # legacy alias for tests / plugins
        self._tasks = TaskController(self)

        self.camera_actions: dict[CameraPreset, QAction] = {}
        self.toggle_actions: dict[str, QAction] = {}
        self.role_checks: dict[str, QCheckBox] = {}
        self.summary_labels: dict[str, QLabel] = {}
        self.pick_labels: dict[str, QLabel] = {}

        self.setWindowTitle("StructAI 3D Workbench")
        self.setStyleSheet(_DARK_ENGINEERING_QSS)

        self._build_menus_and_toolbar()
        self._build_central_area()
        self._build_filter_dock()
        self._build_inspector_dock()
        self._build_log_dock()
        self._wire_workbench_signals()
        self.setStatusBar(QStatusBar(self))
        self._disable_wheel_on_inputs()
        self._fit_window_to_screen()
        self._tasks.busyChanged.connect(self._on_task_busy_changed)
        self._tasks.taskFailed.connect(
            lambda label, err: self.log_message(f"{label} failed: {err}")
        )
        self._tasks.taskCancelled.connect(lambda label: self.log_message(f"{label} cancelled"))
        self._tasks.taskRejected.connect(
            lambda label: self.log_message(f"{label} 未启动：已有后台任务在运行")
        )
        self._install_task_actions()
        self._sync_controls_from_options()
        self._sync_filter_widgets()

        if model is not None:
            self.load_model(model, path=model_path, reset_filter=False)
        elif model_path is not None and Path(model_path).exists():
            self.load_model(load_usm(model_path), path=model_path, reset_filter=False)
        else:
            self._update_summary_card(None)

        if enable_ipc:
            self._init_ipc()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------


    # -- colour legend --------------------------------------------------------

    def _install_legend_overlay(self, container: QWidget) -> None:
        """Attach the click-through legend card to the viewport container."""
        overlay_mod = _import_optional("structai.viewer.legend_overlay")
        if overlay_mod is None or not hasattr(overlay_mod, "create_legend_overlay"):
            return
        try:
            overlay = overlay_mod.create_legend_overlay(container)
        except Exception as exc:  # pragma: no cover - degraded GUI
            self.log_message(f"Legend overlay unavailable: {exc}")
            return
        self._legend_overlay = overlay
        if hasattr(overlay_mod, "create_modal_info_overlay"):
            try:
                self._modal_overlay = overlay_mod.create_modal_info_overlay(container)
                self._modal_overlay.reposition_in_host()
            except Exception:
                self._modal_overlay = None
        container.installEventFilter(self)
        overlay.reposition_in_host()

    def _legend_theme(self) -> str:
        bg_hex = resolve_background_color(self._options.background_color)
        return "light" if is_light_background(bg_hex) else "dark"

    def _current_legend_spec(self) -> Any:
        """Legend spec for whatever the viewport is currently showing."""
        legend_mod = _import_optional("structai.viewer.legend")
        if legend_mod is None:
            return None
        if self._vtu_active_path is not None and self._vtu_legend_spec is not None:
            return self._vtu_legend_spec
        if self._scene is None:
            return None
        return legend_mod.resolve_legend_spec(self._scene, self._options)

    def _update_legend_overlay(self) -> None:
        if self._legend_overlay is None:
            return
        self._legend_overlay.set_legend(self._current_legend_spec(), theme=self._legend_theme())

    def eventFilter(self, obj: Any, event: Any) -> bool:  # noqa: N802 - Qt naming
        if (
            self._legend_overlay is not None
            and obj is getattr(self, "_viewport_container", None)
            and event.type() == QEvent.Type.Resize
        ):
            self._legend_overlay.reposition_in_host()
            if self._modal_overlay is not None:
                self._modal_overlay.reposition_in_host()
            return super().eventFilter(obj, event)

        interactor_w = getattr(self.plotter, "interactor", None) if hasattr(self, "plotter") else None
        if not self._headless and interactor_w is not None and obj is interactor_w:
            etype = event.type()
            if etype == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
                dpr = float(obj.devicePixelRatioF()) if hasattr(obj, "devicePixelRatioF") else 1.0
                pos = event.position()
                evt = self._pick_at_display_pos(pos.x() * dpr, (float(obj.height()) - pos.y()) * dpr, multi=False)
                if evt is not None and evt.object_type == "member" and evt.object_id:
                    self.show_member_force_dialog(evt.object_id)
                return True
            if etype in (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseMove,
                QEvent.Type.MouseButtonRelease,
            ):
                if self._handle_viewport_mouse_event(obj, event):
                    return True
        return super().eventFilter(obj, event)


    def _disable_wheel_on_inputs(self) -> None:
        """Prevent mouse-wheel scrolling from accidentally mutating spinboxes, combos, or sliders."""
        from PySide6.QtCore import QObject
        from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QSlider

        class _NoWheelFilter(QObject):
            def eventFilter(self, obj: Any, event: Any) -> bool:  # noqa: N802
                if event.type() == QEvent.Type.Wheel:
                    event.ignore()
                    return True
                return False

        self._no_wheel_filter = _NoWheelFilter(self)
        for cls in (QAbstractSpinBox, QComboBox, QSlider):
            for widget in self.findChildren(cls):
                widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                widget.installEventFilter(self._no_wheel_filter)

    def _fit_window_to_screen(self) -> None:
        """Clamp and center the window strictly inside the active single monitor's usable area."""
        from PySide6.QtGui import QCursor

        screen = None
        if not self._headless:
            try:
                screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
            except Exception:  # pragma: no cover - defensive
                screen = QApplication.primaryScreen()

        if screen is None:
            self.resize(1280, 800)
            return

        avail = screen.availableGeometry()
        if avail.width() <= 0 or avail.height() <= 0:
            self.resize(1280, 800)
            return

        # Keep comfortably inside a single screen (respecting Windows DPI scaling & taskbar).
        target_w = max(800, min(1440, int(avail.width() * 0.92)))
        target_h = max(560, min(900, int(avail.height() * 0.90)))
        target_w = min(target_w, avail.width())
        target_h = min(target_h, avail.height())

        self.setMinimumSize(min(760, avail.width()), min(500, avail.height()))
        dock_w = max(210, min(280, int(target_w * 0.19)))
        for dock_name in ("filter_dock", "inspector_dock"):
            dock = getattr(self, dock_name, None)
            if dock is not None:
                dock.setMinimumWidth(160)
                dock.setMaximumWidth(max(260, int(target_w * 0.32)))
        try:
            if hasattr(self, "filter_dock") and hasattr(self, "inspector_dock"):
                self.resizeDocks(
                    [self.filter_dock, self.inspector_dock],
                    [dock_w, dock_w],
                    Qt.Orientation.Horizontal,
                )
        except Exception:  # pragma: no cover - defensive
            pass

        x = avail.x() + max(0, (avail.width() - target_w) // 2)
        y = avail.y() + max(0, (avail.height() - target_h) // 2)
        self.setGeometry(x, y, target_w, target_h)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        if self._legend_overlay is not None and self._viewport_container is not None:
            self._legend_overlay.reposition_in_host()
        if self._modal_overlay is not None and self._viewport_container is not None:
            self._modal_overlay.reposition_in_host()


    def log_message(self, message: str) -> None:
        """Append a status message to the bottom console dock and status bar."""
        if hasattr(self, "log_view"):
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
        self._vtu_active_path = None
        self._vtu_last_range = None
        self.stop_animation(refresh=False)
        if hasattr(self, "workbench_panel"):
            self.workbench_panel.exit_vtu_btn.setEnabled(False)
        if path is not None:
            self._model_path = Path(path)
            self._add_recent_file(self._model_path)
        if reset_edit_session or self.edit_session is None:
            self.edit_session = ModelEditSession(model)
        if reset_filter:
            self._filter = ViewerFilter()
            self._selected_object = None
            self._selected_objects = []

        self._story_elevations = _safe_story_elevations(model)
        cases = _safe_available_cases(model)
        if not self._options.case_name or (cases and self._options.case_name not in cases):
            self._options.case_name = _safe_resolve_default_case(model, self._options.case_name)

        self._populate_model_controls(cases)
        self._sync_filter_widgets()
        self._sync_controls_from_options()
        self.workbench_panel.sync_from_model(model)
        if hasattr(self, "model_tree_panel"):
            self.model_tree_panel.sync_from_model(model, set(self._filter.hidden_member_ids))
        if hasattr(self, "plan_elev_panel"):
            self.plan_elev_panel.sync_from_model(model)
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.populate(model, self._options.case_name)
        if hasattr(self, "multi_viewport") and self.multi_viewport.layout_kind != "1x1":
            self.multi_viewport.set_layout_kind(
                self.multi_viewport.layout_kind, model, self._options, self._filter
            )
        self.handle_pick_event(PickEvent())

        self._update_window_title()
        self._update_anim_bar_state()
        self.log_message(
            f"Loaded USM model '{model.meta.project}' "
            f"({len(model.nodes)} nodes, {len(model.members)} members)."
        )
        self._camera_initialized = False
        return self.refresh_scene(reset_camera=True)

    def _update_window_title(self) -> None:
        if self._model is None:
            self.setWindowTitle("StructAI 3D Workbench")
            return
        project = self._model.meta.project or (self._model_path.name if self._model_path else "USM")
        dirty_mark = " *" if (self.edit_session is not None and self.edit_session.dirty) else ""
        self.setWindowTitle(f"StructAI 3D Workbench - {project}{dirty_mark}")

    def _try_autoload_sibling_results(self) -> bool:
        """If the active USM has no results, auto-load a sibling ``*_results.json`` when present."""
        if self._model is None or self._model.results is not None or self._model_path is None:
            return False
        src = Path(self._model_path)
        if not src.parent.is_dir():
            return False
        candidates: list[Path] = [src.with_name(f"{src.stem}_results{src.suffix}")]
        for extra in sorted(src.parent.glob(f"{src.stem}*results*.json")):
            if extra not in candidates:
                candidates.append(extra)
        if not any(c.is_file() for c in candidates):
            for extra in sorted(src.parent.glob("*_results.json")):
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

    def set_mode(self, mode: ViewerMode | str) -> SceneBuildResult | None:
        """Switch the active viewer display mode and refresh the scene."""
        self.stop_animation(refresh=False)
        target_mode = ViewerMode(mode)
        if target_mode != ViewerMode.MODEL:
            self._try_autoload_sibling_results()
        if target_mode == ViewerMode.UTILIZATION and self._model is not None and self._model.results is not None:
            self._options.case_name = GOVERNING_CASE_KEY
        elif target_mode != ViewerMode.UTILIZATION and self._options.case_name == GOVERNING_CASE_KEY and self._model is not None:
            self._options.case_name = _safe_resolve_default_case(self._model, "")
        self._options.mode = target_mode
        self._sync_controls_from_options()
        self._update_anim_bar_state()
        if hasattr(self, "results_table_panel") and self._model is not None:
            self.results_table_panel.populate(self._model, self._options.case_name)
        return self.refresh_scene()

    def set_case(self, case_name: str) -> SceneBuildResult | None:
        """Switch the active result/load case and refresh the scene."""
        self._options.case_name = case_name
        self._sync_controls_from_options()
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.populate(self._model, case_name)
        return self.refresh_scene()

    def set_color_by(self, color_by: ColorBy | str) -> SceneBuildResult | None:
        """Switch attribute coloring scheme (role/section/material/story/dc_band)."""
        resolved = ColorBy(color_by)
        if resolved == ColorBy.DC_BAND:
            self._try_autoload_sibling_results()
            if self._model is not None and self._model.results is not None:
                self._options.case_name = GOVERNING_CASE_KEY
        elif self._options.mode != ViewerMode.UTILIZATION and self._options.case_name == GOVERNING_CASE_KEY and self._model is not None:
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
        self._options.force_component = ForceComponent(comp)
        self._sync_controls_from_options()
        return self.refresh_scene()

    def set_single_line_contours(self, enabled: bool) -> SceneBuildResult | None:
        """Toggle single-line contour rendering for post-processing modes."""
        self._options.single_line_contours = bool(enabled)
        self._sync_controls_from_options()
        return self.refresh_scene()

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

    def set_background_color(self, color: str) -> None:
        """Switch viewport background color and adapt UI/VTK contrast theme."""
        bg_hex = resolve_background_color(color)
        self._options.background_color = bg_hex
        self._apply_bg_theme(bg_hex)
        self._sync_bg_controls()
        try:
            self._apply_plotter_background(bg_hex)
        except Exception:
            pass
        vtu_path = getattr(self, "_vtu_active_path", None)
        if vtu_path is not None and Path(vtu_path).is_file():
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            camera = self.plotter.camera_position
            self.load_vtu_file(vtu_path, scalar=scalar)
            try:
                self.plotter.camera_position = camera
                self.plotter.render()
            except Exception:
                pass
        elif self._model is not None:
            self.refresh_scene()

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
        """Rebuild the 3D scene from current model, options, and filter."""
        if self._model is None:
            self._scene = None
            self.plotter.clear()
            self._update_summary_card(None)
            self._update_legend_overlay()
            return None

        should_reset = (not self._camera_initialized) if reset_camera is None else bool(reset_camera)
        scene_mod = _import_optional("structai.viewer.scene")
        render_mod = _import_optional("structai.viewer.render")
        scene: SceneBuildResult | None = None

        if scene_mod is not None and hasattr(scene_mod, "build_scene"):
            scene = _call_with_supported_kwargs(
                scene_mod.build_scene,
                self._model,
                options=self._options,
                flt=self._filter,
            )

        self._scene = scene
        if (
            scene is not None
            and render_mod is not None
            and hasattr(render_mod, "populate_plotter")
        ):
            _call_with_supported_kwargs(
                render_mod.populate_plotter,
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
            if not self._headless and getattr(self._options, "show_orientation_widget", True) and self._orient_widget is None:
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
        if hasattr(self, "multi_viewport") and self.multi_viewport.layout_kind != "1x1":
            self.multi_viewport.refresh_all(
                self._model, self._options, self._filter, reset_camera=should_reset
            )
        self._emit_ipc_state()
        return scene

    def export_screenshot(self, output_path: str | Path, *, scale: int | None = None) -> Path:
        """Save the current viewport render as a high-DPI PNG image and return its path."""
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.plotter.render()
        eff_scale = max(1, min(4, int(scale if scale is not None else getattr(self._options, "export_scale", 2))))
        try:
            image = np.asarray(self.plotter.screenshot(return_img=True, scale=eff_scale))
        except TypeError:
            image = np.asarray(self.plotter.screenshot(return_img=True))

        legend_mod = _import_optional("structai.viewer.legend")
        spec = self._current_legend_spec()
        if legend_mod is not None and spec is not None:
            image = legend_mod.draw_legend_pil(
                image,
                spec,
                theme=self._legend_theme(),
                position="top-right",
                top_inset=18 * eff_scale,
                bottom_inset=18 * eff_scale,
            )

        from PIL import Image as _PILImage

        _PILImage.fromarray(np.ascontiguousarray(image)).save(str(out))
        return out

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
        self.pick_labels["story"].setText(event.story or "-")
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

        picking_mod = _import_optional("structai.viewer.picking")
        if picking_mod is not None and hasattr(picking_mod, "format_pick_summary"):
            summary = picking_mod.format_pick_summary(event)
        else:
            summary = f"{event.object_type}:{event.object_id} ({event.role})"
        self.statusBar().showMessage(summary)

        if self._ipc_bridge is not None:
            ipc_mod = _import_optional("structai.viewer.ipc")
            if ipc_mod is not None and hasattr(ipc_mod, "ViewerEvent"):
                self._publish_ipc_event(
                    ipc_mod.ViewerEvent(event_type="pick", payload=event.model_dump())
                )

    def closeEvent(self, event: QCloseEvent) -> None:
        """Cancel background tasks, shut down timers/IPC/VTK, and never kill a live solver silently."""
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
        if self._anim_timer.isActive():
            self._anim_timer.stop()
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
        try:
            self.plotter.close()
        except Exception:
            pass
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # Control Synchronization & Slots
    # ------------------------------------------------------------------

    def _populate_model_controls(self, cases: list[str]) -> None:
        self._updating_controls = True
        try:
            self.case_combo.clear()
            if cases:
                self.case_combo.addItem("最不利组合包络 / Governing", GOVERNING_CASE_KEY)
            for case in cases:
                self.case_combo.addItem(case, case)

            self.story_list.clear()
            for story_name, elev in self._story_elevations:
                item = QListWidgetItem(f"{story_name} ({elev:.2f} m)")
                item.setData(Qt.ItemDataRole.UserRole, story_name)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked)
                self.story_list.addItem(item)

            self.section_combo.clear()
            self.section_combo.addItem("全部截面 / All", "")
            if self._model is not None:
                for sec in self._model.sections:
                    self.section_combo.addItem(f"{sec.id} ({sec.shape})", sec.id)
        finally:
            self._updating_controls = False

    def _sync_controls_from_options(self) -> None:
        self._updating_controls = True
        try:
            idx = self.mode_combo.findData(self._options.mode.value)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)

            if hasattr(self, "color_by_combo"):
                cb_idx = self.color_by_combo.findData(self._options.color_by.value)
                if cb_idx >= 0:
                    self.color_by_combo.setCurrentIndex(cb_idx)

            case_idx = self.case_combo.findData(self._options.case_name)
            if case_idx >= 0:
                self.case_combo.setCurrentIndex(case_idx)

            comp_idx = self.component_combo.findData(self._options.force_component.value)
            if comp_idx >= 0:
                self.component_combo.setCurrentIndex(comp_idx)

            is_auto = self._options.scale_factor is None or self._options.scale_factor <= 0.0
            self.auto_scale_check.setChecked(is_auto)
            self.scale_spin.setValue(0.0 if is_auto else float(self._options.scale_factor or 0.0))
            self.mode_spin.setValue(self._options.modal_index)

            for attr, action in self.toggle_actions.items():
                action.setChecked(bool(getattr(self._options, attr)))
            self._apply_bg_theme(self._options.background_color)
            self._sync_bg_controls()

            if hasattr(self, "cmap_combo"):
                c_idx = self.cmap_combo.findData(str(self._options.cmap_override or ""))
                if c_idx >= 0:
                    self.cmap_combo.setCurrentIndex(c_idx)
                self.cmap_reverse_check.setChecked(bool(self._options.cmap_reverse))
                self.n_colors_spin.setValue(int(self._options.n_colors))
                self.clim_lock_check.setChecked(bool(self._options.clim_locked))
                self.clim_min_spin.setValue(float(self._options.clim_min))
                self.clim_max_spin.setValue(float(self._options.clim_max))
        finally:
            self._updating_controls = False

    def _sync_filter_widgets(self) -> None:
        self._updating_controls = True
        try:
            story_set = {s.lower() for s in self._filter.stories}
            for i in range(self.story_list.count()):
                item = self.story_list.item(i)
                name = str(item.data(Qt.ItemDataRole.UserRole) or "")
                checked = not story_set or name.lower() in story_set
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

            role_set = {r.lower() for r in self._filter.roles}
            for role_key, cb in self.role_checks.items():
                cb.setChecked(not role_set or role_key.lower() in role_set)

            sec_val = self._filter.section_ids[0] if len(self._filter.section_ids) == 1 else ""
            sec_idx = self.section_combo.findData(sec_val)
            self.section_combo.setCurrentIndex(sec_idx if sec_idx >= 0 else 0)
        finally:
            self._updating_controls = False

    def _update_summary_card(self, scene: SceneBuildResult | None) -> None:
        if self._model is None:
            for lbl in self.summary_labels.values():
                lbl.setText("-")
            return

        total_nodes = len(self._model.nodes)
        total_members = len(self._model.members)
        total_areas = len(self._model.areas)
        vis_members = len(scene.member_ids_rendered) if scene is not None else total_members
        vis_areas = len(scene.area_ids_rendered) if scene is not None else total_areas

        self.summary_labels["nodes"].setText(str(total_nodes))
        self.summary_labels["members"].setText(
            f"{vis_members} / {total_members}" if vis_members != total_members else str(total_members)
        )
        self.summary_labels["areas"].setText(
            f"{vis_areas} / {total_areas}" if vis_areas != total_areas else str(total_areas)
        )

        max_disp = scene.max_displacement_mm if scene is not None else 0.0
        self.summary_labels["max_disp"].setText(f"{max_disp:.2f} mm")
        self.summary_labels["cases"].setText(str(len(_safe_available_cases(self._model))))

        t1 = "-"
        modal_text = ""
        if self._model.results is not None and self._model.results.modal:
            first_mode = min(self._model.results.modal, key=lambda m: m.mode)
            t1 = f"{first_mode.period_s:.3f} s"
        if self._options.mode == ViewerMode.MODAL:
            scene_mod = _import_optional("structai.viewer.scene")
            if scene_mod is not None and hasattr(scene_mod, "compute_modal_factors"):
                info = scene_mod.compute_modal_factors(self._model, self._options.modal_index)
                k = int(info["mode"])
                p_str = f"T{k}={info['period_s']:.3f}s" if info["period_s"] is not None else f"Mode {k}"
                f_str = f" ({info['frequency_hz']:.2f}Hz)" if info["frequency_hz"] is not None else ""
                modal_text = (
                    f"{p_str}{f_str} | 平动={info['translation']:.2f} "
                    f"(X={info['tx']:.2f} Y={info['ty']:.2f} Z={info['tz']:.2f}) "
                    f"扭转={info['torsion']:.2f}"
                )
                t1 = modal_text
        self.summary_labels["modal_t1"].setText(t1)
        if hasattr(self, "modal_info_label"):
            self.modal_info_label.setText(modal_text)
            # Keep the top strip uncluttered; show full draggable modal badge inside the 3D viewport.
            self.modal_info_label.setVisible(False)
        if self._modal_overlay is not None:
            show_modal = (
                bool(modal_text)
                and self._options.mode == ViewerMode.MODAL
                and self._vtu_active_path is None
            )
            self._modal_overlay.set_modal_text(
                modal_text if show_modal else "",
                theme=self._legend_theme(),
            )

    def _update_status_bar(self, scene: SceneBuildResult | None) -> None:
        if self._model is None:
            self.statusBar().showMessage("未加载模型 / Ready")
            return
        case_str = self._options.case_name or "-"
        if scene is None:
            self.statusBar().showMessage(
                f"Mode: {self._options.mode.value} | Case: {case_str}"
            )
            return
        msg = (
            f"Mode: {self._options.mode.value} | Case: {scene.case_used or case_str} | "
            f"Members: {len(scene.member_ids_rendered)} | Areas: {len(scene.area_ids_rendered)}"
        )
        if scene.scalar_title:
            lo, hi = scene.scalar_range
            msg += f" | {scene.scalar_title}: [{lo:.3g}, {hi:.3g}]"
        if (
            self._options.mode == ViewerMode.MODAL
            and hasattr(self, "modal_info_label")
            and self.modal_info_label.text()
        ):
            msg += f" | {self.modal_info_label.text()}"
        self.statusBar().showMessage(msg)

    def _on_toggle_option(self, attr: str, checked: bool) -> None:
        if self._updating_controls:
            return
        setattr(self._options, attr, checked)
        self.refresh_scene()

    def _on_mode_combo_changed(self) -> None:
        if self._updating_controls:
            return
        mode = self.mode_combo.currentData()
        if mode:
            try:
                self.set_mode(ViewerMode(mode))
            except ValueError:
                pass

    def _on_color_by_combo_changed(self) -> None:
        if self._updating_controls:
            return
        raw = str(self.color_by_combo.currentData() or "")
        if raw:
            try:
                self.set_color_by(ColorBy(raw))
            except ValueError:
                pass

    def _on_split_combo_changed(self) -> None:
        if self._updating_controls:
            return
        kind = str(self.split_combo.currentData() or "1x1")
        self.set_viewport_layout(kind)

    def _on_tree_hidden_changed(self, hidden_ids: list[str]) -> None:
        self._filter.hidden_member_ids = list(hidden_ids)
        self._filter.member_ids = []
        self.refresh_scene(reset_camera=False)

    def _on_tree_isolate_requested(self, member_ids: list[str]) -> None:
        if not member_ids:
            return
        self._filter.member_ids = list(member_ids)
        self._filter.hidden_member_ids = []
        self.refresh_scene(reset_camera=True)
        self.log_message(f"Isolated {len(member_ids)} members from model tree.")

    def _on_tree_select_requested(self, member_ids: list[str]) -> None:
        if not member_ids:
            return
        self.set_selection([("member", mid) for mid in member_ids], append=False)
        self.log_message(f"Selected {len(member_ids)} members from model tree.")

    def _on_results_table_member_selected(self, member_id: str) -> None:
        if not member_id or self._model is None:
            return
        if hasattr(self, "viewport_stack") and self.viewport_stack.currentIndex() != 0:
            self.set_viewport_layout("1x1")
        self.focus_object("member", member_id)

    def _on_results_table_members_selected(self, member_ids: list[str]) -> None:
        if not member_ids or self._model is None or len(member_ids) <= 1:
            return
        if hasattr(self, "viewport_stack") and self.viewport_stack.currentIndex() != 0:
            self.set_viewport_layout("1x1")
        self.set_selection([("member", mid) for mid in member_ids], append=False)

    def _on_case_combo_changed(self) -> None:
        if self._updating_controls:
            return
        case_name = str(self.case_combo.currentData() or self.case_combo.currentText() or "")
        self.set_case(case_name)

    def _on_component_combo_changed(self) -> None:
        if self._updating_controls:
            return
        comp = self.component_combo.currentData()
        if comp:
            try:
                self.set_force_component(ForceComponent(comp))
            except ValueError:
                pass

    def _on_scale_controls_changed(self) -> None:
        if self._updating_controls:
            return
        val = self.scale_spin.value()
        if self.sender() is self.scale_spin and val > 0.0 and self.auto_scale_check.isChecked():
            self._updating_controls = True
            self.auto_scale_check.setChecked(False)
            self._updating_controls = False

        if self.auto_scale_check.isChecked() or val <= 0.0:
            self._options.scale_factor = None
        else:
            self._options.scale_factor = val
        self.refresh_scene()

    def _on_modal_index_changed(self, value: int) -> None:
        if self._updating_controls:
            return
        self._options.modal_index = int(value)
        self.refresh_scene()

    def _apply_bg_theme(self, color: str) -> None:
        bg_hex = resolve_background_color(color)
        light = is_light_background(bg_hex)
        self.setStyleSheet(_LIGHT_ENGINEERING_QSS if light else _DARK_ENGINEERING_QSS)
        if self._headless and hasattr(self, "viewport_placeholder"):
            vp_text = "#475569" if light else "#64748b"
            self.viewport_placeholder.setStyleSheet(
                f"background-color: {bg_hex}; color: {vp_text}; font-size: 13px;"
            )

    def _sync_bg_controls(self) -> None:
        bg_hex = resolve_background_color(self._options.background_color)
        light = is_light_background(bg_hex)
        text_color = "#0f172a" if light else "#f8fafc"
        border_color = "#64748b" if light else "#94a3b8"
        self.bg_color_btn.setStyleSheet(
            f"background-color: {bg_hex}; color: {text_color}; "
            f"border: 1px solid {border_color}; border-radius: 4px; padding: 4px 10px;"
        )
        was_updating = self._updating_controls
        self._updating_controls = True
        try:
            idx = self.bg_combo.findData(bg_hex)
            if idx < 0:
                idx = self.bg_combo.findData("__custom__")
            if idx >= 0:
                self.bg_combo.setCurrentIndex(idx)
        finally:
            self._updating_controls = was_updating

    def _on_bg_combo_changed(self) -> None:
        if self._updating_controls:
            return
        data = str(self.bg_combo.currentData() or "")
        if data == "__custom__":
            self._on_pick_background_color()
            return
        if data:
            self.set_background_color(data)

    def _on_pick_background_color(self) -> None:
        current = QColor(resolve_background_color(self._options.background_color))
        chosen = QColorDialog.getColor(current, self, "选择背景颜色 / Select Background Color")
        if chosen.isValid():
            self.set_background_color(chosen.name())
        else:
            self._sync_bg_controls()

    def _refresh_active_view(self, *, preserve_camera: bool = True) -> None:
        cam = None
        if preserve_camera:
            try:
                cam = self.plotter.camera_position
            except Exception:
                cam = None
        vtu_path = getattr(self, "_vtu_active_path", None)
        if vtu_path is not None and Path(vtu_path).is_file():
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(vtu_path, scalar=scalar)
        elif self._model is not None:
            self.refresh_scene(reset_camera=not preserve_camera)
            return
        else:
            return
        if preserve_camera and cam is not None:
            try:
                self.plotter.camera_position = cam
                self.plotter.render()
            except Exception:
                pass

    def _on_cmap_controls_changed(self) -> None:
        if self._updating_controls:
            return
        self._options.cmap_override = str(self.cmap_combo.currentData() or "")
        self._options.cmap_reverse = bool(self.cmap_reverse_check.isChecked())
        self._options.n_colors = int(self.n_colors_spin.value())
        self._options.clim_locked = bool(self.clim_lock_check.isChecked())
        self._options.clim_min = float(self.clim_min_spin.value())
        self._options.clim_max = float(self.clim_max_spin.value())
        self._refresh_active_view(preserve_camera=True)

    def _on_fill_clim_from_scene(self) -> None:
        rng: tuple[float, float] | None = None
        if self._vtu_active_path is not None and self._vtu_last_range is not None:
            rng = self._vtu_last_range
        elif self._scene is not None:
            rng = self._scene.scalar_range
        if rng is None:
            return
        lo, hi = float(rng[0]), float(rng[1])
        if not (math.isfinite(lo) and math.isfinite(hi)):
            return
        if hi <= lo:
            hi = lo + max(abs(lo) * 1e-3, 1e-6)
        self._updating_controls = True
        try:
            self.clim_min_spin.setValue(lo)
            self.clim_max_spin.setValue(hi)
            self.clim_lock_check.setChecked(True)
        finally:
            self._updating_controls = False
        self._on_cmap_controls_changed()

    def _update_anim_bar_state(self) -> None:
        if not hasattr(self, "anim_bar"):
            return
        can_anim = (
            self._model is not None
            and self._vtu_active_path is None
            and self._options.mode in (ViewerMode.DEFORMED, ViewerMode.MODAL)
        )
        self.anim_bar.setEnabled(can_anim)
        if not can_anim and self._anim_playing:
            self.stop_animation(refresh=False)

    def set_animation_frame(self, k: int) -> None:
        """Advance or scrub the deformation/modal animation to frame ``k``."""
        n = max(1, int(self._anim_frames))
        frame = int(k) % n
        self._anim_frame = frame
        if self._options.mode == ViewerMode.MODAL:
            factor = math.sin(2.0 * math.pi * frame / n)
        else:
            factor = 0.5 * (1.0 - math.cos(2.0 * math.pi * frame / n))
        self._options.animation_factor = float(max(-1.0, min(1.0, factor)))

        if hasattr(self, "anim_slider"):
            was_updating = self._updating_controls
            self._updating_controls = True
            try:
                self.anim_slider.setValue(frame)
                self.anim_frame_label.setText(f"帧 {frame}/{n}")
            finally:
                self._updating_controls = was_updating

        if self._model is not None and self._vtu_active_path is None:
            self._refresh_active_view(preserve_camera=True)

    def start_animation(self) -> None:
        """Start periodic playback for deformed/modal animation."""
        if self._model is None or self._options.mode not in (ViewerMode.DEFORMED, ViewerMode.MODAL):
            return
        self._anim_playing = True
        if hasattr(self, "anim_play_btn"):
            self.anim_play_btn.setText("暂停")
            self.anim_play_btn.setIcon(
                self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPause)
            )
        speed = float(self.anim_speed_combo.currentData() or 1.0) if hasattr(self, "anim_speed_combo") else 1.0
        interval = max(20, int(round(80.0 / max(speed, 0.25))))
        self._anim_timer.start(interval)

    def stop_animation(self, *, refresh: bool = True) -> None:
        """Stop animation playback and restore ``animation_factor = 1.0``."""
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        self._anim_playing = False
        self._anim_frame = 0
        if hasattr(self, "anim_play_btn"):
            self.anim_play_btn.setText("播放")
            self.anim_play_btn.setIcon(
                self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay)
            )
            was_updating = self._updating_controls
            self._updating_controls = True
            try:
                self.anim_slider.setValue(0)
                self.anim_frame_label.setText(f"帧 0/{self._anim_frames}")
            finally:
                self._updating_controls = was_updating

        needs_reset = abs(float(self._options.animation_factor) - 1.0) > 1e-9
        self._options.animation_factor = 1.0
        if refresh and needs_reset and self._model is not None and self._vtu_active_path is None:
            self._refresh_active_view(preserve_camera=True)

    def _on_anim_toggle_clicked(self) -> None:
        if self._anim_playing:
            self.stop_animation(refresh=True)
        else:
            self.start_animation()

    def _on_anim_slider_changed(self, value: int) -> None:
        if self._updating_controls:
            return
        self.set_animation_frame(value)

    def _on_anim_speed_changed(self) -> None:
        if self._anim_playing:
            speed = float(self.anim_speed_combo.currentData() or 1.0)
            self._anim_timer.setInterval(max(20, int(round(80.0 / max(speed, 0.25)))))

    def _on_anim_tick(self) -> None:
        if not self._anim_playing:
            return
        self.set_animation_frame((self._anim_frame + 1) % self._anim_frames)

    def _on_filter_widget_changed(self) -> None:
        if self._updating_controls:
            return
        checked_stories: list[str] = []
        total_stories = self.story_list.count()
        for i in range(total_stories):
            item = self.story_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                checked_stories.append(str(item.data(Qt.ItemDataRole.UserRole) or ""))

        if total_stories == 0 or len(checked_stories) == total_stories:
            stories: list[str] = []
        elif checked_stories:
            stories = checked_stories
        else:
            stories = ["__NONE__"]

        checked_roles = [k for k, cb in self.role_checks.items() if cb.isChecked()]
        if len(checked_roles) == len(self.role_checks):
            roles: list[str] = []
        elif checked_roles:
            roles = checked_roles
        else:
            roles = ["__NONE__"]

        sec_id = str(self.section_combo.currentData() or "")
        section_ids = [sec_id] if sec_id else []

        self._filter = self._filter.model_copy(
            update={
                "stories": stories,
                "roles": roles,
                "section_ids": section_ids,
            }
        )
        self.refresh_scene()

    def _on_reset_filter(self) -> None:
        self._selected_object = None
        if hasattr(self, "workbench_panel"):
            self._updating_controls = True
            try:
                self.workbench_panel.clip_enable_check.setChecked(False)
                for key, val in (
                    ("x_min", 0),
                    ("x_max", 100),
                    ("y_min", 0),
                    ("y_max", 100),
                    ("z_min", 0),
                    ("z_max", 100),
                ):
                    self.workbench_panel.clip_spins[key].setValue(val)
            finally:
                self._updating_controls = False
        self.set_filter(ViewerFilter())
        if hasattr(self, "model_tree_panel"):
            self.model_tree_panel.sync_from_model(self._model, set())

    # ------------------------------------------------------------------
    # Dialog Actions & VTK Picking
    # ------------------------------------------------------------------


    def show_member_force_dialog(self, member_id: str | None = None) -> Any:
        """Open the in-place internal force diagram & station table dialog for a member."""
        if self._model is None:
            return None
        target = member_id
        if not target:
            mids = self._selected_member_ids()
            target = mids[0] if mids else ""
        if not target:
            self.log_message("请先左键选中一根杆件，再查看原位内力图。")
            return None
        from structai.viewer.member_force_dialog import MemberForceDialog

        dlg = MemberForceDialog(self._model, target, case_name=self._options.case_name, parent=self)
        if not self._headless:
            dlg.show()
            self._member_force_dialog = dlg
        return dlg

    def show_column_pmm_dialog(self, member_id: str | None = None) -> Any:
        """Open the 4-panel P-M2-M3 interaction curve dialog for the selected column."""
        if self._model is None:
            return None
        target = member_id
        if not target:
            mids = self._selected_member_ids()
            target = mids[0] if mids else ""
        if not target:
            self.log_message("请先左键选中一根柱子，再绘制 PMM 曲线。")
            return None
        from structai.viewer.pmm_dialog import ColumnPmmDialog

        try:
            dlg = ColumnPmmDialog(self._model, target, parent=self)
        except Exception as exc:
            self.log_message(f"绘制 PMM 曲线失败: {exc}")
            return None
        if not self._headless:
            dlg.show()
            self._column_pmm_dialog = dlg
        return dlg

    def _on_open_dialog(self) -> None:
        start_dir = str(self._model_path.parent) if self._model_path is not None else ""
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "打开 USM 模型文件",
            start_dir,
            "USM JSON (*.json);;All Files (*)",
        )
        if not path_str:
            return
        try:
            self.load_model(load_usm(path_str), path=path_str)
        except Exception as exc:
            QMessageBox.critical(self, "加载失败", str(exc))

    def _on_export_screenshot_dialog(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出截图", "viewer_snapshot.png", "PNG Images (*.png)"
        )
        if path_str:
            self.export_screenshot(path_str)

    def _on_export_multiview_dialog(self) -> None:
        if self._model is None:
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出四视图", "viewer_multiview.png", "PNG Images (*.png)"
        )
        if not path_str:
            return
        render_mod = _import_optional("structai.viewer.render")
        if render_mod is not None and hasattr(render_mod, "render_multiview_grid"):
            _call_with_supported_kwargs(
                render_mod.render_multiview_grid,
                self._model,
                path_str,
                options=self._options,
                flt=self._filter,
            )

    def _on_export_animation_dialog(self) -> None:
        if self._model is None:
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出变形动画", "viewer_deformed.mp4", "MP4 Video (*.mp4)"
        )
        if not path_str:
            return
        render_mod = _import_optional("structai.viewer.render")
        if render_mod is not None and hasattr(render_mod, "render_deformed_animation"):
            _call_with_supported_kwargs(
                render_mod.render_deformed_animation,
                self._model,
                path_str,
                options=self._options,
                flt=self._filter,
            )


    # ------------------------------------------------------------------
    # Manual Workbench Operations (Edit, Focus, Clip, VTU & Solvers)
    # ------------------------------------------------------------------

    def _sync_after_model_edit(self, note: str) -> None:
        if self.edit_session is None:
            return
        self._model = self.edit_session.model
        cases = _safe_available_cases(self._model)
        self._populate_model_controls(cases)
        self.workbench_panel.sync_from_model(self._model)
        if hasattr(self, "model_tree_panel"):
            self.model_tree_panel.sync_from_model(self._model, set(self._filter.hidden_member_ids))
        if hasattr(self, "plan_elev_panel"):
            self.plan_elev_panel.sync_from_model(self._model)
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.populate(self._model, self._options.case_name)
        self._sync_filter_widgets()
        self._sync_controls_from_options()
        self._update_window_title()
        self.refresh_scene(reset_camera=False)
        self.log_message(note)


    def run_code_check_interactive(self) -> Any:
        """Run GB 50017 / GB 50011 / GB 50010 code checks and populate the workbench table."""
        if self._model is None:
            return None
        from structai.codes import run_code_checks

        report = run_code_checks(self._model)
        self._last_code_report = report
        self.workbench_panel.populate_code_table(report)
        self.right_tabs.setCurrentWidget(self.workbench_panel)
        self.workbench_panel.tabs.setCurrentIndex(2)
        self.log_message(
            f"Code check complete: {report.overall_status.value} "
            f"(exceedances={len(report.exceedances)}, counts={report.counts})."
        )
        return report

    def load_vtu_file(
        self,
        vtu_path: str | Path,
        scalar: str = "Mises_MPa",
        *,
        reset_camera: bool = True,
    ) -> bool:
        """Render an Abaqus ``.vtu`` submodel mesh with Abaqus 12-band Rainbow & live View Cut."""
        self._vtu_ctrl.load(vtu_path)
        self._sync_vtu_cut_state_from_ui()
        chosen_scalar = self._vtu_ctrl.render_into_plotter(
            self.plotter,
            scalar=scalar,
            options=self._options,
            apply_bg_fn=self._apply_plotter_background,
            reset_camera=reset_camera,
        )
        self._vtu_active_path = self._vtu_ctrl.active_path
        self._vtu_last_range = self._vtu_ctrl.last_range
        self._vtu_legend_spec = self._vtu_ctrl.legend_spec

        if self._orient_widget is None:
            self.plotter.add_axes()
        self._add_recent_file(self._vtu_active_path)
        self.workbench_panel.exit_vtu_btn.setEnabled(True)
        self.workbench_panel.vtu_export_cuts_btn.setEnabled(True)
        self._update_vtu_cut_label()
        self._update_anim_bar_state()
        self._update_legend_overlay()
        if self._modal_overlay is not None:
            self._modal_overlay.set_modal_text("", theme=self._legend_theme())
        cut_tag = (
            f" [ViewCut {self._vtu_ctrl.cut_state.axis.upper()}={self._vtu_ctrl.cut_state.fraction*100:.0f}%]"
            if self._vtu_ctrl.cut_state.enabled
            else ""
        )
        self.log_message(
            f"Loaded Abaqus VTU '{self._vtu_active_path.name}' ({chosen_scalar or 'geometry'}){cut_tag}."
        )
        return True

    def _sync_vtu_cut_state_from_ui(self) -> None:
        wp = self.workbench_panel
        st = self._vtu_ctrl.cut_state
        st.enabled = bool(wp.vtu_cut_enable_check.isChecked())
        st.axis = str(wp.vtu_cut_axis_combo.currentData() or "x")
        st.fraction = float(wp.vtu_cut_slider.value()) / 100.0
        st.invert = bool(wp.vtu_cut_invert_check.isChecked())
        st.show_deformed = bool(wp.vtu_deform_check.isChecked())

    def _update_vtu_cut_label(self) -> None:
        wp = self.workbench_panel
        pct = int(wp.vtu_cut_slider.value())
        coord = self._vtu_ctrl.cut_coordinate_mm()
        if coord is not None:
            wp.vtu_cut_pos_label.setText(f"{pct}% ({coord:.0f} mm)")
        else:
            wp.vtu_cut_pos_label.setText(f"{pct}%")

    def exit_vtu_mode(self) -> None:
        """Return from local Abaqus VTU view back to the global USM structural scene."""
        self._vtu_ctrl.clear()
        self._vtu_active_path = None
        self._vtu_last_range = None
        self._vtu_legend_spec = None
        self.workbench_panel.exit_vtu_btn.setEnabled(False)
        self.workbench_panel.vtu_export_cuts_btn.setEnabled(False)
        self._update_anim_bar_state()
        self.refresh_scene()
        self.log_message("Returned to global USM model view.")

    # Workbench UI slots

    def _on_open_vtu_dialog(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "打开 Abaqus VTU 结果文件", "", "VTK UnstructuredGrid (*.vtu);;All Files (*)"
        )
        if path_str:
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(path_str, scalar=scalar)

    def _on_vtu_scalar_changed(self) -> None:
        if self._vtu_active_path is not None and self._vtu_active_path.is_file():
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(self._vtu_active_path, scalar=scalar, reset_camera=False)

    def _on_vtu_cut_changed(self) -> None:
        self._update_vtu_cut_label()
        if self._vtu_active_path is not None and self._vtu_active_path.is_file():
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(self._vtu_active_path, scalar=scalar, reset_camera=False)

    def _on_export_vtu_cuts_clicked(self) -> None:
        if self._vtu_active_path is None or not self._vtu_active_path.is_file():
            return
        from structai.viewer.submodel import render_abaqus_section_cuts

        out_dir = QFileDialog.getExistingDirectory(
            self, "选择剖切云图导出目录", str(self._vtu_active_path.parent)
        )
        if not out_dir:
            return
        scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
        frac = float(self.workbench_panel.vtu_cut_slider.value()) / 100.0
        deform_scale = None if self.workbench_panel.vtu_deform_check.isChecked() else 0.0
        paths = render_abaqus_section_cuts(
            self._vtu_active_path,
            out_dir,
            scalar=scalar,
            deform_scale=deform_scale,
            background_color="white",
            fraction=frac,
            title_prefix=self._vtu_active_path.stem,
        )
        self.log_message(f"Exported 4-panel Abaqus View Cuts to '{paths['sheet_2x2']}'.")

    def _on_clip_controls_changed(self) -> None:
        if self._updating_controls:
            return
        # When viewing an Abaqus VTU, apply the 3D clipping box directly to the VTU mesh.
        if self._vtu_active_path is not None and self._vtu_ctrl.raw_mesh is not None:
            if not self.workbench_panel.clip_enable_check.isChecked():
                self._vtu_ctrl.clip_box = None
            else:
                xmin, xmax, ymin, ymax, zmin, zmax = (float(v) for v in self._vtu_ctrl.raw_mesh.bounds)
                dx, dy, dz = max(xmax - xmin, 1e-6), max(ymax - ymin, 1e-6), max(zmax - zmin, 1e-6)
                sp = self.workbench_panel.clip_spins
                x0, x1 = sorted((sp["x_min"].value() / 100.0, sp["x_max"].value() / 100.0))
                y0, y1 = sorted((sp["y_min"].value() / 100.0, sp["y_max"].value() / 100.0))
                z0, z1 = sorted((sp["z_min"].value() / 100.0, sp["z_max"].value() / 100.0))
                self._vtu_ctrl.clip_box = (
                    xmin + x0 * dx,
                    xmin + x1 * dx,
                    ymin + y0 * dy,
                    ymin + y1 * dy,
                    zmin + z0 * dz,
                    zmin + z1 * dz,
                )
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(self._vtu_active_path, scalar=scalar, reset_camera=False)
            return

        if self._model is None:
            return
        if not self.workbench_panel.clip_enable_check.isChecked():
            self.set_clip_box(None)
            return
        xmin, xmax, ymin, ymax, zmin, zmax = compute_model_bounds(self._model)
        dx, dy, dz = max(xmax - xmin, 1e-6), max(ymax - ymin, 1e-6), max(zmax - zmin, 1e-6)
        sp = self.workbench_panel.clip_spins
        x0, x1 = sorted((sp["x_min"].value() / 100.0, sp["x_max"].value() / 100.0))
        y0, y1 = sorted((sp["y_min"].value() / 100.0, sp["y_max"].value() / 100.0))
        z0, z1 = sorted((sp["z_min"].value() / 100.0, sp["z_max"].value() / 100.0))
        box = (
            xmin + x0 * dx,
            xmin + x1 * dx,
            ymin + y0 * dy,
            ymin + y1 * dy,
            zmin + z0 * dz,
            zmin + z1 * dz,
        )
        self.set_clip_box(box)

    def _on_reset_clip_clicked(self) -> None:
        self._updating_controls = True
        try:
            self.workbench_panel.clip_enable_check.setChecked(False)
            self.workbench_panel.vtu_cut_enable_check.setChecked(False)
            self.workbench_panel.vtu_cut_invert_check.setChecked(False)
            self.workbench_panel.vtu_cut_slider.setValue(50)
            for key, val in (
                ("x_min", 0),
                ("x_max", 100),
                ("y_min", 0),
                ("y_max", 100),
                ("z_min", 0),
                ("z_max", 100),
            ):
                self.workbench_panel.clip_spins[key].setValue(val)
        finally:
            self._updating_controls = False

        if self._vtu_active_path is not None and self._vtu_active_path.is_file():
            self._vtu_ctrl.clip_box = None
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(self._vtu_active_path, scalar=scalar, reset_camera=False)
            return

        self.set_clip_box(None)

    def show_graphics_preferences_dialog(self) -> Any:
        """Open ETABS-style Options -> Graphics Preferences dialog."""
        from structai.viewer.preferences_dialog import GraphicsPreferencesDialog

        dlg = GraphicsPreferencesDialog(
            self._options,
            on_apply=self._apply_graphics_preferences,
            parent=self,
        )
        if not self._headless:
            dlg.exec()
        return dlg

    def _apply_graphics_preferences(self, values: dict[str, Any]) -> None:
        self._options.show_value_labels = bool(values.get("show_value_labels", True))
        self._options.show_all_labels = bool(values.get("show_all_labels", True))
        self._options.label_font_size = int(values.get("label_font_size", 10))
        fam = str(values.get("label_font_family", "arial"))
        if fam in ("arial", "courier", "times"):
            self._options.label_font_family = fam  # type: ignore[assignment]
        self._options.line_width = float(values.get("line_width", 4.5))
        self._options.area_opacity = float(values.get("area_opacity", 0.55))
        self._options.anti_aliasing = bool(values.get("anti_aliasing", True))
        self._options.gradient_background = bool(values.get("gradient_background", True))
        self._options.export_scale = max(1, min(4, int(values.get("export_scale", 2))))

        self._updating_controls = True
        try:
            wp = self.workbench_panel
            wp.line_width_spin.setValue(self._options.line_width)
            wp.area_opacity_slider.setValue(int(round(self._options.area_opacity * 100.0)))
            wp.show_all_labels_check.setChecked(self._options.show_all_labels)
            wp.label_font_size_spin.setValue(self._options.label_font_size)
            idx_fam = wp.label_font_family_combo.findData(self._options.label_font_family)
            if idx_fam >= 0:
                wp.label_font_family_combo.setCurrentIndex(idx_fam)
            idx_sc = wp.export_scale_combo.findData(self._options.export_scale)
            if idx_sc >= 0:
                wp.export_scale_combo.setCurrentIndex(idx_sc)
            if "show_value_labels" in self.toggle_actions:
                self.toggle_actions["show_value_labels"].setChecked(self._options.show_value_labels)
        finally:
            self._updating_controls = False

        if self._vtu_active_path is None:
            self.refresh_scene()
        self.log_message(
            f"已应用图形首选项 (字号 {self._options.label_font_size}pt, 字体 {self._options.label_font_family}, 导出 {self._options.export_scale}x)."
        )

    def _on_reset_graphics_defaults(self) -> None:
        defaults = DisplayOptions()
        self._apply_graphics_preferences(
            {
                "show_value_labels": defaults.show_value_labels,
                "show_all_labels": defaults.show_all_labels,
                "label_font_size": defaults.label_font_size,
                "label_font_family": defaults.label_font_family,
                "line_width": defaults.line_width,
                "area_opacity": defaults.area_opacity,
                "anti_aliasing": defaults.anti_aliasing,
                "gradient_background": defaults.gradient_background,
                "export_scale": defaults.export_scale,
            }
        )

    def _on_style_controls_changed(self) -> None:
        if self._updating_controls:
            return
        wp = self.workbench_panel
        self._options.line_width = float(wp.line_width_spin.value())
        self._options.area_opacity = float(wp.area_opacity_slider.value()) / 100.0
        self._options.show_all_labels = bool(wp.show_all_labels_check.isChecked())
        self._options.label_font_size = int(wp.label_font_size_spin.value())
        fam = str(wp.label_font_family_combo.currentData() or "arial")
        if fam in ("arial", "courier", "times"):
            self._options.label_font_family = fam  # type: ignore[assignment]
        self._options.export_scale = max(1, int(wp.export_scale_combo.currentData() or 2))
        if self._vtu_active_path is None:
            self.refresh_scene()


    # ------------------------------------------------------------------
    # Optional IPC Integration
    # ------------------------------------------------------------------

    def _init_ipc(self) -> None:
        ipc_mod = _import_optional("structai.viewer.ipc")
        if ipc_mod is None or not hasattr(ipc_mod, "ViewerIpcBridge"):
            return
        try:
            self._ipc_bridge = ipc_mod.ViewerIpcBridge()
            start_fn = getattr(self._ipc_bridge, "start", None)
            if callable(start_fn):
                start_fn()
        except Exception:
            self._ipc_bridge = None
            return

        self._ipc_timer = QTimer(self)
        self._ipc_timer.setInterval(100)
        self._ipc_timer.timeout.connect(self._poll_ipc_commands)
        self._ipc_timer.start()

    def _poll_ipc_commands(self) -> None:
        if self._ipc_bridge is None:
            return
        for method_name in ("drain_commands", "poll_commands", "pop_commands"):
            fn = getattr(self._ipc_bridge, method_name, None)
            if callable(fn):
                for cmd in fn() or ():
                    self._apply_ipc_command(cmd)
                return

        for method_name in ("pop_command", "poll", "receive"):
            fn = getattr(self._ipc_bridge, method_name, None)
            if callable(fn):
                cmd = fn()
                if cmd is not None:
                    self._apply_ipc_command(cmd)
                return

    def _apply_ipc_command(self, cmd: Any) -> None:
        action = getattr(cmd, "action", getattr(cmd, "command", ""))
        payload = getattr(cmd, "payload", {}) or {}
        if action == "set_mode" and "mode" in payload:
            self.set_mode(payload["mode"])
        elif action == "set_case" and "case_name" in payload:
            self.set_case(str(payload["case_name"]))
        elif action == "set_camera" and "preset" in payload:
            self.set_camera(payload["preset"])
        elif action == "set_filter":
            self.set_filter(ViewerFilter.model_validate(payload))
        elif action == "screenshot" and "output_path" in payload:
            self.export_screenshot(payload["output_path"])

    def _publish_ipc_event(self, evt: Any) -> None:
        if self._ipc_bridge is None:
            return
        for method_name in ("publish", "emit", "send_event"):
            fn = getattr(self._ipc_bridge, method_name, None)
            if callable(fn):
                try:
                    fn(evt)
                except Exception:
                    pass
                return

    def _emit_ipc_state(self) -> None:
        if self._ipc_bridge is None:
            return
        ipc_mod = _import_optional("structai.viewer.ipc")
        if ipc_mod is None or not hasattr(ipc_mod, "ViewerEvent"):
            return
        self._publish_ipc_event(
            ipc_mod.ViewerEvent(
                event_type="scene_updated",
                payload={
                    "mode": self._options.mode.value,
                    "case_name": self._options.case_name,
                },
            )
        )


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
    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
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
