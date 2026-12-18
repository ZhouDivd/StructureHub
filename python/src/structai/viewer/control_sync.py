"""Control synchronization, summary/status updates, and filter/model-tree slots."""

from __future__ import annotations

import inspect
import math
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QListWidgetItem

from structai.usm import UsmModel, UsmResults
from structai.viewer.state import (
    GOVERNING_CASE_KEY,
    ColorBy,
    ForceComponent,
    SceneBuildResult,
    ViewerFilter,
    ViewerMode,
    VisualStyle,
    available_cases,
    extract_grid_axes,
    extract_member_groups,
    extract_story_elevations,
    resolve_default_case,
)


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
    return extract_story_elevations(model)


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


class ControlSyncMixin:
    """Synchronizes viewer widgets, filters, summary card, status bar, and control slots."""

    def _populate_model_controls(self, cases: list[str]) -> None:
        self._updating_controls = True
        try:
            self.case_combo.clear()
            if cases:
                self.case_combo.addItem("最不利组合包络 / Governing", GOVERNING_CASE_KEY)
            for case in cases:
                self.case_combo.addItem(case, case)

            has_stories = bool(self._story_elevations)
            self._story_list_mode = "story" if has_stories else "group"
            if hasattr(self, "story_group"):
                self.story_group.setTitle("楼层过滤" if has_stories else "空间分组过滤")
            if hasattr(self, "color_by_combo"):
                story_cb_idx = self.color_by_combo.findData(ColorBy.STORY.value)
                if story_cb_idx >= 0:
                    self.color_by_combo.setItemText(story_cb_idx, "楼层" if has_stories else "分组")
            if hasattr(self, "floating_inspector") and hasattr(self.floating_inspector, "set_story_mode"):
                self.floating_inspector.set_story_mode(has_stories)

            self.story_list.clear()
            if has_stories:
                for story_name, elev in self._story_elevations:
                    item = QListWidgetItem(f"{story_name} ({elev:.2f} m)")
                    item.setData(Qt.ItemDataRole.UserRole, story_name)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked)
                    self.story_list.addItem(item)
            elif self._model is not None:
                for grp_name in extract_member_groups(self._model):
                    item = QListWidgetItem(grp_name)
                    item.setData(Qt.ItemDataRole.UserRole, grp_name)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked)
                    self.story_list.addItem(item)

            self.section_combo.clear()
            self.section_combo.addItem("全部截面 / All", "")
            if self._model is not None:
                for sec in self._model.sections:
                    self.section_combo.addItem(f"{sec.id} ({sec.shape})", sec.id)
            if hasattr(self, "viewport_hud"):
                if self._model is not None:
                    xs, ys = extract_grid_axes(self._model)
                    self.viewport_hud.sync_story_elevation_choices(self._story_elevations, xs, ys)
                    self.viewport_hud.set_active_story(getattr(self, "_active_story_name", None))
                else:
                    self.viewport_hud.sync_story_elevation_choices([], [], [])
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

            if hasattr(self, "visual_style_combo"):
                vs_opt = getattr(self._options, "visual_style", VisualStyle.SHADED)
                vs_val = (
                    vs_opt.value
                    if isinstance(vs_opt, VisualStyle)
                    else str(vs_opt or VisualStyle.SHADED.value)
                )
                vs_idx = self.visual_style_combo.findData(vs_val)
                if vs_idx >= 0:
                    self.visual_style_combo.setCurrentIndex(vs_idx)
                self.visual_style_combo.setVisible(self._options.mode == ViewerMode.MODEL)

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

        if hasattr(self, "_update_context_strip_visibility"):
            self._update_context_strip_visibility()

    def _sync_filter_widgets(self) -> None:
        self._updating_controls = True
        try:
            is_group_mode = getattr(self, "_story_list_mode", "story") == "group"
            active_values = self._filter.groups if is_group_mode else self._filter.stories
            active_set = {s.lower() for s in active_values}
            for i in range(self.story_list.count()):
                item = self.story_list.item(i)
                name = str(item.data(Qt.ItemDataRole.UserRole) or "")
                checked = not active_set or name.lower() in active_set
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
            if hasattr(self, "inspector_panel"):
                self.inspector_panel.sync_from_model(None)
            if hasattr(self, "status_selection_label"):
                self.status_selection_label.setText("未选择")
            if hasattr(self, "side_footer_label"):
                self.side_footer_label.setText("节点 0 · 杆件 0 · 截面 0 · 组合 0")
            if hasattr(self, "status_solve_label"):
                self.status_solve_label.setText("未求解")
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
        cases = _safe_available_cases(self._model)
        self.summary_labels["cases"].setText(str(len(cases)))
        if hasattr(self, "side_footer_label"):
            self.side_footer_label.setText(
                f"节点 {total_nodes} · 杆件 {total_members} · "
                f"截面 {len(self._model.sections)} · 组合 {len(cases)}"
            )
        if hasattr(self, "status_solve_label"):
            res = self._model.results
            solved = bool(
                res is not None
                and (res.node_displacements or res.member_forces or res.modal)
            )
            self.status_solve_label.setText("已求解" if solved else "未求解")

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
        if hasattr(self, "pipeline_panel"):
            vtu_name = self._vtu_active_path.name if self._vtu_active_path is not None else ""
            self.pipeline_panel.sync_from_model(self._model, vtu_name=vtu_name)
        if hasattr(self, "inspector_panel"):
            self.inspector_panel.sync_from_model(
                self._model, scene, getattr(self, "_last_code_report", None)
            )

    def _update_status_bar(self, scene: SceneBuildResult | None) -> None:
        if hasattr(self, "status_view_label"):
            kind = getattr(getattr(self, "multi_viewport", None), "layout_kind", "1x1")
            labels = {"1x1": "单视口", "1x2": "双视口", "2x2": "四视口"}
            self.status_view_label.setText(labels.get(kind, kind))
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

    def _on_tree_hidden_areas_changed(self, hidden_area_ids: list[str]) -> None:
        self._filter.hidden_area_ids = list(hidden_area_ids)
        self._filter.area_ids = []
        self.refresh_scene(reset_camera=False)

    def _on_tree_isolate_requested(self, member_ids: list[str]) -> None:
        if not member_ids:
            return
        self._filter.member_ids = list(member_ids)
        self._filter.area_ids = ["__NONE__"]
        self._filter.hidden_member_ids = []
        self.refresh_scene(reset_camera=True)
        self.log_message(f"Isolated {len(member_ids)} members from model tree.")

    def _on_tree_isolate_objects_requested(
        self,
        member_ids: list[str],
        area_ids: list[str],
    ) -> None:
        if not member_ids and not area_ids:
            return
        self._filter.member_ids = list(member_ids) if member_ids else ["__NONE__"]
        self._filter.area_ids = list(area_ids) if area_ids else ["__NONE__"]
        if member_ids:
            self._filter.hidden_member_ids = []
        if area_ids:
            self._filter.hidden_area_ids = []
        self.refresh_scene(reset_camera=True)
        self.log_message(
            f"Isolated {len(member_ids)} member(s), {len(area_ids)} area(s) from model tree."
        )

    def _on_tree_select_requested(self, member_ids: list[str]) -> None:
        if not member_ids:
            return
        self.set_selection([("member", mid) for mid in member_ids], append=False)
        self.log_message(f"Selected {len(member_ids)} members from model tree.")

    def _on_tree_select_objects_requested(
        self,
        member_ids: list[str],
        area_ids: list[str],
    ) -> None:
        if not member_ids and not area_ids:
            return
        items = [("member", mid) for mid in member_ids] + [("area", aid) for aid in area_ids]
        self.set_selection(items, append=False)
        self.log_message(
            f"Selected {len(member_ids)} member(s), {len(area_ids)} area(s) from model tree."
        )

    def _on_results_table_member_selected(self, member_id: str) -> None:
        if not member_id or self._model is None:
            return
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_global_tab()
        if hasattr(self, "viewport_stack") and self.viewport_stack.currentIndex() != 0:
            self.set_viewport_layout("1x1")
        self.focus_object("member", member_id)

    def _on_results_table_members_selected(self, member_ids: list[str]) -> None:
        if not member_ids or self._model is None or len(member_ids) <= 1:
            return
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_global_tab()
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

    def _refresh_active_view(self, *, preserve_camera: bool = True) -> None:
        vtu_path = getattr(self, "_vtu_active_path", None)
        doc_tabs = getattr(self, "doc_tabs", None)
        in_vtu_tab = doc_tabs is None or doc_tabs.current_index() == 1
        if in_vtu_tab and vtu_path is not None and Path(vtu_path).is_file():
            scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
            self.load_vtu_file(vtu_path, scalar=scalar, reset_camera=not preserve_camera, switch_tab=False)
            return
        if self._model is not None:
            self.refresh_scene(reset_camera=not preserve_camera)
            if (
                doc_tabs is not None
                and doc_tabs.is_split_active()
                and vtu_path is not None
                and Path(vtu_path).is_file()
            ):
                scalar = str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
                self.load_vtu_file(vtu_path, scalar=scalar, reset_camera=False, switch_tab=False)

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

    def _on_filter_widget_changed(self) -> None:
        if self._updating_controls:
            return
        checked_items: list[str] = []
        total_items = self.story_list.count()
        for i in range(total_items):
            item = self.story_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                checked_items.append(str(item.data(Qt.ItemDataRole.UserRole) or ""))

        if total_items == 0 or len(checked_items) == total_items:
            selected_values: list[str] = []
        elif checked_items:
            selected_values = checked_items
        else:
            selected_values = ["__NONE__"]

        if getattr(self, "_story_list_mode", "story") == "group":
            stories = []
            groups = selected_values
        else:
            stories = selected_values
            groups = []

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
                "groups": groups,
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
        self._active_story_name = None
        if hasattr(self, "viewport_hud"):
            self.viewport_hud.set_active_story(None)
        if hasattr(self, "model_tree_panel"):
            self.model_tree_panel.sync_from_model(self._model, set(), set())

    def _sync_selection_filter_bar(self) -> None:
        bar = getattr(self, "selection_filter_bar", None)
        if bar is None or not hasattr(self, "get_selection_breakdown"):
            return
        bar.update_breakdown(self.get_selection_breakdown())
        if hasattr(self, "_reposition_overlays"):
            self._reposition_overlays()

    def _on_hud_story_quick_selected(self, payload: object) -> None:
        if getattr(self, "_updating_controls", False):
            return
        if payload is None:
            self.reset_3d_view()
            return
        if isinstance(payload, tuple) and len(payload) == 2:
            story_name, elev_z = payload
            self.set_plan_view(str(story_name), float(elev_z))

    def _on_hud_elevation_quick_selected(self, axis_type: str, coord: float) -> None:
        if getattr(self, "_updating_controls", False):
            return
        self.set_elevation_view(str(axis_type), float(coord))

    def _on_selection_filter_role(self, role_key: str, _additive: bool) -> None:
        if not hasattr(self, "filter_selection"):
            return
        filtered = self.filter_selection(roles={str(role_key)})
        self.log_message(f"选区已过滤为 `{role_key}` 类型（保留 {len(filtered)} 个）。")

    def _on_selection_filter_section(self, section_id: str) -> None:
        if not section_id or not hasattr(self, "filter_selection"):
            return
        filtered = self.filter_selection(section_id=str(section_id))
        self.log_message(f"选区已按截面 `{section_id}` 过滤（保留 {len(filtered)} 个）。")

    def _sync_after_model_edit(self, note: str) -> None:
        if self.edit_session is None:
            return
        self._model = self.edit_session.model
        self._story_elevations = _safe_story_elevations(self._model)
        cases = _safe_available_cases(self._model)
        self._populate_model_controls(cases)
        self.workbench_panel.sync_from_model(self._model)
        if hasattr(self, "model_tree_panel"):
            self.model_tree_panel.sync_from_model(
                self._model,
                set(self._filter.hidden_member_ids),
                set(self._filter.hidden_area_ids),
            )
        if hasattr(self, "plan_elev_panel"):
            self.plan_elev_panel.sync_from_model(self._model)
        if hasattr(self, "results_table_panel"):
            self.results_table_panel.populate(self._model, self._options.case_name)
        if hasattr(self, "layout2d_panel"):
            self.layout2d_panel.sync_from_model(self._model, self.edit_session, fit_view=False)
        if hasattr(self, "scene_assets_panel") and self.scene_assets_panel is not None:
            self.scene_assets_panel.sync_from_model(self._model)
        if hasattr(self, "walkthrough_widget") and self.walkthrough_widget is not None:
            base_dir = (
                self._scene_assets_base_dir()
                if hasattr(self, "_scene_assets_base_dir")
                else None
            )
            self.walkthrough_widget.set_model(
                self._model,
                case_name=self._options.case_name,
                base_dir=base_dir,
            )
        self._sync_filter_widgets()
        self._sync_controls_from_options()
        self._update_window_title()
        scene_mod = _import_optional("structai.viewer.scene")
        if scene_mod is not None and hasattr(scene_mod, "clear_scene_geometry_cache"):
            scene_mod.clear_scene_geometry_cache()
        self.refresh_scene(reset_camera=False)
        if getattr(self, "_copilot_controller", None) is not None:
            self._copilot_controller.get_context_snapshot()
        self.log_message(note)


__all__ = [
    "ControlSyncMixin",
    "_call_with_supported_kwargs",
    "_import_optional",
    "_model_with_results",
    "_safe_available_cases",
    "_safe_resolve_default_case",
    "_safe_story_elevations",
]
