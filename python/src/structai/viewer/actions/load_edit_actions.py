"""Load target resolution and point/line/area load editing actions."""

from __future__ import annotations

from structai.usm.naming import area_section_label
from structai.viewer.state import (
    extract_story_elevations,
    infer_area_story,
    infer_member_story,
)


class LoadEditActionsMixin:
    """Mixin providing load target resolution and nodal/line/area load assignment/clearing."""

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
        self._options.show_loads = True
        if hasattr(self, "_sync_controls_from_options"):
            self._sync_controls_from_options()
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
        self._options.show_loads = True
        if hasattr(self, "_sync_controls_from_options"):
            self._sync_controls_from_options()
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
        self._options.show_loads = True
        if hasattr(self, "_sync_controls_from_options"):
            self._sync_controls_from_options()
        self._sync_after_model_edit(
            f"Applied area load ({pattern}={value:.2f} kPa) on {len(targets)} area(s)."
        )
        return True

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


__all__ = ["LoadEditActionsMixin"]
