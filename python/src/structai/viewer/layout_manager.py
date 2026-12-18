"""Workspace perspective switching, QSettings layout persistence, and contextual HUD visibility."""

from __future__ import annotations

from enum import Enum

from PySide6.QtCore import QByteArray, QSettings, QSignalBlocker

from structai.viewer.state import ViewerMode


class WorkspacePreset(str, Enum):
    MODELING = "modeling"
    ANALYSIS = "analysis"
    DETAIL = "detail"
    VIEWPORT_ONLY = "viewport"


WORKSPACE_LABELS: tuple[tuple[WorkspacePreset, str], ...] = (
    (WorkspacePreset.MODELING, "建模 / Modeling"),
    (WorkspacePreset.ANALYSIS, "分析 / Analysis"),
    (WorkspacePreset.DETAIL, "节点 / Joint VTU"),
    (WorkspacePreset.VIEWPORT_ONLY, "纯净 3D / Clean"),
)

_WORKSPACE_TO_HEADER_KEY: dict[WorkspacePreset, str] = {
    WorkspacePreset.MODELING: "modeling",
    WorkspacePreset.ANALYSIS: "analysis",
    WorkspacePreset.DETAIL: "detail",
}


class LayoutActionsMixin:
    """Manages workspace perspectives, QSettings layout state, and mode-aware HUD controls."""

    def set_workspace(self, preset: WorkspacePreset | str) -> None:
        """Apply a predefined B+C rail/drawer/tab workspace arrangement."""
        target = WorkspacePreset(preset)
        self._active_workspace = target

        side_drawer = getattr(self, "side_drawer", getattr(self, "filter_dock", None))
        bottom_drawer = getattr(self, "bottom_drawer", None)
        floating_inspector = getattr(self, "floating_inspector", None)
        doc_tabs = getattr(self, "doc_tabs", None)

        if target == WorkspacePreset.VIEWPORT_ONLY:
            if hasattr(self, "activity_rail") and side_drawer is not None:
                self._open_rail_page(self.activity_rail.active_page(), drawer_open=False)
            elif side_drawer is not None:
                side_drawer.hide()
            if bottom_drawer is not None:
                bottom_drawer.set_expanded(False)
                bottom_drawer.hide()
            if floating_inspector is not None:
                floating_inspector.hide_card()
            if hasattr(self, "set_inspector_visible"):
                self.set_inspector_visible(False)
            elif hasattr(self, "inspector_panel"):
                self.inspector_panel.hide()
            if hasattr(self, "inspector_collapsed_handle"):
                self.inspector_collapsed_handle.hide()
            if hasattr(self, "side_collapsed_handle"):
                self.side_collapsed_handle.hide()
        else:
            if bottom_drawer is not None:
                bottom_drawer.show()
            show_insp = self._headless or self.width() >= 1240
            if hasattr(self, "set_inspector_visible"):
                self.set_inspector_visible(show_insp)
            elif hasattr(self, "inspector_panel") and show_insp:
                self.inspector_panel.show()
            if target == WorkspacePreset.MODELING:
                if hasattr(self, "_open_rail_page"):
                    self._open_rail_page("edit", drawer_open=True)
                if doc_tabs is not None:
                    doc_tabs.show_global_tab()
            elif target == WorkspacePreset.ANALYSIS:
                if hasattr(self, "_open_rail_page"):
                    self._open_rail_page("pipeline", drawer_open=True)
                if doc_tabs is not None:
                    doc_tabs.show_global_tab()
            elif target == WorkspacePreset.DETAIL:
                if hasattr(self, "_open_rail_page"):
                    self._open_rail_page("vtu", drawer_open=True)
                if doc_tabs is not None and getattr(self, "_vtu_active_path", None) is not None:
                    doc_tabs.show_vtu_tab()

        self._sync_workspace_controls()

    def _sync_workspace_controls(self) -> None:
        target = getattr(self, "_active_workspace", WorkspacePreset.ANALYSIS)
        was_updating = getattr(self, "_updating_controls", False)
        self._updating_controls = True
        try:
            if hasattr(self, "workspace_combo"):
                idx = self.workspace_combo.findData(target.value)
                if idx >= 0:
                    self.workspace_combo.setCurrentIndex(idx)
            if hasattr(self, "header_bar"):
                hdr_key = _WORKSPACE_TO_HEADER_KEY.get(target)
                if hdr_key:
                    self.header_bar.set_active_workflow(hdr_key)
                    if hasattr(self, "ribbon_bar"):
                        self.ribbon_bar.set_active_workflow(hdr_key)
            for ws_enum, act in getattr(self, "workspace_actions", {}).items():
                act.setChecked(ws_enum == target)
            if hasattr(self, "action_toggle_copilot") and hasattr(self, "copilot_panel"):
                with QSignalBlocker(self.action_toggle_copilot):
                    self.action_toggle_copilot.setChecked(self.copilot_panel.isVisible())
            if (
                hasattr(self, "header_bar")
                and hasattr(self.header_bar, "inspector_toggle_btn")
                and hasattr(self, "inspector_panel")
            ):
                with QSignalBlocker(self.header_bar.inspector_toggle_btn):
                    self.header_bar.inspector_toggle_btn.setChecked(
                        not self.inspector_panel.isHidden()
                    )
        finally:
            self._updating_controls = was_updating

    def _on_workspace_combo_changed(self) -> None:
        if self._updating_controls:
            return
        raw = str(self.workspace_combo.currentData() or "")
        if raw:
            try:
                self.set_workspace(WorkspacePreset(raw))
            except ValueError:
                pass

    def _update_context_strip_visibility(self) -> None:
        """Show/hide mode-specific controls on the floating HUD pill and animation bar."""
        mode = self._options.mode
        show_color_by = mode == ViewerMode.MODEL
        show_comp = mode == ViewerMode.FORCE_DIAGRAM
        show_scale = mode in (ViewerMode.DEFORMED, ViewerMode.MODAL, ViewerMode.FORCE_DIAGRAM)
        show_modal = mode == ViewerMode.MODAL

        if hasattr(self, "color_by_combo"):
            self.color_by_combo.setVisible(show_color_by)

        for w_name in ("component_label", "component_combo"):
            w = getattr(self, w_name, None)
            if w is not None:
                w.setVisible(show_comp)

        for w_name in ("scale_label", "auto_scale_check", "scale_spin"):
            w = getattr(self, w_name, None)
            if w is not None:
                w.setVisible(show_scale)

        for w_name in ("modal_label", "mode_spin"):
            w = getattr(self, w_name, None)
            if w is not None:
                w.setVisible(show_modal)

        if hasattr(self, "_reposition_overlays"):
            self._reposition_overlays()

    def save_layout_state(self) -> None:
        """Persist window geometry, rail/drawer state, and active workspace."""
        if getattr(self, "_headless", False):
            return
        settings = QSettings("StructAI", "VTKWorkbench")
        settings.setValue("layout_v2/geometry", self.saveGeometry())
        settings.setValue(
            "layout_v2/workspace",
            getattr(self, "_active_workspace", WorkspacePreset.ANALYSIS).value,
        )
        if hasattr(self, "activity_rail"):
            settings.setValue("layout_v2/rail_page", self.activity_rail.active_page())
            settings.setValue("layout_v2/drawer_open", self.activity_rail.is_drawer_open())
        if hasattr(self, "main_splitter"):
            settings.setValue("layout_v2/splitter_sizes", self.main_splitter.sizes())
        if hasattr(self, "inspector_panel"):
            settings.setValue("layout_v2/inspector_open", self.inspector_panel.isVisible())
        if hasattr(self, "ribbon_bar") and hasattr(self.ribbon_bar, "is_collapsed"):
            settings.setValue("layout_v2/ribbon_collapsed", self.ribbon_bar.is_collapsed())

    def restore_layout_state(self) -> bool:
        """Restore previously saved B+C layout state; returns True when restored."""
        if getattr(self, "_headless", False):
            return False
        settings = QSettings("StructAI", "VTKWorkbench")
        geom = settings.value("layout_v2/geometry")
        ws_raw = settings.value("layout_v2/workspace", WorkspacePreset.ANALYSIS.value)
        if not isinstance(geom, QByteArray) or geom.isEmpty():
            return False
        restored_geom = self.restoreGeometry(geom)
        try:
            self._active_workspace = WorkspacePreset(str(ws_raw))
        except ValueError:
            self._active_workspace = WorkspacePreset.ANALYSIS
        rail_page = str(settings.value("layout_v2/rail_page", "pipeline") or "pipeline")
        drawer_open_raw = settings.value("layout_v2/drawer_open", True)
        drawer_open = str(drawer_open_raw).lower() not in ("false", "0")
        if hasattr(self, "_open_rail_page"):
            self._open_rail_page(rail_page, drawer_open=drawer_open)
        sizes = settings.value("layout_v2/splitter_sizes")
        if hasattr(self, "main_splitter") and isinstance(sizes, (list, tuple)) and len(sizes) in (2, 3, 4):
            try:
                parsed = [int(s) for s in sizes]
                count = self.main_splitter.count()
                if len(parsed) == 2 and count >= 3:
                    parsed.append(0)
                if len(parsed) == 3 and count >= 4:
                    parsed.append(296)
                self.main_splitter.setSizes(parsed[:count])
            except (TypeError, ValueError):
                pass
        if hasattr(self, "inspector_panel"):
            inspector_raw = settings.value("layout_v2/inspector_open", True)
            vis = str(inspector_raw).lower() not in ("false", "0")
            if hasattr(self, "set_inspector_visible"):
                self.set_inspector_visible(vis)
            else:
                self.inspector_panel.setVisible(vis)
        if hasattr(self, "ribbon_bar") and hasattr(self.ribbon_bar, "set_collapsed"):
            collapsed_raw = settings.value("layout_v2/ribbon_collapsed", False)
            self.ribbon_bar.set_collapsed(str(collapsed_raw).lower() in ("true", "1"))
        self._sync_workspace_controls()
        return bool(restored_geom)

    def reset_layout(self) -> None:
        """Clear saved v2 layout state and restore default B+C proportions."""
        if not getattr(self, "_headless", False):
            settings = QSettings("StructAI", "VTKWorkbench")
            for key in (
                "layout_v2/geometry",
                "layout_v2/workspace",
                "layout_v2/rail_page",
                "layout_v2/drawer_open",
                "layout_v2/splitter_sizes",
                "layout_v2/inspector_open",
                "layout_v2/ribbon_collapsed",
            ):
                settings.remove(key)
        bottom_drawer = getattr(self, "bottom_drawer", None)
        if bottom_drawer is not None:
            bottom_drawer.show()
            bottom_drawer.set_expanded(False)
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.set_global_vtu_split(False)
            self.doc_tabs.show_global_tab()
        self.set_workspace(WorkspacePreset.ANALYSIS)
        self._fit_window_to_screen()
        if hasattr(self, "main_splitter"):
            if self.main_splitter.count() >= 4:
                inspector_w = 296 if (self._headless or self.width() >= 1240) else 0
                self.main_splitter.setSizes(
                    [288, max(420, self.width() - 636 - inspector_w), 0, inspector_w]
                )
            else:
                self.main_splitter.setSizes([288, max(500, self.width() - 340)])
        show_insp = self._headless or self.width() >= 1240
        if hasattr(self, "set_inspector_visible"):
            self.set_inspector_visible(show_insp)
        elif hasattr(self, "inspector_panel"):
            self.inspector_panel.setVisible(show_insp)
        if hasattr(self, "ribbon_bar") and hasattr(self.ribbon_bar, "set_collapsed"):
            self.ribbon_bar.set_collapsed(False)
        self.log_message("已重置默认工作区布局 / Layout reset to default.")


__all__ = ["WORKSPACE_LABELS", "LayoutActionsMixin", "WorkspacePreset"]
