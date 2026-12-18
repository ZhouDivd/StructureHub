"""Menus, header toolbar, workspace preset, theme toggle, and Copilot toggle actions."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QComboBox, QMenu

from structai.viewer.chrome_widgets import RibbonBar, WorkflowHeaderBar
from structai.viewer.layout_manager import WORKSPACE_LABELS, WorkspacePreset
from structai.viewer.state import (
    CameraPreset,
    ViewerMode,
    is_light_background,
    resolve_background_color,
)
from structai.viewer.svg_icons import svg_icon
from structai.viewer.themes import _TOGGLE_SPECS, get_theme_tokens

_ARCH_DISPLAY_TOGGLES: tuple[tuple[str, str], ...] = (
    ("enable_ssao", "环境光遮蔽 (SSAO)"),
    ("show_member_edges", "显示构件轮廓线"),
    ("extrude_areas", "楼板/墙实体厚度"),
)


class MenusToolbarMixin:
    """Mixin assembling menus, WorkflowHeaderBar, workspace presets, and Copilot toggle."""

    def _build_menus_and_toolbar(self) -> None:
        self.menuBar().hide()
        self.header_bar = WorkflowHeaderBar(self)
        # Ribbon is created here and wired to existing actions; ``_build_central_area``
        # (owned by the DocksPanels mixin) mounts it below the header bar.
        self.ribbon_bar = RibbonBar(self)
        self._sync_header_ribbon_workflow()

        self.main_menu = QMenu(self)
        file_menu = self.main_menu.addMenu("文件 / File")
        edit_menu = self.main_menu.addMenu("编辑 / Edit")
        view_menu = self.main_menu.addMenu("视图 / View")
        options_menu = self.main_menu.addMenu("选项 / Options")
        export_menu = self.main_menu.addMenu("导出 / Export")

        self.action_new = QAction("新建模型 / New USM", self)
        self.action_new.setShortcut("Ctrl+N")
        self.action_new.triggered.connect(self._on_new_model_action)
        file_menu.addAction(self.action_new)
        self.addAction(self.action_new)

        self.action_open = QAction("打开 USM", self)
        self.action_open.setShortcut("Ctrl+O")
        self.action_open.triggered.connect(self._on_open_dialog)
        file_menu.addAction(self.action_open)
        self.addAction(self.action_open)

        self.action_import_yjk = QAction("导入 YJK 模型/结果 (.ydb)...", self)
        self.action_import_yjk.triggered.connect(self._on_import_yjk_ydb_dialog)
        file_menu.addAction(self.action_import_yjk)

        self.action_import_scene_asset = QAction(
            "导入游戏场景 / Rhino (.3dm / .glb / .obj / .stl)...", self
        )
        self.action_import_scene_asset.triggered.connect(self._on_import_scene_asset_dialog)
        file_menu.addAction(self.action_import_scene_asset)

        self.action_save_usm = QAction("保存 USM", self)
        self.action_save_usm.setShortcut("Ctrl+S")
        self.action_save_usm.triggered.connect(self._on_save_usm_action)
        file_menu.addAction(self.action_save_usm)
        self.addAction(self.action_save_usm)

        self.action_save_as = QAction("另存为 USM...", self)
        self.action_save_as.triggered.connect(self._on_save_as_dialog)
        file_menu.addAction(self.action_save_as)

        self.action_close = QAction("关闭当前工程 / Close Project", self)
        self.action_close.setShortcut("Ctrl+W")
        self.action_close.triggered.connect(self._on_close_model_action)
        file_menu.addAction(self.action_close)
        self.addAction(self.action_close)

        self.action_set_project_dir = QAction("设置工程输出目录...", self)
        self.action_set_project_dir.triggered.connect(self._on_select_project_dir_dialog)
        file_menu.addAction(self.action_set_project_dir)

        file_menu.addSeparator()
        self.action_open_vtu = QAction("打开 Abaqus VTU...", self)
        self.action_open_vtu.triggered.connect(self._on_open_vtu_dialog)
        file_menu.addAction(self.action_open_vtu)

        file_menu.addSeparator()
        self.action_save_session = QAction("保存工作台会话...", self)
        self.action_save_session.setShortcut("Ctrl+Shift+S")
        self.action_save_session.triggered.connect(self._on_save_session_dialog)
        file_menu.addAction(self.action_save_session)
        self.addAction(self.action_save_session)

        self.action_load_session = QAction("加载工作台会话...", self)
        self.action_load_session.setShortcut("Ctrl+Shift+O")
        self.action_load_session.triggered.connect(self._on_load_session_dialog)
        file_menu.addAction(self.action_load_session)
        self.addAction(self.action_load_session)

        file_menu.addSeparator()
        self.recent_menu = file_menu.addMenu("最近打开 / Recent Files")
        self._rebuild_recent_menu()

        self.action_undo = QAction("撤销", self)
        self.action_undo.setShortcut("Ctrl+Z")
        self.action_undo.triggered.connect(self.undo_edit)
        edit_menu.addAction(self.action_undo)
        self.addAction(self.action_undo)

        self.action_redo = QAction("重做", self)
        self.action_redo.setShortcut("Ctrl+Y")
        self.action_redo.triggered.connect(self.redo_edit)
        edit_menu.addAction(self.action_redo)
        self.addAction(self.action_redo)

        self.action_screenshot = QAction("导出截图", self)
        self.action_screenshot.setShortcut("Ctrl+Shift+P")
        self.action_screenshot.triggered.connect(self._on_export_screenshot_dialog)
        export_menu.addAction(self.action_screenshot)
        self.addAction(self.action_screenshot)

        self.action_multiview = QAction("导出四视图", self)
        self.action_multiview.triggered.connect(self._on_export_multiview_dialog)
        export_menu.addAction(self.action_multiview)

        self.action_animate = QAction("导出动画", self)
        self.action_animate.triggered.connect(self._on_export_animation_dialog)
        export_menu.addAction(self.action_animate)

        export_menu.addSeparator()

        self.action_yjk_params = QAction("YJK 前处理参数...", self)
        self.action_yjk_params.triggered.connect(self._on_yjk_params_dialog)
        export_menu.addAction(self.action_yjk_params)

        self.action_export_yjk = QAction("导出 YJK 模型 (.ydb)...", self)
        self.action_export_yjk.triggered.connect(self._on_export_yjk_dialog)
        export_menu.addAction(self.action_export_yjk)

        self.action_export_etabs = QAction("导出 ETABS 模型 (.edb)...", self)
        self.action_export_etabs.triggered.connect(self._on_export_etabs_dialog)
        export_menu.addAction(self.action_export_etabs)

        export_menu.addSeparator()

        self.action_export_digital_asset = QAction("导出数字资产 (GLB / OBJ / IFC)...", self)
        self.action_export_digital_asset.triggered.connect(self._on_export_digital_asset_dialog)
        export_menu.addAction(self.action_export_digital_asset)

        self.action_export_walkthrough = QAction("导出离线漫游网页 (.html)...", self)
        self.action_export_walkthrough.triggered.connect(self._on_export_walkthrough_dialog)
        export_menu.addAction(self.action_export_walkthrough)

        for preset in (CameraPreset.ISO, CameraPreset.TOP, CameraPreset.FRONT, CameraPreset.RIGHT):
            act = QAction(preset.value.upper(), self)
            act.triggered.connect(lambda _checked=False, p=preset: self.set_camera(p))
            self.camera_actions[preset] = act
            view_menu.addAction(act)

        view_menu.addSeparator()

        for attr, label in (*_TOGGLE_SPECS, *_ARCH_DISPLAY_TOGGLES):
            act = QAction(label, self)
            act.setCheckable(True)
            act.setChecked(bool(getattr(self._options, attr)))
            act.toggled.connect(lambda checked, k=attr: self._on_toggle_option(k, checked))
            self.toggle_actions[attr] = act
            view_menu.addAction(act)

        view_menu.addSeparator()
        self.view_menu = view_menu
        self.workspace_menu = view_menu.addMenu("工作区布局 / Workspace")
        for preset, label in WORKSPACE_LABELS:
            act = QAction(label, self)
            act.setCheckable(True)
            act.triggered.connect(lambda _checked=False, p=preset: self.set_workspace(p))
            self.workspace_actions[preset] = act
            self.workspace_menu.addAction(act)
        self.workspace_menu.addSeparator()
        self.action_reset_layout = QAction("重置默认布局 / Reset Layout", self)
        self.action_reset_layout.triggered.connect(self.reset_layout)
        self.workspace_menu.addAction(self.action_reset_layout)
        self.panels_menu = view_menu.addMenu("面板 / Panels")

        view_menu.addSeparator()
        self.action_open_walkthrough = QAction("进入游戏漫游", self)
        self.action_open_walkthrough.triggered.connect(self.show_walkthrough_tab)
        view_menu.addAction(self.action_open_walkthrough)

        view_menu.addSeparator()
        self.action_bg_color = QAction("图形颜色 / 背景颜色...", self)
        self.action_bg_color.triggered.connect(self._on_pick_background_color)
        view_menu.addAction(self.action_bg_color)

        self.action_graphics_prefs = QAction("图形首选项(P)...", self)
        self.action_graphics_prefs.setShortcut("Ctrl+,")
        self.action_graphics_prefs.triggered.connect(self.show_graphics_preferences_dialog)
        self.addAction(self.action_graphics_prefs)
        options_menu.addAction(self.action_graphics_prefs)
        options_menu.addAction(self.action_bg_color)
        options_menu.addSeparator()
        self.action_reset_prefs = QAction("恢复默认设置(R)", self)
        self.action_reset_prefs.triggered.connect(self._on_reset_graphics_defaults)
        options_menu.addAction(self.action_reset_prefs)

        # Attach folded menus & export popup to header bar
        self.header_bar.bind_main_menu(self.main_menu)
        export_popup = QMenu(self)
        for act in (
            self.action_screenshot,
            self.action_multiview,
            self.action_animate,
        ):
            export_popup.addAction(act)
        export_popup.addSeparator()
        export_popup.addAction(self.action_yjk_params)
        export_popup.addAction(self.action_export_yjk)
        export_popup.addAction(self.action_export_etabs)
        export_popup.addSeparator()
        export_popup.addAction(self.action_export_digital_asset)
        export_popup.addAction(self.action_export_walkthrough)
        self.header_bar.bind_export_menu(export_popup)

        self.header_bar.new_btn.clicked.connect(self.action_new.trigger)
        self.header_bar.open_btn.clicked.connect(self.action_open.trigger)
        self.header_bar.save_btn.clicked.connect(self.action_save_usm.trigger)
        self.header_bar.close_btn.clicked.connect(self.action_close.trigger)
        self.header_bar.undo_btn.clicked.connect(self.action_undo.trigger)
        self.header_bar.redo_btn.clicked.connect(self.action_redo.trigger)
        self.header_bar.workflowSelected.connect(self._on_header_workflow_selected)
        self.header_bar.tree_toggle_btn.clicked.connect(lambda: self.toggle_side_drawer())
        self.header_bar.inspector_toggle_btn.clicked.connect(lambda: self.toggle_inspector())
        self.header_bar.theme_toggle_btn.clicked.connect(self._on_quick_theme_toggle)

        # Ribbon: actions map onto the same existing business methods/controls; the
        # active tab mirrors the header workflow pill selection.
        self.ribbon_bar.actionRequested.connect(self._on_ribbon_action)
        self.ribbon_bar.workflowSelected.connect(self._on_ribbon_workflow_selected)

        self.action_toggle_ribbon = QAction("展开/折叠功能区 (Ribbon)", self)
        self.action_toggle_ribbon.setShortcut("Ctrl+F1")
        self.action_toggle_ribbon.triggered.connect(self.ribbon_bar.toggle_collapsed)
        self.addAction(self.action_toggle_ribbon)
        self.panels_menu.addAction(self.action_toggle_ribbon)

        self.action_toggle_copilot = QAction("AI Copilot", self)
        self.action_toggle_copilot.setCheckable(True)
        self.action_toggle_copilot.setShortcut("Ctrl+L")
        self.action_toggle_copilot.toggled.connect(self.toggle_copilot_panel)
        self.addAction(self.action_toggle_copilot)
        self.panels_menu.addAction(self.action_toggle_copilot)

        self._refresh_menu_icons(
            is_light_background(resolve_background_color(self._options.background_color))
        )

        self.split_combo = self.header_bar.split_combo
        self.split_combo.currentIndexChanged.connect(self._on_split_combo_changed)

        # Compatibility hidden combo synced with header workflow pills & workspace_actions
        self.workspace_combo = QComboBox(self)
        for preset, label in WORKSPACE_LABELS:
            self.workspace_combo.addItem(label, preset.value)
        self.workspace_combo.currentIndexChanged.connect(self._on_workspace_combo_changed)
        self.workspace_combo.hide()

    def _on_header_workflow_selected(self, key: str) -> None:
        # Keep the Ribbon tab in lock-step with the header workflow pill.
        if hasattr(self, "ribbon_bar"):
            self.ribbon_bar.set_active_workflow(key)

        if key == "loads":
            # Loads workflow opens the edit / load-controls page only; it does NOT map
            # onto a WorkspacePreset (no perspective switch).
            self._open_rail_page("edit", drawer_open=True)
            return

        if key == "modeling":
            self.set_workspace(WorkspacePreset.MODELING)
        elif key == "analysis":
            self.set_workspace(WorkspacePreset.ANALYSIS)
        elif key == "results":
            self.set_workspace(WorkspacePreset.ANALYSIS)
            self._open_rail_page("style", drawer_open=True)
            if (
                self._model is not None
                and self._model.results is not None
                and self._options.mode == self._options.mode.MODEL
            ):
                self.set_mode(self._options.mode.UTILIZATION)
        elif key == "detail":
            self.set_workspace(WorkspacePreset.DETAIL)
        elif key == "code":
            self._open_rail_page("solve", drawer_open=True)
            if self._model is not None and self._last_code_report is None:
                self.run_code_check_interactive()

    def _sync_header_ribbon_workflow(self) -> None:
        """Wrap both widgets' ``set_active_workflow`` so programmatic calls stay in sync.

        The originals are kept on the instances; the wrappers call the opposite
        widget's original setter to avoid recursion. Keys unknown to the header
        (e.g. ``loads``) are ignored there, exactly as before.
        """
        header = self.header_bar
        ribbon = self.ribbon_bar
        orig_header_set = header.set_active_workflow
        orig_ribbon_set = ribbon.set_active_workflow

        def _header_synced(key: str) -> None:
            orig_header_set(key)
            orig_ribbon_set(key)

        def _ribbon_synced(key: str) -> None:
            orig_ribbon_set(key)
            orig_header_set(key)

        header.set_active_workflow = _header_synced  # type: ignore[method-assign]
        ribbon.set_active_workflow = _ribbon_synced  # type: ignore[method-assign]

    def _on_ribbon_workflow_selected(self, key: str) -> None:
        """Mirror a Ribbon tab selection onto the header pill, then route the workflow."""
        if hasattr(self, "header_bar"):
            self.header_bar.set_active_workflow(key)
        self._on_header_workflow_selected(key)

    _MENU_ICON_SPECS: tuple[tuple[str, str], ...] = (
        ("action_new", "new"),
        ("action_open", "open"),
        ("action_import_yjk", "import_model"),
        ("action_import_scene_asset", "scene"),
        ("action_save_usm", "save"),
        ("action_save_as", "save"),
        ("action_close", "close"),
        ("action_open_vtu", "open_vtu"),
        ("action_save_session", "session"),
        ("action_load_session", "session"),
        ("action_undo", "undo"),
        ("action_redo", "redo"),
        ("action_screenshot", "screenshot"),
        ("action_multiview", "viewport_split"),
        ("action_animate", "play"),
        ("action_yjk_params", "yjk_params"),
        ("action_export_yjk", "export"),
        ("action_export_etabs", "export"),
        ("action_export_digital_asset", "export"),
        ("action_export_walkthrough", "walkthrough"),
        ("action_open_walkthrough", "walkthrough"),
        ("action_graphics_prefs", "preferences"),
    )

    def _refresh_menu_icons(self, light: bool) -> None:
        """Refresh menu action icons with theme-aware 1.5px linear SVGs."""
        color = get_theme_tokens(bool(light))["text2"]
        for attr, icon_name in self._MENU_ICON_SPECS:
            act = getattr(self, attr, None)
            if act is not None:
                act.setIcon(svg_icon(icon_name, color=color, size=16))

    # ------------------------------------------------------------------
    # Ribbon action dispatch
    # ------------------------------------------------------------------
    # Tokens that trigger an existing window-level QAction (``trigger()``).
    _RIBBON_ACTION_ATTRS: dict[str, str] = {
        "modeling.new": "action_new",
        "modeling.open": "action_open",
        "modeling.import": "action_import_yjk",
        "analysis.yjk_params": "action_yjk_params",
        "results.screenshot": "action_screenshot",
        "detail.open_vtu": "action_open_vtu",
    }

    # Tokens that call an existing business method / helper on the window.
    _RIBBON_METHODS: dict[str, str] = {
        "modeling.layout2d": "_ribbon_open_layout2d",
        "modeling.edit": "_ribbon_open_edit_page",
        "modeling.scene": "_ribbon_open_scene_page",
        "modeling.filter": "_ribbon_open_filter_page",
        "loads.pattern": "_ribbon_open_edit_page",
        "loads.apply": "_on_apply_load_clicked",
        "loads.clear": "_on_clear_load_clicked",
        "loads.toggle_markers": "_ribbon_toggle_load_markers",
        "analysis.run_etabs": "_on_run_etabs_clicked",
        "analysis.etabs": "_on_run_etabs_clicked",
        "analysis.run_yjk": "_on_run_yjk_clicked",
        "analysis.yjk": "_on_run_yjk_clicked",
        "analysis.settings": "_ribbon_open_analysis_page",
        "analysis.page": "_ribbon_open_analysis_page",
        "results.model": "_ribbon_show_model",
        "results.deformed": "_ribbon_show_deformed",
        "results.force_diagram": "_ribbon_show_force_diagram",
        "results.contour": "_ribbon_show_contour",
        "results.modal": "_ribbon_show_modal",
        "results.style": "_ribbon_open_style_page",
        "results.style_page": "_ribbon_open_style_page",
        "detail.handoff": "_on_handoff_clicked",
        "detail.run_abaqus": "_on_run_abaqus_clicked",
        "detail.contour": "_ribbon_open_vtu_page",
        "detail.page": "_ribbon_open_vtu_page",
        "code.run": "run_code_check_interactive",
        "code.run_check": "run_code_check_interactive",
        "code.report": "_on_build_report_clicked",
        "code.table": "_ribbon_open_results_table",
    }

    def _on_ribbon_action(self, token: str) -> None:
        """Dispatch a Ribbon button token to an existing action or method.

        Business logic is never duplicated here: unknown / unavailable targets are
        skipped silently so the Ribbon degrades gracefully in partial test windows.
        """
        action_attr = self._RIBBON_ACTION_ATTRS.get(token)
        if action_attr is not None:
            action = getattr(self, action_attr, None)
            if action is not None:
                action.trigger()
            return

        method_name = self._RIBBON_METHODS.get(token)
        if method_name is not None:
            method = getattr(self, method_name, None)
            if callable(method):
                method()

    # -- Ribbon page / mode helpers ------------------------------------
    def _ribbon_open_edit_page(self) -> None:
        if hasattr(self, "_open_rail_page"):
            self._open_rail_page("edit", drawer_open=True)

    def _ribbon_open_layout2d(self) -> None:
        self._ribbon_open_edit_page()
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_layout2d_tab()

    def _ribbon_open_scene_page(self) -> None:
        if hasattr(self, "_open_rail_page"):
            self._open_rail_page("scene", drawer_open=True)

    def _ribbon_open_filter_page(self) -> None:
        if hasattr(self, "_open_rail_page"):
            self._open_rail_page("filter", drawer_open=True)

    def _ribbon_toggle_load_markers(self) -> None:
        toggles = getattr(self, "toggle_actions", {})
        if "show_loads" in toggles:
            toggles["show_loads"].trigger()
        elif hasattr(self, "_options"):
            self._options.show_loads = not bool(getattr(self._options, "show_loads", False))
            if hasattr(self, "refresh_scene"):
                self.refresh_scene()

    def _ribbon_open_analysis_page(self) -> None:
        if hasattr(self, "_open_rail_page"):
            self._open_rail_page("pipeline", drawer_open=True)

    def _ribbon_open_style_page(self) -> None:
        if hasattr(self, "_open_rail_page"):
            self._open_rail_page("style", drawer_open=True)

    def _ribbon_open_vtu_page(self) -> None:
        if hasattr(self, "_open_rail_page"):
            self._open_rail_page("vtu", drawer_open=True)

    def _ribbon_show_model(self) -> None:
        if hasattr(self, "set_mode"):
            self.set_mode(ViewerMode.MODEL)

    def _ribbon_show_deformed(self) -> None:
        if hasattr(self, "set_mode"):
            self.set_mode(ViewerMode.DEFORMED)

    def _ribbon_show_force_diagram(self) -> None:
        if hasattr(self, "set_mode"):
            self.set_mode(ViewerMode.FORCE_DIAGRAM)

    def _ribbon_show_contour(self) -> None:
        if not hasattr(self, "set_mode"):
            return
        if self._model is not None and self._model.results is not None:
            self.set_mode(ViewerMode.UTILIZATION)
        else:
            self._ribbon_open_style_page()

    def _ribbon_show_modal(self) -> None:
        if hasattr(self, "set_mode"):
            self.set_mode(ViewerMode.MODAL)

    def _ribbon_open_results_table(self) -> None:
        if hasattr(self, "doc_tabs") and hasattr(self.doc_tabs, "show_results_table_tab"):
            self.doc_tabs.show_results_table_tab()
        elif hasattr(self, "bottom_drawer") and hasattr(self.bottom_drawer, "show_results"):
            self.bottom_drawer.show_results()

    def _on_quick_theme_toggle(self) -> None:
        is_light = is_light_background(self._options.background_color)
        self.set_background_color("#11161f" if is_light else "#eef1f6")

    def toggle_copilot_panel(self, visible: bool | None = None) -> bool:
        """Show, hide, or toggle the right-hand AI Copilot panel cleanly."""
        panel = getattr(self, "copilot_panel", None)
        if panel is None:
            return False
        target = (not panel.isVisible()) if visible is None else bool(visible)
        panel.setVisible(target)

        if hasattr(self, "activity_rail") and hasattr(self.activity_rail, "copilot_btn"):
            with QSignalBlocker(self.activity_rail.copilot_btn):
                self.activity_rail.copilot_btn.setChecked(target)
        if hasattr(self, "action_toggle_copilot"):
            with QSignalBlocker(self.action_toggle_copilot):
                self.action_toggle_copilot.setChecked(target)

        if hasattr(self, "main_splitter") and self.main_splitter.count() >= 3:
            sizes = list(self.main_splitter.sizes())
            left_w = max(0, int(sizes[0]))
            inspector_w = int(sizes[3]) if len(sizes) > 3 else 0
            total_w = max(sum(sizes), self.width() - 52, 860)
            if target:
                panel_w = max(320, min(420, int(sizes[2]) if sizes[2] >= 260 else 360))
                center_w = max(380, total_w - left_w - inspector_w - panel_w)
                self.main_splitter.setSizes([left_w, center_w, panel_w, *sizes[3:]])
            else:
                center_w = max(480, total_w - left_w - inspector_w)
                self.main_splitter.setSizes([left_w, center_w, 0, *sizes[3:]])

        if target and getattr(self, "_copilot_controller", None) is not None:
            self._copilot_controller.get_context_snapshot()
        return target


__all__ = ["MenusToolbarMixin", "_ARCH_DISPLAY_TOGGLES"]
