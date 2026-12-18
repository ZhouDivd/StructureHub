"""Theme, background, legend overlay, DPI window fitting, and graphics preferences."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QCursor
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QColorDialog,
    QComboBox,
    QSlider,
    QWidget,
)

from structai.viewer.control_sync import _import_optional
from structai.viewer.state import (
    DisplayOptions,
    VisualStyle,
    is_light_background,
    resolve_background_color,
)
from structai.viewer.themes import _DARK_ENGINEERING_QSS, _LIGHT_ENGINEERING_QSS


class StyleActionsMixin:
    """Viewport legend overlays, background contrast switching, DPI sizing, and graphics prefs."""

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

    def _install_vtu_legend_overlay(self, container: QWidget) -> None:
        """Attach an independent legend overlay onto the dedicated Abaqus VTU canvas."""
        overlay_mod = _import_optional("structai.viewer.legend_overlay")
        if overlay_mod is None or not hasattr(overlay_mod, "create_legend_overlay"):
            return
        try:
            self._vtu_legend_overlay = overlay_mod.create_legend_overlay(container)
        except Exception:
            self._vtu_legend_overlay = None
            return
        container.installEventFilter(self)
        self._vtu_legend_overlay.reposition_in_host()

    def _reposition_overlays(self) -> None:
        hud = getattr(self, "viewport_hud", None)
        if hud is not None:
            hud.reposition_in_host()
        hud_bottom = (hud.y() + hud.height() + 8) if hud is not None else 56
        sel_chip = getattr(self, "hud_selection_chip", None)
        if sel_chip is not None and not sel_chip.isHidden():
            host = sel_chip.parentWidget()
            sel_chip.adjustSize()
            if host is not None:
                x = max(8, (host.width() - sel_chip.width()) // 2)
                sel_chip.move(x, max(44, hud_bottom - 2))
            sel_chip.raise_()
            hud_bottom = sel_chip.y() + sel_chip.height() + 6
        sel_bar = getattr(self, "selection_filter_bar", None)
        if sel_bar is not None:
            sel_bar.reposition_in_host(max(44, hud_bottom - 2))
            if not sel_bar.isHidden():
                hud_bottom = sel_bar.y() + sel_bar.height() + 8
        card = getattr(self, "floating_inspector", None)
        card_in_viewport = (
            card is not None
            and not card.isHidden()
            and card.parentWidget() is getattr(self, "_viewport_container", None)
        )
        if card_in_viewport:
            host = card.parentWidget()
            if host is not None:
                card.adjustSize()
                card.move(max(8, host.width() - card.width() - 12), max(48, hud_bottom))
                card.raise_()
        anim = getattr(self, "floating_anim_bar", None)
        if anim is not None and not anim.isHidden():
            anim.reposition_in_host()
        if self._legend_overlay is not None:
            if card_in_viewport:
                legend_top = card.y() + card.height() + 10
            else:
                legend_top = max(12, hud_bottom)
            if hasattr(self._legend_overlay, "set_top_offset"):
                self._legend_overlay.set_top_offset(legend_top)
            self._legend_overlay.reposition_in_host()
            if not self._legend_overlay.isHidden():
                self._legend_overlay.raise_()
        if self._modal_overlay is not None:
            if hasattr(self._modal_overlay, "set_top_offset"):
                self._modal_overlay.set_top_offset(max(14, hud_bottom))
            self._modal_overlay.reposition_in_host()
            if not self._modal_overlay.isHidden():
                self._modal_overlay.raise_()
        view_cube = getattr(self, "view_cube", None)
        if view_cube is not None and not view_cube.isHidden():
            view_cube.reposition_in_host()
            view_cube.raise_()
        vtu_ov = getattr(self, "_vtu_legend_overlay", None)
        if vtu_ov is not None:
            vtu_ov.reposition_in_host()
            if not vtu_ov.isHidden():
                vtu_ov.raise_()

    def _legend_theme(self) -> str:
        bg_hex = resolve_background_color(self._options.background_color)
        return "light" if is_light_background(bg_hex) else "dark"

    def _current_legend_spec(self) -> Any:
        """Legend spec for the currently focused canvas (or VTU if Tab 1 is active)."""
        legend_mod = _import_optional("structai.viewer.legend")
        if legend_mod is None:
            return None
        doc_tabs = getattr(self, "doc_tabs", None)
        in_vtu = (doc_tabs is None) or (doc_tabs.current_index() == 1)
        if in_vtu and self._vtu_active_path is not None and self._vtu_legend_spec is not None:
            return self._vtu_legend_spec
        if self._scene is None:
            return None
        return legend_mod.resolve_legend_spec(self._scene, self._options)

    def _update_legend_overlay(self) -> None:
        if self._legend_overlay is None:
            return
        legend_mod = _import_optional("structai.viewer.legend")
        spec = None
        if legend_mod is not None and self._scene is not None:
            spec = legend_mod.resolve_legend_spec(self._scene, self._options)
        self._legend_overlay.set_legend(spec, theme=self._legend_theme())
        self._reposition_overlays()

    def _update_vtu_legend_overlay(self) -> None:
        vtu_ov = getattr(self, "_vtu_legend_overlay", None)
        if vtu_ov is None:
            return
        spec = self._vtu_legend_spec if self._vtu_active_path is not None else None
        vtu_ov.set_legend(spec, theme=self._legend_theme())
        vtu_ov.reposition_in_host()

    def eventFilter(self, obj: Any, event: Any) -> bool:  # noqa: N802 - Qt naming
        vtu_frame = getattr(getattr(self, "doc_tabs", None), "vtu_canvas_frame", None)
        if (
            obj in (getattr(self, "_viewport_container", None), vtu_frame)
            and obj is not None
            and event.type() == QEvent.Type.Resize
        ):
            self._reposition_overlays()
            return super().eventFilter(obj, event)

        interactor_w = getattr(self.plotter, "interactor", None) if hasattr(self, "plotter") else None
        if not self._headless and interactor_w is not None and obj is interactor_w:
            etype = event.type()
            if etype == QEvent.Type.KeyPress and hasattr(self, "_handle_viewer_key_press"):
                if self._handle_viewer_key_press(event):
                    return True
            if etype == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
                dpr = float(obj.devicePixelRatioF()) if hasattr(obj, "devicePixelRatioF") else 1.0
                pos = event.position()
                evt = self._pick_at_display_pos(
                    pos.x() * dpr, (float(obj.height()) - pos.y()) * dpr, multi=False
                )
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

        target_w = max(800, min(1440, int(avail.width() * 0.92)))
        target_h = max(560, min(900, int(avail.height() * 0.90)))
        target_w = min(target_w, avail.width())
        target_h = min(target_h, avail.height())

        self.setMinimumSize(min(760, avail.width()), min(500, avail.height()))
        dock_w = 288
        show_insp = target_w >= 1240
        inspector_w = 296 if show_insp else 0
        if hasattr(self, "main_splitter"):
            center_w = max(420, target_w - dock_w - inspector_w - 52)
            if self.main_splitter.count() >= 4:
                self.main_splitter.setSizes([dock_w, center_w, 0, inspector_w])
            else:
                self.main_splitter.setSizes([dock_w, max(500, target_w - dock_w - 48)])
        if hasattr(self, "set_inspector_visible"):
            self.set_inspector_visible(show_insp)
        elif hasattr(self, "inspector_panel"):
            self.inspector_panel.setVisible(show_insp)

        x = avail.x() + max(0, (avail.width() - target_w) // 2)
        y = avail.y() + max(0, (avail.height() - target_h) // 2)
        self.setGeometry(x, y, target_w, target_h)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._reposition_overlays()
        if self._headless or not hasattr(self, "inspector_panel"):
            return
        narrow = self.width() < 1240
        was_narrow = bool(getattr(self, "_inspector_narrow_layout", False))
        if narrow and not was_narrow and self.inspector_panel.isVisible():
            self._inspector_auto_hidden = True
            if hasattr(self, "set_inspector_visible"):
                self.set_inspector_visible(False)
            else:
                self.inspector_panel.hide()
        elif not narrow and was_narrow and getattr(self, "_inspector_auto_hidden", False):
            self._inspector_auto_hidden = False
            if hasattr(self, "set_inspector_visible"):
                self.set_inspector_visible(True)
            else:
                self.inspector_panel.show()
        self._inspector_narrow_layout = narrow

    def _apply_bg_theme(self, color: str) -> None:
        bg_hex = resolve_background_color(color)
        light = is_light_background(bg_hex)
        self.setStyleSheet(_LIGHT_ENGINEERING_QSS if light else _DARK_ENGINEERING_QSS)
        if hasattr(self, "header_bar"):
            self.header_bar.apply_icon_theme(light)
        if hasattr(self, "activity_rail"):
            self.activity_rail.apply_icon_theme(light)
        if hasattr(self, "ribbon_bar"):
            self.ribbon_bar.apply_icon_theme(light)
        for attr in ("inspector_panel", "bottom_drawer", "model_tree_panel"):
            widget = getattr(self, attr, None)
            if widget is not None and hasattr(widget, "apply_icon_theme"):
                widget.apply_icon_theme(light)
        if hasattr(self, "_refresh_menu_icons"):
            self._refresh_menu_icons(light)
        if hasattr(self, "copilot_panel"):
            self.copilot_panel.apply_theme(light)
        wb = getattr(self, "workbench_panel", None)
        if wb is not None and hasattr(wb, "apply_theme"):
            wb.apply_theme(light)
        results = getattr(self, "results_table_panel", None)
        if results is not None and hasattr(results, "apply_theme"):
            results.apply_theme(light)
        doc_tabs = getattr(self, "doc_tabs", None)
        l2d = getattr(doc_tabs, "layout2d_widget", None) if doc_tabs is not None else None
        if l2d is not None and hasattr(l2d, "apply_theme"):
            l2d.apply_theme(light)
        if self._headless and hasattr(self, "viewport_placeholder"):
            vp_text = "#475569" if light else "#64748b"
            self.viewport_placeholder.setStyleSheet(
                f"background-color: {bg_hex}; color: {vp_text}; font-size: 13px;"
            )
            doc_tabs = getattr(self, "doc_tabs", None)
            if doc_tabs is not None and hasattr(doc_tabs, "vtu_placeholder"):
                doc_tabs.vtu_placeholder.setStyleSheet(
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

        if "show_orientation_widget" in values:
            show_vc = bool(values.get("show_orientation_widget", True))
            self._options.show_orientation_widget = show_vc
            if hasattr(self, "view_cube"):
                self.view_cube.setVisible(show_vc)
                if show_vc:
                    self.view_cube.reposition_in_host()
        if self._vtu_active_path is None:
            self.refresh_scene()
        self.log_message(
            f"已应用图形首选项 (字号 {self._options.label_font_size}pt, "
            f"字体 {self._options.label_font_family}, 导出 {self._options.export_scale}x)."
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

    def _on_visual_style_combo_changed(self) -> None:
        if self._updating_controls:
            return
        combo = getattr(self, "visual_style_combo", None)
        if combo is None:
            return
        raw = str(combo.currentData() or "")
        if raw and hasattr(self, "set_visual_style"):
            try:
                self.set_visual_style(VisualStyle(raw))
            except ValueError:
                pass


__all__ = ["StyleActionsMixin"]
