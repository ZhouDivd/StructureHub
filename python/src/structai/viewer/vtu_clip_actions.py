"""Abaqus VTU submodel loading, View Cut, and 3D clipping box actions."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from structai.viewer.state import compute_model_bounds, resolve_background_color
from structai.viewer.themes import _VTU_SCALAR_LABELS


class VtuClipActionsMixin:
    """Mixin providing independent Abaqus VTU submodel rendering, View Cut, and 3D clip controls."""

    def _apply_vtu_plotter_background(self, color: str) -> None:
        vtu_plotter = getattr(self, "vtu_plotter", None)
        if vtu_plotter is None:
            return
        bg_hex = resolve_background_color(color)
        from structai.viewer.control_sync import _import_optional

        render_mod = _import_optional("structai.viewer.render")
        if render_mod is not None and hasattr(render_mod, "apply_viewport_background"):
            render_mod.apply_viewport_background(
                vtu_plotter,
                bg_hex,
                gradient=bool(getattr(self._options, "gradient_background", True)),
            )
            return
        vtu_plotter.set_background(bg_hex)

    def load_vtu_file(
        self,
        vtu_path: str | Path,
        scalar: str = "Mises_MPa",
        *,
        reset_camera: bool = True,
        switch_tab: bool = True,
    ) -> bool:
        """Render an Abaqus ``.vtu`` submodel mesh into the dedicated VTU canvas."""
        self._vtu_ctrl.load(vtu_path)
        self._sync_vtu_cut_state_from_ui()
        target_plotter = getattr(self, "vtu_plotter", self.plotter)
        chosen_scalar = self._vtu_ctrl.render_into_plotter(
            target_plotter,
            scalar=scalar,
            options=self._options,
            apply_bg_fn=self._apply_vtu_plotter_background,
            reset_camera=reset_camera,
        )
        self._vtu_active_path = self._vtu_ctrl.active_path
        self._vtu_last_range = self._vtu_ctrl.last_range
        self._vtu_legend_spec = self._vtu_ctrl.legend_spec

        try:
            target_plotter.add_axes()
        except Exception:
            pass

        self._add_recent_file(self._vtu_active_path)
        self.workbench_panel.exit_vtu_btn.setEnabled(True)
        self.workbench_panel.vtu_export_cuts_btn.setEnabled(True)

        if hasattr(self, "doc_tabs"):
            self.doc_tabs.set_vtu_loaded(self._vtu_active_path.name)
            was_updating = self._updating_controls
            self._updating_controls = True
            try:
                idx = self.doc_tabs.vtu_scalar_combo.findData(chosen_scalar or scalar)
                if idx >= 0:
                    self.doc_tabs.vtu_scalar_combo.setCurrentIndex(idx)
                self.doc_tabs.vtu_cut_quick_check.setChecked(bool(self._vtu_ctrl.cut_state.enabled))
            finally:
                self._updating_controls = was_updating
            if switch_tab and not self.doc_tabs.is_split_active():
                self.doc_tabs.show_vtu_tab()

        if hasattr(self, "pipeline_panel"):
            self.pipeline_panel.set_vtu_status(self._vtu_active_path.name)

        self._update_vtu_cut_label()
        self._update_anim_bar_state()
        if hasattr(self, "_update_vtu_legend_overlay"):
            self._update_vtu_legend_overlay()
        else:
            self._update_legend_overlay()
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
        if hasattr(self, "doc_tabs") and not self._updating_controls:
            was_updating = self._updating_controls
            self._updating_controls = True
            try:
                self.doc_tabs.vtu_cut_quick_check.setChecked(st.enabled)
            finally:
                self._updating_controls = was_updating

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
        self._leave_vtu_view_for_global_scene()
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.set_global_vtu_split(False)
            self.doc_tabs.show_global_tab()
        self._update_anim_bar_state()
        if self._model is not None:
            self.refresh_scene(reset_camera=False)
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
        if self._updating_controls:
            return
        if self._vtu_active_path is not None and self._vtu_active_path.is_file():
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(self._vtu_active_path, scalar=scalar, reset_camera=False, switch_tab=False)

    def _on_vtu_cut_changed(self) -> None:
        self._update_vtu_cut_label()
        if self._updating_controls:
            return
        if self._vtu_active_path is not None and self._vtu_active_path.is_file():
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(self._vtu_active_path, scalar=scalar, reset_camera=False, switch_tab=False)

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
        in_vtu_tab = hasattr(self, "doc_tabs") and self.doc_tabs.current_index() == 1
        if in_vtu_tab and self._vtu_active_path is not None and self._vtu_ctrl.raw_mesh is not None:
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
            self.load_vtu_file(self._vtu_active_path, scalar=scalar, reset_camera=False, switch_tab=False)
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
            if hasattr(self, "doc_tabs") and self.doc_tabs.current_index() == 1:
                scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
                self.load_vtu_file(self._vtu_active_path, scalar=scalar, reset_camera=False, switch_tab=False)
                return

        self.set_clip_box(None)


__all__ = ["VtuClipActionsMixin", "_VTU_SCALAR_LABELS"]
