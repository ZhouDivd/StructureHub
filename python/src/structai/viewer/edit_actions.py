"""Manual editing and selection actions for the workbench window.

Extracted from ``app.py`` so the window module keeps only assembly, viewer
rendering and control synchronisation.  Every slot here mutates the edit
session (incremental history) or the scene filter, never the background tasks.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QDialog, QFileDialog

from structai.usm.naming import area_section_label
from structai.viewer.state import (
    PickEvent,
    SceneBuildResult,
    extract_story_elevations,
    infer_area_story,
    infer_member_story,
)


class EditActionsMixin:
    """Selection, isolate/hide, edit-apply and save slots."""

    def focus_object(self, object_type: str = "", object_id: str = "") -> bool:
        """Select, highlight, inspect, and focus the camera on a structural object."""
        if self._model is None or not object_id:
            return False
        target_id = object_id.strip()
        resolved_type = object_type.strip().lower()
        if not resolved_type:
            if any(m.id == target_id for m in self._model.members):
                resolved_type = "member"
            elif any(n.id == target_id for n in self._model.nodes):
                resolved_type = "node"
            elif any(a.id == target_id for a in self._model.areas):
                resolved_type = "area"
            else:
                return False

        center = self._render_focus_highlight(resolved_type, target_id, move_camera=True)
        if center is None:
            return False

        story = ""
        role = ""
        section_id = ""
        material_id = ""
        metrics: dict[str, float | str] = {}
        if resolved_type == "member":
            mem = next(m for m in self._model.members if m.id == target_id)
            role = mem.role
            section_id = mem.section_id
            sec = next((s for s in self._model.sections if s.id == mem.section_id), None)
            material_id = sec.material_id if sec else ""
            node_map = {n.id: n for n in self._model.nodes}
            p1 = np.asarray(node_map[mem.i_node].xyz, dtype=np.float64)
            p2 = np.asarray(node_map[mem.j_node].xyz, dtype=np.float64)
            metrics["length_m"] = float(np.linalg.norm(p2 - p1))
        elif resolved_type == "node":
            role = "joint"
            node = next(n for n in self._model.nodes if n.id == target_id)
            metrics["restrained"] = "Yes" if any(node.restraint) else "No"
        elif resolved_type == "area":
            area = next(a for a in self._model.areas if a.id == target_id)
            role = area.type
            section_id = area.section_id or ""
            material_id = area.material_id
            metrics["thickness_m"] = float(area.thickness)

        evt = PickEvent(
            object_type=resolved_type,  # type: ignore[arg-type]
            object_id=target_id,
            label=target_id,
            role=role,
            section_id=section_id,
            material_id=material_id,
            story=story,
            world_point=center,
            metrics=metrics,
        )
        self.handle_pick_event(evt)
        self.log_message(f"Focused {resolved_type} '{target_id}'.")
        return True

    def _selected_member_ids(self) -> list[str]:
        selected = [oid for otype, oid in getattr(self, "_selected_objects", []) if otype == "member" and oid]
        if selected:
            return selected
        if self._last_pick is not None and self._last_pick.object_type == "member":
            return [self._last_pick.object_id]
        typed = self.workbench_panel.search_edit.text().strip() if hasattr(self, "workbench_panel") else ""
        if typed and self._model is not None and any(m.id == typed for m in self._model.members):
            return [typed]
        return []

    def _selected_node_ids(self) -> list[str]:
        selected = [oid for otype, oid in getattr(self, "_selected_objects", []) if otype == "node" and oid]
        if selected:
            return selected
        if self._last_pick is not None and self._last_pick.object_type == "node":
            return [self._last_pick.object_id]
        typed = self.workbench_panel.search_edit.text().strip() if hasattr(self, "workbench_panel") else ""
        if typed and self._model is not None and any(n.id == typed for n in self._model.nodes):
            return [typed]
        return []

    def _selected_area_ids(self) -> list[str]:
        selected = [oid for otype, oid in getattr(self, "_selected_objects", []) if otype == "area" and oid]
        if selected:
            return selected
        if self._last_pick is not None and self._last_pick.object_type == "area":
            return [self._last_pick.object_id]
        return []

    def isolate_selected(self) -> SceneBuildResult | None:
        """Show only the currently selected member(s) and/or area(s)."""
        mids = self._selected_member_ids()
        aids = self._selected_area_ids()
        if not mids and not aids:
            return None
        self._filter.member_ids = list(mids) if mids else ["__NONE__"]
        self._filter.area_ids = list(aids) if aids else ["__NONE__"]
        self.log_message(f"Isolated {len(mids)} member(s), {len(aids)} area(s).")
        return self.refresh_scene(reset_camera=True)

    def hide_selected(self) -> SceneBuildResult | None:
        """Hide all currently selected member(s) and/or area(s) from the viewport."""
        mids = self._selected_member_ids()
        aids = self._selected_area_ids()
        if not mids and not aids:
            return None
        for mid in mids:
            if mid not in self._filter.hidden_member_ids:
                self._filter.hidden_member_ids.append(mid)
        for aid in aids:
            if aid not in self._filter.hidden_area_ids:
                self._filter.hidden_area_ids.append(aid)
        self.log_message(f"Hid {len(mids)} member(s), {len(aids)} area(s).")
        self.clear_selection()
        return self.refresh_scene(reset_camera=False)

    def show_all_objects(self) -> SceneBuildResult | None:
        """Clear isolation, hidden lists, and clip box to restore full visibility."""
        self._on_reset_filter()
        self.log_message("Restored visibility of all structural objects.")
        return self._scene

    def apply_section_to_selected(
        self,
        section_spec: str,
        role: str | None = None,
        *,
        member_ids: list[str] | None = None,
    ) -> bool:
        """Assign a section (and optionally role) to selected or explicit members."""
        if self.edit_session is None:
            return False
        targets = member_ids if member_ids is not None else self._selected_member_ids()
        if not targets:
            self.log_message("No member selected for section assignment.")
            return False
        changed = self.edit_session.assign_member_section(targets, section_spec)
        if role:
            self.edit_session.assign_member_role(targets, role)
        if changed > 0:
            self._sync_after_model_edit(f"Assigned section '{section_spec}' to {changed} member(s).")
            return True
        return False

    def replace_section_for_objects(
        self,
        entity_kind: str,
        object_ids: list[str],
        section_spec: str,
    ) -> int:
        """Replace section on frame members or area elements cleanly with Undo support."""
        if self.edit_session is None or not object_ids or not section_spec.strip():
            return 0
        kind = (entity_kind or "").strip().lower()
        spec = section_spec.strip()
        try:
            if kind == "area":
                changed = self.edit_session.assign_area_section(object_ids, spec)
                label = "area(s)"
            else:
                changed = self.edit_session.assign_member_section(object_ids, spec)
                label = "member(s)"
        except Exception as exc:
            self.log_message(f"替换截面失败 ({spec}): {exc}")
            return 0
        if changed > 0:
            self._sync_after_model_edit(f"已将 {changed} 个 {label} 截面替换为 '{spec}'。")
        return changed

    def _on_tree_replace_section_requested(
        self,
        entity_kind: str,
        target_ids: list[str],
        current_section: str,
        role: str,
        default_global: bool,
    ) -> None:
        if self.edit_session is None or self._model is None or not target_ids:
            self.log_message("请先打开模型并在结构树中选择要替换截面的分组。")
            return
        from structai.viewer.panels_p2 import ReplaceSectionDialog

        kind = (entity_kind or "member").strip().lower()
        global_ids = (
            self.model_tree_panel.collect_global_section_ids(kind, current_section)
            if hasattr(self, "model_tree_panel")
            else list(target_ids)
        )
        if not global_ids:
            global_ids = list(target_ids)

        def _available_sections() -> list[str]:
            if self._model is None:
                return []
            area_shapes = ("slab", "wall", "shell", "plate", "membrane")
            if kind == "area":
                secs = [
                    s.id
                    for s in self._model.sections
                    if (s.shape or "").lower() in area_shapes
                    or s.id.upper().startswith(("SLAB", "WALL"))
                ]
                seen = set(secs)
                for a in self._model.areas:
                    lbl = area_section_label(a)
                    if lbl not in seen:
                        seen.add(lbl)
                        secs.append(lbl)
                return secs
            return [
                s.id
                for s in self._model.sections
                if (s.shape or "").lower() not in area_shapes
            ]

        def _on_add_sec() -> str | None:
            if self.edit_session is None:
                return None
            from structai.viewer.layout2d.section_dialog import AddSectionDialog
            from structai.viewer.layout2d.topology_ops import add_custom_section

            mats = [m.id for m in self.edit_session.model.materials]
            default_shape = (
                ("wall" if (role or "").lower() == "wall" else "slab")
                if kind == "area"
                else "rect"
            )
            dlg_add = AddSectionDialog(
                existing_materials=mats,
                default_shape=default_shape,
                parent=self,
            )
            if dlg_add.exec() != QDialog.DialogCode.Accepted:
                return None
            sec_id, shape, dims_m, mat_id = dlg_add.values()
            try:
                sec = add_custom_section(
                    self.edit_session,
                    section_id=sec_id,
                    shape=shape,
                    dims_m=dims_m,
                    material_id=mat_id,
                )
                self._sync_after_model_edit(f"已新建自定义截面 '{sec.id}' ({sec.shape})")
                return sec.id
            except Exception as exc:
                self.log_message(f"新建截面失败: {exc}")
                return None

        dlg = ReplaceSectionDialog(
            entity_kind=kind,
            role=role,
            current_section=current_section,
            group_count=len(target_ids),
            global_count=len(global_ids),
            available_sections=_available_sections(),
            default_global=default_global,
            on_add_section=_on_add_sec,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        new_spec = dlg.selected_section()
        if not new_spec:
            return
        apply_ids = global_ids if dlg.apply_globally() else list(target_ids)
        self.replace_section_for_objects(kind, apply_ids, new_spec)

    def apply_alignment_to_selection(
        self,
        *,
        cardinal_point: int | None = None,
        beta: float | None = None,
        offset_local: tuple[float, float, float] | None = None,
        member_ids: list[str] | None = None,
    ) -> bool:
        """Assign cardinal point, roll angle ``beta`` (deg), and/or offset to selected members."""
        if self.edit_session is None:
            return False
        targets = member_ids if member_ids is not None else self._selected_member_ids()
        if not targets:
            self.log_message("No member selected for alignment assignment.")
            return False
        changed = self.edit_session.set_member_alignment(
            targets,
            cardinal_point=cardinal_point,
            beta=beta,
            offset_local=offset_local,
        )
        if changed > 0:
            self._sync_after_model_edit(f"Updated alignment on {changed} member(s).")
            return True
        return False

    def apply_restraint_to_selected(
        self,
        restraint: tuple[bool, bool, bool, bool, bool, bool],
        *,
        node_ids: list[str] | None = None,
    ) -> bool:
        """Assign 6-DOF nodal support restraints to selected or explicit nodes."""
        if self.edit_session is None:
            return False
        targets = node_ids if node_ids is not None else self._selected_node_ids()
        if not targets:
            self.log_message("No node selected for restraint assignment.")
            return False
        changed = self.edit_session.assign_node_restraint(targets, restraint)
        if changed > 0:
            self._sync_after_model_edit(f"Updated support restraint on {changed} node(s).")
            return True
        return False

    def apply_releases_to_selected(
        self,
        releases_i: tuple[bool, ...],
        releases_j: tuple[bool, ...],
        *,
        member_ids: list[str] | None = None,
    ) -> bool:
        """Assign member end-release 6-DOF flags to selected or explicit members."""
        if self.edit_session is None:
            return False
        targets = member_ids if member_ids is not None else self._selected_member_ids()
        if not targets:
            self.log_message("No member selected for end release assignment.")
            return False
        changed = self.edit_session.assign_member_releases(targets, releases_i, releases_j)
        if changed > 0:
            self._sync_after_model_edit(f"Updated end releases on {changed} member(s).")
            return True
        return False

    def apply_point_load_to_selected(
        self,
        pattern: str,
        forces: tuple[float, ...],
        *,
        node_id: str | None = None,
        node_ids: list[str] | None = None,
    ) -> bool:
        """Apply a nodal ``PointLoad`` (kN) to the selected or explicit node(s)."""
        if self.edit_session is None:
            return False
        if node_ids is not None:
            targets = list(node_ids)
        elif node_id is not None:
            targets = [node_id]
        else:
            targets = self._selected_node_ids()
        targets = [t for t in targets if t]
        if not targets:
            self.log_message("No node selected for point load assignment.")
            return False
        for nid in targets:
            self.edit_session.add_point_load(nid, pattern, forces)
        self._sync_after_model_edit(f"Applied point load ({pattern}) on {len(targets)} node(s).")
        return True

    def apply_line_load_to_selected(
        self,
        pattern: str,
        value: float,
        *,
        member_ids: list[str] | None = None,
    ) -> bool:
        """Apply a uniform gravity ``LineLoad`` (kN/m) to selected or explicit members."""
        if self.edit_session is None:
            return False
        targets = member_ids if member_ids is not None else self._selected_member_ids()
        targets = [t for t in targets if t]
        if not targets:
            self.log_message("No member selected for line load assignment.")
            return False
        for mid in targets:
            self.edit_session.add_line_load(
                mid,
                pattern,
                direction="gravity",
                values=(float(value), float(value)),
            )
        self._sync_after_model_edit(
            f"Applied line load ({pattern}={value:.2f} kN/m) on {len(targets)} member(s)."
        )
        return True

    def apply_area_load_to_selected(
        self,
        pattern: str,
        value: float,
        *,
        area_ids: list[str] | None = None,
    ) -> bool:
        """Apply a uniform gravity ``AreaLoad`` (kN/m^2) to selected or explicit areas."""
        if self.edit_session is None:
            return False
        targets = area_ids if area_ids is not None else self._selected_area_ids()
        targets = [t for t in targets if t]
        if not targets:
            self.log_message("No area selected for area load assignment.")
            return False
        for aid in targets:
            self.edit_session.add_area_load(
                aid,
                pattern,
                direction="gravity",
                value=float(value),
            )
        self._sync_after_model_edit(
            f"Applied area load ({pattern}={value:.2f} kPa) on {len(targets)} area(s)."
        )
        return True

    def undo_edit(self) -> bool:
        """Undo the latest manual model edit in ``ModelEditSession``."""
        if self.edit_session is None or not self.edit_session.undo():
            return False
        self._sync_after_model_edit("Undid last model edit.")
        return True

    def redo_edit(self) -> bool:
        """Redo a previously undone manual model edit in ``ModelEditSession``."""
        if self.edit_session is None or not self.edit_session.redo():
            return False
        self._sync_after_model_edit("Redid model edit.")
        return True

    def save_model(self, path: str | Path | None = None) -> Path:
        """Save the current edited USM model to disk and return the saved path."""
        if self.edit_session is None:
            raise RuntimeError("No active model loaded to save.")
        target = Path(path) if path is not None else self._model_path
        if target is None:
            raise ValueError("Specify an output path to save the USM model.")
        saved = self.edit_session.save(target)
        if hasattr(self, "layout2d_panel"):
            self.layout2d_panel.save_custom_grids_for_usm(saved)
        self._model_path = saved
        self._update_window_title()
        self.log_message(f"Saved USM model to {saved}")
        return saved

    def _on_locate_clicked(self) -> None:
        target = self.workbench_panel.search_edit.text().strip()
        if target and not self.focus_object("", target):
            self.log_message(f"Object ID '{target}' not found in model.")

    def _on_apply_section_clicked(self) -> None:
        sec_text = self.workbench_panel.edit_section_combo.currentText().strip()
        role_val = str(self.workbench_panel.edit_role_combo.currentData() or "") or None
        try:
            self.apply_section_to_selected(sec_text, role=role_val)
        except Exception as exc:
            self.log_message(f"Section assign error: {exc}")

    def _on_apply_alignment_clicked(self) -> None:
        cp_data = self.workbench_panel.edit_cardinal_combo.currentData()
        cardinal_point = int(cp_data) if cp_data not in ("", None) else None
        beta = float(self.workbench_panel.edit_beta_spin.value())
        try:
            self.apply_alignment_to_selection(cardinal_point=cardinal_point, beta=beta)
        except Exception as exc:
            self.log_message(f"Alignment assign error: {exc}")

    def _on_add_section_clicked(self) -> None:
        if self.edit_session is None:
            self.log_message("请先打开或新建一个结构模型后再添加截面。")
            return
        from structai.viewer.layout2d.section_dialog import AddSectionDialog
        from structai.viewer.layout2d.topology_ops import add_custom_section

        mats = [m.id for m in self.edit_session.model.materials]
        dlg = AddSectionDialog(existing_materials=mats, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        sec_id, shape, dims_m, mat_id = dlg.values()
        try:
            sec = add_custom_section(
                self.edit_session,
                section_id=sec_id,
                shape=shape,
                dims_m=dims_m,
                material_id=mat_id,
            )
            self._sync_after_model_edit(f"已新建自定义截面 '{sec.id}' ({sec.shape})")
            if sec.shape not in ("slab", "wall"):
                self.workbench_panel.edit_section_combo.setCurrentText(sec.id)
        except Exception as exc:
            self.log_message(f"新建截面失败: {exc}")

    def _on_apply_restraint_clicked(self) -> None:
        self.apply_restraint_to_selected(self.workbench_panel.current_restraint_dof6())

    def _on_apply_release_clicked(self) -> None:
        ri, rj = self.workbench_panel.current_release_pair()
        self.apply_releases_to_selected(ri, rj)

    def _resolve_active_story_name(self) -> str | None:
        active = getattr(self, "_active_story_name", None)
        if active:
            return str(active)
        flt = getattr(self, "_filter", None)
        stories = getattr(flt, "stories", None) if flt is not None else None
        if stories and len(stories) == 1:
            return str(next(iter(stories)))
        return None

    def _resolve_load_targets(self, kind: str, scope: str) -> list[str]:
        if self._model is None:
            return []
        selected_objs = list(getattr(self, "_selected_objects", []))

        if kind == "area":
            if scope == "selected":
                targets = [oid for otype, oid in selected_objs if otype == "area" and oid]
                if not targets and not selected_objs:
                    targets = self._selected_area_ids()
                if targets and len(selected_objs) > len(targets):
                    self.log_message(f"已从混合选区自动筛选出 {len(targets)} 块板/面单元。")
                if not targets:
                    if self._model.areas:
                        self.log_message(
                            "未选中板/面单元（可切换作用范围为「当前楼层全部同类」或「全模型全部同类」）。"
                        )
                    else:
                        self.log_message("当前模型中无板/面单元。")
                return targets
            if scope == "current_story":
                active_story = self._resolve_active_story_name()
                if active_story is None:
                    self.log_message("请先在视口顶部选择目标楼层后再按当前楼层施加荷载。")
                    return []
                elevations = extract_story_elevations(self._model)
                node_map = {n.id: n for n in self._model.nodes}
                story_areas = [
                    a
                    for a in self._model.areas
                    if infer_area_story(a, node_map, elevations) == active_story
                ]
                slabs = [a.id for a in story_areas if (a.type or "").lower() == "slab"]
                targets = slabs if slabs else [a.id for a in story_areas]
                if not targets:
                    self.log_message(f"楼层 {active_story} 中未找到板/面单元。")
                return targets
            if scope == "same_section":
                sel_aids = [oid for otype, oid in selected_objs if otype == "area" and oid]
                if not sel_aids and not selected_objs:
                    sel_aids = self._selected_area_ids()
                sec_label = ""
                if sel_aids:
                    first_area = next(
                        (a for a in self._model.areas if a.id == sel_aids[0]), None
                    )
                    if first_area is not None:
                        sec_label = area_section_label(first_area)
                if not sec_label and hasattr(self, "workbench_panel"):
                    sec_label = self.workbench_panel.edit_section_combo.currentText().strip()
                if not sec_label:
                    self.log_message("请先选择一个板/面单元或在截面下拉框中选择目标截面。")
                    return []
                targets = [
                    a.id for a in self._model.areas if area_section_label(a) == sec_label
                ]
                if not targets:
                    self.log_message(f"模型中未找到截面为 '{sec_label}' 的板/面单元。")
                return targets
            slabs = [a.id for a in self._model.areas if (a.type or "slab").lower() == "slab"]
            targets = slabs if slabs else [a.id for a in self._model.areas]
            if not targets:
                self.log_message("当前模型中无板/面单元。")
            return targets

        if kind == "line":
            if scope == "selected":
                targets = [oid for otype, oid in selected_objs if otype == "member" and oid]
                if not targets and not selected_objs:
                    targets = self._selected_member_ids()
                mem_map = {m.id: m for m in self._model.members}
                sel_mems = [mem_map[mid] for mid in targets if mid in mem_map]
                roles = {(m.role or "").lower() for m in sel_mems}
                if len(roles) > 1 and "beam" in roles:
                    beams = [m.id for m in sel_mems if (m.role or "").lower() == "beam"]
                    self.log_message(f"已从混合选区自动筛选出 {len(beams)} 根梁。")
                    targets = beams
                if not targets:
                    self.log_message(
                        "未选中梁/杆件（可切换作用范围为「当前楼层全部同类」或「全模型全部同类」）。"
                    )
                return targets
            if scope == "current_story":
                active_story = self._resolve_active_story_name()
                if active_story is None:
                    self.log_message("请先在视口顶部选择目标楼层后再按当前楼层施加荷载。")
                    return []
                elevations = extract_story_elevations(self._model)
                node_map = {n.id: n for n in self._model.nodes}
                story_mems = [
                    m
                    for m in self._model.members
                    if infer_member_story(m, node_map, elevations) == active_story
                ]
                beams = [m.id for m in story_mems if (m.role or "").lower() == "beam"]
                non_cols = [m.id for m in story_mems if (m.role or "").lower() != "column"]
                targets = beams if beams else non_cols
                if not targets:
                    self.log_message(f"楼层 {active_story} 中未找到梁/非柱杆件。")
                return targets
            if scope == "same_section":
                sel_mids = [oid for otype, oid in selected_objs if otype == "member" and oid]
                if not sel_mids and not selected_objs:
                    sel_mids = self._selected_member_ids()
                sec_id = ""
                if sel_mids:
                    first_mem = next(
                        (m for m in self._model.members if m.id == sel_mids[0]), None
                    )
                    if first_mem is not None:
                        sec_id = (first_mem.section_id or "").strip()
                if not sec_id and hasattr(self, "workbench_panel"):
                    sec_id = self.workbench_panel.edit_section_combo.currentText().strip()
                if not sec_id:
                    self.log_message("请先选择一个杆件或在截面下拉框中选择目标截面。")
                    return []
                targets = [
                    m.id for m in self._model.members if (m.section_id or "").strip() == sec_id
                ]
                if not targets:
                    self.log_message(f"模型中未找到截面为 '{sec_id}' 的杆件。")
                return targets
            beams = [m.id for m in self._model.members if (m.role or "").lower() == "beam"]
            targets = beams if beams else [m.id for m in self._model.members]
            if not targets:
                self.log_message("当前模型中无杆件。")
            return targets

        # kind == "point"
        if scope == "current_story":
            active_story = self._resolve_active_story_name()
            if active_story is None:
                self.log_message("请先在视口顶部选择目标楼层后再按当前楼层施加荷载。")
                return []
            elevations = extract_story_elevations(self._model)
            elev = next((z for name, z in elevations if name == active_story), None)
            if elev is None:
                self.log_message(f"未找到楼层 '{active_story}' 的标高信息。")
                return []
            targets = [
                n.id for n in self._model.nodes if abs(float(n.xyz[2]) - float(elev)) <= 0.5
            ]
            if not targets:
                self.log_message(f"楼层 {active_story} 中未找到节点。")
            return targets
        if scope == "all_model":
            targets = [n.id for n in self._model.nodes]
            if not targets:
                self.log_message("当前模型中无节点。")
            return targets
        targets = self._selected_node_ids()
        if not targets:
            self.log_message("未选中节点（可切换作用范围为「当前楼层全部同类」或「全模型全部同类」）。")
        return targets

    def _on_tree_assign_load_requested(
        self,
        entity_kind: str,
        member_ids: list[str],
        area_ids: list[str],
    ) -> None:
        items = [("area", aid) for aid in area_ids] + [("member", mid) for mid in member_ids]
        if hasattr(self, "set_selection"):
            self.set_selection(items, append=False)
        if hasattr(self, "activity_rail"):
            self.activity_rail.set_active_page("edit", True)
            if hasattr(self, "_on_rail_page_toggled"):
                self._on_rail_page_toggled("edit", True)
        if hasattr(self, "workbench_panel"):
            wb = self.workbench_panel
            if hasattr(wb, "load_acc"):
                wb.load_acc.set_expanded(True)
            target_kind = "area" if (entity_kind or "").strip().lower() == "area" else "line"
            kind_idx = wb.load_kind_combo.findData(target_kind)
            if kind_idx >= 0:
                wb.load_kind_combo.setCurrentIndex(kind_idx)
            if hasattr(wb, "load_scope_combo"):
                scope_idx = wb.load_scope_combo.findData("selected")
                if scope_idx >= 0:
                    wb.load_scope_combo.setCurrentIndex(scope_idx)
        count = len(area_ids) if (entity_kind or "").strip().lower() == "area" else len(member_ids)
        self.log_message(
            f"已选中 {count} 个目标对象，请在左侧「荷载施加」面板设置荷载并点击施加。"
        )

    def _on_apply_load_clicked(self) -> None:
        pat = self.workbench_panel.load_pattern_combo.currentText().strip() or "DEAD"
        kind = str(self.workbench_panel.load_kind_combo.currentData() or "point")
        scope = str(self.workbench_panel.load_scope_combo.currentData() or "selected")
        targets = self._resolve_load_targets(kind, scope)
        if not targets:
            return
        if kind == "line":
            self.apply_line_load_to_selected(
                pat,
                float(self.workbench_panel.line_load_spin.value()),
                member_ids=targets,
            )
            return
        if kind == "area":
            self.apply_area_load_to_selected(
                pat,
                float(self.workbench_panel.area_load_spin.value()),
                area_ids=targets,
            )
            return
        forces = (
            float(self.workbench_panel.fx_spin.value()),
            float(self.workbench_panel.fy_spin.value()),
            float(self.workbench_panel.fz_spin.value()),
            0.0,
            0.0,
            0.0,
        )
        self.apply_point_load_to_selected(pat, forces, node_ids=targets)

    def _on_clear_load_clicked(self) -> None:
        if self.edit_session is None:
            return
        kind = str(self.workbench_panel.load_kind_combo.currentData() or "point")
        scope = str(self.workbench_panel.load_scope_combo.currentData() or "selected")
        targets = self._resolve_load_targets(kind, scope)
        if not targets:
            return
        if kind == "line":
            total_removed = sum(self.edit_session.clear_member_loads(mid) for mid in targets)
            if total_removed > 0:
                self._sync_after_model_edit(
                    f"Cleared {total_removed} line load(s) on {len(targets)} member(s)."
                )
            else:
                self.log_message(f"目标 {len(targets)} 根梁/杆件上没有可清除的线荷载。")
            return
        if kind == "area":
            total_removed = sum(self.edit_session.clear_area_loads(aid) for aid in targets)
            if total_removed > 0:
                self._sync_after_model_edit(
                    f"Cleared {total_removed} area load(s) on {len(targets)} area(s)."
                )
            else:
                self.log_message(f"目标 {len(targets)} 块板/面单元上没有可清除的面荷载。")
            return
        total_removed = sum(self.edit_session.clear_node_loads(nid) for nid in targets)
        if total_removed > 0:
            self._sync_after_model_edit(f"Cleared {total_removed} load(s) on {len(targets)} node(s).")
        else:
            self.log_message(f"目标 {len(targets)} 个节点上没有可清除的节点荷载。")

    def move_selected_node(
        self,
        xyz: tuple[float, float, float],
        *,
        node_id: str | None = None,
    ) -> bool:
        """Move selected or explicit node to ``xyz`` (m) and update connected members."""
        if self.edit_session is None:
            return False
        targets = [node_id] if node_id is not None else self._selected_node_ids()
        if not targets or not targets[0]:
            self.log_message("No node selected to move.")
            return False
        self.edit_session.move_node(targets[0], xyz)
        self._sync_after_model_edit(
            f"Moved node '{targets[0]}' to ({xyz[0]:.3f}, {xyz[1]:.3f}, {xyz[2]:.3f}) m."
        )
        return True

    def add_node_at(self, xyz: tuple[float, float, float], *, node_id: str | None = None) -> str | None:
        """Create a new node at ``xyz`` (m) and return its ID."""
        if self.edit_session is None:
            return None
        nid = self.edit_session.add_node(xyz, node_id=node_id)
        self._options.show_nodes = True
        self._sync_after_model_edit(f"Added node '{nid}' at ({xyz[0]:.3f}, {xyz[1]:.3f}, {xyz[2]:.3f}) m.")
        return nid

    def add_member_between(
        self,
        i_node: str,
        j_node: str,
        section_spec: str = "",
        role: str = "beam",
    ) -> str | None:
        """Add a new frame member between ``i_node`` and ``j_node``."""
        if self.edit_session is None:
            return None
        mid = self.edit_session.add_member(i_node, j_node, section_spec=section_spec, role=role)
        self._sync_after_model_edit(f"Added member '{mid}' ({i_node} -> {j_node}).")
        return mid

    def split_selected_member(self, segments: int = 2, *, member_id: str | None = None) -> list[str]:
        """Split selected or explicit member(s) into ``segments`` equal segments."""
        if self.edit_session is None:
            return []
        targets = [member_id] if member_id is not None else self._selected_member_ids()
        targets = [t for t in targets if t]
        if not targets:
            self.log_message("No member selected to split.")
            return []
        new_ids: list[str] = []
        for mid in targets:
            new_ids.extend(self.edit_session.split_member(mid, segments=segments))
        self.clear_selection()
        self._sync_after_model_edit(f"Split {len(targets)} member(s) into {len(new_ids)} segments.")
        return new_ids

    def delete_selected_members(self, *, member_ids: list[str] | None = None) -> int:
        """Delete selected or explicit members."""
        if self.edit_session is None:
            return 0
        targets = member_ids if member_ids is not None else self._selected_member_ids()
        if not targets:
            self.log_message("No member selected to delete.")
            return 0
        count = self.edit_session.delete_members(targets)
        if count > 0:
            self.clear_selection()
            self._sync_after_model_edit(f"Deleted {count} member(s).")
        return count

    def delete_selected_areas(self, *, area_ids: list[str] | None = None) -> int:
        """Delete selected or explicit areas (walls/slabs)."""
        if self.edit_session is None:
            return 0
        targets = area_ids if area_ids is not None else self._selected_area_ids()
        if not targets:
            self.log_message("No area selected to delete.")
            return 0
        count = self.edit_session.delete_areas(targets)
        if count > 0:
            self.clear_selection()
            self._sync_after_model_edit(f"Deleted {count} area(s).")
        return count

    def delete_selected_nodes(self, *, node_ids: list[str] | None = None) -> int:
        """Delete selected or explicit nodes (and incident members/areas/loads)."""
        if self.edit_session is None:
            return 0
        targets = node_ids if node_ids is not None else self._selected_node_ids()
        if not targets:
            self.log_message("No node selected to delete.")
            return 0
        count = self.edit_session.delete_nodes(targets)
        if count > 0:
            self.clear_selection()
            self._sync_after_model_edit(f"Deleted {count} node(s).")
        return count

    def _on_move_node_clicked(self) -> None:
        xyz = (
            float(self.workbench_panel.node_x_spin.value()),
            float(self.workbench_panel.node_y_spin.value()),
            float(self.workbench_panel.node_z_spin.value()),
        )
        try:
            self.move_selected_node(xyz)
        except Exception as exc:
            self.log_message(f"Move node error: {exc}")

    def _on_add_node_clicked(self) -> None:
        xyz = (
            float(self.workbench_panel.node_x_spin.value()),
            float(self.workbench_panel.node_y_spin.value()),
            float(self.workbench_panel.node_z_spin.value()),
        )
        try:
            self.add_node_at(xyz)
        except Exception as exc:
            self.log_message(f"Add node error: {exc}")

    def _on_delete_node_clicked(self) -> None:
        try:
            self.delete_selected_nodes()
        except Exception as exc:
            self.log_message(f"Delete node error: {exc}")

    def _on_add_member_clicked(self) -> None:
        i_id = self.workbench_panel.member_i_edit.text().strip()
        j_id = self.workbench_panel.member_j_edit.text().strip()
        sec = self.workbench_panel.edit_section_combo.currentText().strip()
        role = str(self.workbench_panel.edit_role_combo.currentData() or "") or "beam"
        try:
            self.add_member_between(i_id, j_id, section_spec=sec, role=role)
        except Exception as exc:
            self.log_message(f"Add member error: {exc}")

    def _on_pick_connect_toggled(self, checked: bool) -> None:
        if checked:
            self.workbench_panel.member_i_edit.clear()
            self.workbench_panel.member_j_edit.clear()
            if not self._options.show_nodes:
                self._options.show_nodes = True
                self._sync_controls_from_options()
                self.refresh_scene(reset_camera=False)
            self.log_message("视口点选连杆已开启：请在 3D 视口依次点击起点节点和终点节点。")
        else:
            self.log_message("视口点选连杆已关闭。")

    def _on_split_member_clicked(self) -> None:
        segs = int(self.workbench_panel.split_segments_spin.value())
        try:
            self.split_selected_member(segments=segs)
        except Exception as exc:
            self.log_message(f"Split member error: {exc}")

    def _on_delete_member_clicked(self) -> None:
        try:
            self.delete_selected_members()
        except Exception as exc:
            self.log_message(f"Delete member error: {exc}")

    def _on_validate_clicked(self) -> None:
        if self.edit_session is None:
            return
        issues = self.edit_session.validate()
        if not issues:
            self.log_message("USM validation passed: 0 issues.")
        else:
            self.log_message(f"USM validation found {len(issues)} issue(s): {issues[0]}")

    def _on_save_usm_action(self) -> None:
        if self._model_path is None:
            self._on_save_as_dialog()
            return
        self.save_model(self._model_path)

    def _on_save_as_dialog(self) -> None:
        if self.edit_session is None:
            return
        start_dir = str(self._model_path) if self._model_path is not None else "edited_model.usm"
        path_str, _ = QFileDialog.getSaveFileName(
            self, "保存 USM 模型", start_dir, "StructAI USM (*.usm);;USM JSON (*.json)"
        )
        if path_str:
            self.save_model(path_str)


__all__ = ["EditActionsMixin"]
