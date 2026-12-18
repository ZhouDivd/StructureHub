"""Camera presets, split viewport layouts, and plan/elevation/clip cuts."""

from __future__ import annotations

from structai.viewer.state import (
    CameraPreset,
    SceneBuildResult,
    ViewerFilter,
    compute_model_bounds,
)


class CameraViewsMixin:
    """Viewport layout switching, story plan/elevation cuts, 3D reset, and clip box."""

    def set_viewport_layout(self, kind: str) -> None:
        """Switch viewport between ``1x1``, ``1x2``, and ``2x2`` split layouts."""
        resolved = kind if kind in ("1x1", "1x2", "2x2") else "1x1"
        if hasattr(self, "split_combo"):
            was_updating = self._updating_controls
            self._updating_controls = True
            try:
                idx = self.split_combo.findData(resolved)
                if idx >= 0:
                    self.split_combo.setCurrentIndex(idx)
            finally:
                self._updating_controls = was_updating

        if resolved == "1x1":
            self.multi_viewport.set_layout_kind("1x1", self._model, self._options, self._filter)
            self.viewport_stack.setCurrentIndex(0)
            if self._model is not None:
                self.refresh_scene(reset_camera=False)
        else:
            self.stop_animation(refresh=False)
            self.multi_viewport.set_layout_kind(resolved, self._model, self._options, self._filter)
            self.viewport_stack.setCurrentIndex(1)
        self.log_message(f"Switched viewport layout to {resolved}.")

    def set_plan_view(self, story_name: str, z_elev: float, tol: float = 0.5) -> None:
        """One-click story Plan (XY) view with Z-slab clip and parallel projection."""
        if self._model is None:
            return
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_global_tab()
        if hasattr(self, "viewport_stack") and self.viewport_stack.currentIndex() != 0:
            self.set_viewport_layout("1x1")
        xmin, xmax, ymin, ymax, _zmin, _zmax = compute_model_bounds(self._model)
        pad = 1.0
        self._filter.clip_box = (
            xmin - pad,
            xmax + pad,
            ymin - pad,
            ymax + pad,
            float(z_elev) - float(tol),
            float(z_elev) + float(tol),
        )
        self._options.camera_preset = CameraPreset.TOP
        self.refresh_scene(reset_camera=True)
        try:
            self.plotter.enable_parallel_projection()
            self.plotter.render()
        except Exception:
            pass
        self._active_story_name = story_name
        if hasattr(self, "viewport_hud"):
            self.viewport_hud.set_active_story(story_name)
            self.viewport_hud.set_active_elevation(None)
        if hasattr(self, "pipeline_panel"):
            self.pipeline_panel.set_slice_status(f"{story_name} 平面")
        self.log_message(f"Plan view: {story_name} (Z={z_elev:.2f} ± {tol:.2f} m).")

    def set_elevation_view(self, axis_dir: str, coord: float, tol: float = 0.5) -> None:
        """One-click grid-axis Elevation (XZ or YZ) view with parallel projection."""
        if self._model is None:
            return
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_global_tab()
        if hasattr(self, "viewport_stack") and self.viewport_stack.currentIndex() != 0:
            self.set_viewport_layout("1x1")
        xmin, xmax, ymin, ymax, zmin, zmax = compute_model_bounds(self._model)
        pad = 1.0
        axis = axis_dir.strip().upper()
        if axis == "X":
            self._filter.clip_box = (
                float(coord) - float(tol),
                float(coord) + float(tol),
                ymin - pad,
                ymax + pad,
                zmin - pad,
                zmax + pad,
            )
            self._options.camera_preset = CameraPreset.RIGHT
        else:
            self._filter.clip_box = (
                xmin - pad,
                xmax + pad,
                float(coord) - float(tol),
                float(coord) + float(tol),
                zmin - pad,
                zmax + pad,
            )
            self._options.camera_preset = CameraPreset.FRONT
        self.refresh_scene(reset_camera=True)
        try:
            self.plotter.enable_parallel_projection()
            self.plotter.render()
        except Exception:
            pass
        self._active_story_name = None
        if hasattr(self, "viewport_hud"):
            self.viewport_hud.set_active_story(None)
            self.viewport_hud.set_active_elevation((axis, float(coord)))
        if hasattr(self, "pipeline_panel"):
            self.pipeline_panel.set_slice_status(f"{axis}={coord:.1f}m 立面")
        self.log_message(f"Elevation view: {axis}={coord:.2f} ± {tol:.2f} m.")

    def reset_3d_view(self) -> None:
        """Exit plan/elevation/isolation/clip filters back to full 3D perspective ISO view."""
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_global_tab()
        if hasattr(self, "viewport_stack") and self.viewport_stack.currentIndex() != 0:
            self.set_viewport_layout("1x1")
        if hasattr(self, "workbench_panel"):
            was_updating = self._updating_controls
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
                self._updating_controls = was_updating

        self._filter = ViewerFilter()
        if hasattr(self, "_sync_filter_widgets"):
            self._sync_filter_widgets()
        if hasattr(self, "model_tree_panel"):
            self.model_tree_panel.sync_from_model(self._model, set(), set())

        self._options.camera_preset = CameraPreset.ISO
        try:
            self.plotter.disable_parallel_projection()
        except Exception:
            pass
        self.refresh_scene(reset_camera=True)
        self._active_story_name = None
        if hasattr(self, "viewport_hud"):
            self.viewport_hud.set_active_story(None)
            self.viewport_hud.set_active_elevation(None)
        if hasattr(self, "pipeline_panel"):
            self.pipeline_panel.set_slice_status("全模型 3D")
        self.log_message("Restored full 3D ISO view.")

    def set_clip_box(
        self,
        clip_box: tuple[float, float, float, float, float, float] | None,
    ) -> SceneBuildResult | None:
        """Set or clear the 3D clipping bounding box (in meters) and rebuild scene."""
        self._filter = self._filter.model_copy(update={"clip_box": clip_box})
        return self.refresh_scene(reset_camera=False)
