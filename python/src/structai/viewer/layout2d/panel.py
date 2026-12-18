"""Interactive 2D semantic layout workbench panel (model sync, signals, and dispatch)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDialog, QLabel, QMessageBox, QPushButton, QWidget

from structai.usm import Material, Meta, StoryDef, UsmModel
from structai.viewer.editor import RESTRAINT_PRESETS, ModelEditSession
from structai.viewer.layout2d.dialogs import (
    _BatchSecondaryBeamDialog,
    _QuickGridDialog,
)
from structai.viewer.layout2d.grids import CustomGridStore
from structai.viewer.layout2d.panel_builders import (
    _RAIL_DRAW_SPECS,
    _RAIL_MODIFY_SPECS,
    _TOOL_PROMPTS,
    _TOOL_SPECS,
    Layout2DPanelBuildersMixin,
    _pair_widget,
)
from structai.viewer.layout2d.story_dialogs import (
    CopyStoryDialog,
    CreateStoryDialog,
    StoryAssemblyDialog,
)
from structai.viewer.layout2d.story_ops import (
    assemble_stories,
    copy_story,
    create_story,
    ensure_stories,
    sync_standard_floor,
)
from structai.viewer.layout2d.tools_draw import DrawToolKind, parse_cad_coordinate
from structai.viewer.layout2d.topology_ops import (
    align_beams_cardinal_point,
    auto_generate_slabs_on_plane,
    copy_or_array_members,
    cut_rectangular_slab_opening,
    draw_arc_beam,
    draw_arc_shear_wall,
    draw_beam,
    draw_brace,
    draw_column,
    draw_shear_wall,
    draw_slab,
    infill_secondary_beams_between_members,
    match_member_properties,
    mirror_members,
    move_2d_selection,
    offset_area_2d,
    offset_member_2d,
    trim_or_extend_member_2d,
)
from structai.viewer.layout2d.underlay import UnderlayDocument
from structai.viewer.layout2d.underlay_detect import auto_infill_secondary_beams_in_bay
from structai.viewer.layout2d.underlay_drawer import UnderlayDrawerWidget
from structai.viewer.layout2d.working_plane import (
    WorkingPlane,
    build_working_planes,
    extract_plane_projection,
)


def make_blank_usm_model(project: str = "layout2d_model") -> UsmModel:
    """Create a minimal valid blank USM model with standard C30 concrete & Q355 steel."""
    return UsmModel(
        meta=Meta(project=project, units="kN_m_C", source="layout2d"),
        materials=[
            Material(
                id="C30", type="concrete", grade="C30", e=3.00e7, nu=0.20, density=25.0, fc=14300.0
            ),
            Material(
                id="Q355", type="steel", grade="Q355", e=2.06e8, nu=0.30, density=78.5, fy=305000.0
            ),
        ],
    )


class Layout2DPanel(Layout2DPanelBuildersMixin, QWidget):
    """Complete 2D structural layout workspace tab with underlay manager & 3D sync hooks."""

    split2d3dToggled = Signal(bool)
    selectionCommitted = Signal(list)
    modelMutated = Signal(str)
    undoRequested = Signal()
    redoRequested = Signal()
    deleteRequested = Signal()

    def __init__(
        self,
        *,
        ensure_session: Callable[[], ModelEditSession] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Layout2DPanel")
        self.setMinimumWidth(220)
        self._ensure_session = ensure_session
        self._model: UsmModel | None = None
        self._edit_session: ModelEditSession | None = None
        self._underlay: UnderlayDocument | None = None
        self.custom_grids = CustomGridStore()
        self._planes: list[WorkingPlane] = build_working_planes(None)
        self._active_plane: WorkingPlane = self._planes[0]
        self._selected_items: list[tuple[str, str]] = []
        self._pending_member_id: str | None = None  # Used by EXTEND / TRIM / MATCH first pick
        self._pending_offset_target: tuple[str, str] | None = None
        self._light_theme: bool = False
        self._last_non_select_tool: DrawToolKind = DrawToolKind.BEAM
        self._rail_section_labels: list[QLabel] = []
        self._icon_buttons: list[tuple[QPushButton, str]] = []

        self._build_panel_ui(_TOOL_PROMPTS[DrawToolKind.SELECT])

        self._sync_plane_combo(keep_name=None)
        self._on_infill_div_changed()
        self.set_tool(DrawToolKind.SELECT)
        self.apply_theme(self._light_theme)

    # ------------------------------------------------------------------
    # Model / Session Sync
    # ------------------------------------------------------------------
    def sync_from_model(
        self,
        model: UsmModel | None,
        edit_session: ModelEditSession | None,
        *,
        fit_view: bool = False,
    ) -> None:
        self._model = model
        self._edit_session = edit_session
        prev_name = self._active_plane.name if self._active_plane else None
        prev_story_no = self._active_plane.story_no if self._active_plane else None
        prev_std_no = self._active_plane.std_floor_no if self._active_plane else None
        self._planes = build_working_planes(model)
        self._sync_plane_combo(
            keep_name=prev_name,
            keep_story_no=prev_story_no,
            keep_std_floor_no=prev_std_no,
        )

        if model is not None and model.sections:
            existing = {self.section_combo.itemText(i) for i in range(self.section_combo.count())}
            for sec in model.sections:
                if sec.id not in existing:
                    self.section_combo.addItem(sec.id)
                    existing.add(sec.id)
        self.refresh_projection(fit_view=fit_view)

    def _sync_plane_combo(
        self,
        keep_name: str | None,
        *,
        keep_story_no: int | None = None,
        keep_std_floor_no: int | None = None,
    ) -> None:
        self.plane_combo.blockSignals(True)
        try:
            self.plane_combo.clear()
            for pl in self._planes:
                self.plane_combo.addItem(pl.name, pl)
            target_idx = 0
            matched = False
            if keep_name:
                for i, pl in enumerate(self._planes):
                    if pl.name == keep_name:
                        target_idx = i
                        matched = True
                        break
            if not matched and (keep_story_no is not None or keep_std_floor_no is not None):
                for i, pl in enumerate(self._planes):
                    if pl.kind != "story_plan":
                        continue
                    if (keep_story_no is not None and pl.story_no == keep_story_no) or (
                        keep_std_floor_no is not None and pl.std_floor_no == keep_std_floor_no
                    ):
                        target_idx = i
                        break
            self.plane_combo.setCurrentIndex(target_idx)
            self._active_plane = self._planes[target_idx]
        finally:
            self.plane_combo.blockSignals(False)
        self._update_std_floor_badge()

    def _on_plane_changed(self, idx: int) -> None:
        if 0 <= idx < len(self._planes):
            self._active_plane = self._planes[idx]
            self._update_std_floor_badge()
            self.refresh_projection(fit_view=False)

    def _update_std_floor_badge(self) -> None:
        if not hasattr(self, "std_floor_badge"):
            return
        plane = self._active_plane
        linked = getattr(plane, "linked_story_names", ()) or ()
        std_no = getattr(plane, "std_floor_no", None)
        if std_no is not None and len(linked) > 1:
            self.std_floor_badge.setText(
                f"联动标准层 {std_no} → {linked[0]}~{linked[-1]} ({len(linked)}层)"
            )
            self.std_floor_badge.setVisible(True)
        else:
            self.std_floor_badge.clear()
            self.std_floor_badge.setVisible(False)

    def _select_plane_for_story(self, story: StoryDef | None) -> None:
        self._planes = build_working_planes(self._model)
        if story is not None:
            self._sync_plane_combo(
                keep_name=None,
                keep_story_no=int(story.no),
                keep_std_floor_no=int(story.std_floor_no),
            )
        else:
            self._sync_plane_combo(keep_name=None)

    def _on_create_story_dialog(self) -> None:
        try:
            sess = self._active_session()
            stories = ensure_stories(sess.model)
            dlg = CreateStoryDialog(
                existing_stories=stories,
                active_story_no=self._active_plane.story_no,
                parent=self,
                light_theme=self._light_theme,
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            created = create_story(sess, **dlg.values())
            self._model = sess.model
            self._select_plane_for_story(created)
            self._finish_edit(
                f"已新建楼层 {created.name} (H={created.height:.2f} m, "
                f"Z={created.bottom_z:.2f}~{created.top_z:.2f} m)",
                fit=False,
                sync_std_floor=False,
            )
        except Exception as exc:
            QMessageBox.critical(self, "新建楼层失败", str(exc))

    def _on_copy_story_dialog(self) -> None:
        try:
            sess = self._active_session()
            stories = ensure_stories(sess.model)
            dlg = CopyStoryDialog(
                existing_stories=stories,
                active_story_no=self._active_plane.story_no,
                parent=self,
                light_theme=self._light_theme,
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            vals = dlg.values()
            targets = copy_story(sess, **vals)
            if not targets:
                self.prompt_label.setText("未选择目标楼层，未执行复制")
                return
            self._model = sess.model
            self._select_plane_for_story(targets[0])
            names_str = ", ".join(t.name for t in targets[:4])
            if len(targets) > 4:
                names_str += f" 等{len(targets)}层"
            link_msg = "（已关联标准层）" if vals.get("link_standard_floor") else ""
            self._finish_edit(
                f"已复制楼层至 {names_str}{link_msg}",
                fit=False,
                sync_std_floor=False,
            )
        except Exception as exc:
            QMessageBox.critical(self, "复制楼层失败", str(exc))

    def _on_assemble_stories_dialog(self) -> None:
        try:
            sess = self._active_session()
            stories = ensure_stories(sess.model)
            dlg = StoryAssemblyDialog(
                stories=stories,
                model=sess.model,
                parent=self,
                light_theme=self._light_theme,
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            base_elev, rows, include_loads = dlg.result_payload()
            if not rows:
                return
            assembled = assemble_stories(
                sess,
                base_elevation_m=base_elev,
                rows=rows,
                include_loads=include_loads,
            )
            self._model = sess.model
            target_story: StoryDef | None = assembled[0] if assembled else None
            if assembled and self._active_plane.std_floor_no is not None:
                match = next(
                    (s for s in assembled if s.std_floor_no == self._active_plane.std_floor_no),
                    None,
                )
                if match is not None:
                    target_story = match
            self._select_plane_for_story(target_story)
            self._finish_edit(
                f"已完成楼层组装：共 {len(assembled)} 个自然层",
                fit=True,
                sync_std_floor=False,
            )
        except Exception as exc:
            QMessageBox.critical(self, "楼层组装失败", str(exc))

    def refresh_projection(self, *, fit_view: bool = False) -> None:
        proj = extract_plane_projection(
            self._model,
            self._active_plane,
            show_below_ghost=bool(self.ghost_below_check.isChecked()),
            custom_grids=self.custom_grids,
        )
        self.canvas.set_scene_data(proj, self._underlay, fit_view=fit_view)

    def load_custom_grids_for_usm(self, usm_path: Path | None) -> None:
        if usm_path is None:
            self.custom_grids.clear()
        else:
            loaded = CustomGridStore.load_sidecar(usm_path)
            self.custom_grids = loaded if loaded is not None else CustomGridStore()
        self.refresh_projection(fit_view=False)

    def save_custom_grids_for_usm(self, usm_path: Path) -> None:
        if self.custom_grids.lines or self.custom_grids.arcs:
            self.custom_grids.save_sidecar(usm_path)

    def clear_custom_grids(self) -> None:
        self.custom_grids.clear()
        self.refresh_projection(fit_view=False)
        self.prompt_label.setText("已清空自绘直线/弧形轴网")

    def _on_infill_div_changed(self) -> None:
        div = self.infill_div_combo.currentData()
        self.canvas.state_machine.infill_divisions = int(div) if div is not None else 3
        self.canvas.update()

    def set_selected_items(self, items: list[tuple[str, str]]) -> None:
        self._selected_items = list(items)
        self.canvas.set_selected_items(items)

    # ------------------------------------------------------------------
    # Tools & Dynamic Input
    # ------------------------------------------------------------------
    def set_tool(self, tool: DrawToolKind | str) -> None:
        kind = DrawToolKind(tool)
        if kind != DrawToolKind.SELECT:
            self._last_non_select_tool = kind
        self.canvas.state_machine.set_tool(kind)
        self.canvas.set_last_draw_tool(self._last_non_select_tool)
        self._pending_member_id = None
        self._pending_offset_target = None
        for k, btn in self.tool_buttons.items():
            btn.setChecked(k == kind)
        # Auto-pick sensible default section when switching column/beam/brace
        if kind == DrawToolKind.COLUMN and "BEAM" in self.section_combo.currentText().upper():
            idx = self.section_combo.findText("COL400x400")
            if idx >= 0:
                self.section_combo.setCurrentIndex(idx)
        elif (
            kind
            in (
                DrawToolKind.BEAM,
                DrawToolKind.SECONDARY_BEAM,
                DrawToolKind.ARC_BEAM,
                DrawToolKind.BAY_INFILL,
            )
            and "COL" in self.section_combo.currentText().upper()
        ):
            idx = self.section_combo.findText("BEAM300x600")
            if idx >= 0:
                self.section_combo.setCurrentIndex(idx)
        elif kind == DrawToolKind.BRACE and not self.section_combo.currentText().upper().startswith(
            ("H", "P")
        ):
            idx = self.section_combo.findText("H250x250x9x14")
            if idx >= 0:
                self.section_combo.setCurrentIndex(idx)
        self.prompt_label.setText(_TOOL_PROMPTS.get(kind, ""))
        self.canvas.update()

    def _on_repeat_last_tool_requested(self) -> None:
        self.set_tool(self._last_non_select_tool)

    def _active_session(self) -> ModelEditSession:
        if self._edit_session is not None:
            return self._edit_session
        if self._ensure_session is not None:
            self._edit_session = self._ensure_session()
            self._model = self._edit_session.model
            return self._edit_session
        raise RuntimeError("No active ModelEditSession.")

    def _on_ortho_toggled(self, checked: bool) -> None:
        self.canvas.state_machine.ortho_enabled = bool(checked)
        self.canvas.update()

    def _on_snap_toggled(self, checked: bool) -> None:
        self.canvas.snap_enabled = bool(checked)
        self.canvas.update()

    def _on_canvas_cursor_moved(self, u: float, v: float, snap_text: str) -> None:
        suffix = f"  [{snap_text}]" if snap_text else ""
        self.coord_label.setText(f"({u:.3f}, {v:.3f}){suffix}")

    def _on_canvas_selection_changed(self, items: list[tuple[str, str]]) -> None:
        self._selected_items = list(items)
        self.selectionCommitted.emit(items)

    def _on_coord_input_submitted(self) -> None:
        txt = self.coord_input.text().strip()
        if not txt:
            return
        sm = self.canvas.state_machine
        base = sm.points[-1] if sm.points else None
        try:
            u, v = parse_cad_coordinate(txt, base)
        except Exception as exc:
            self.prompt_label.setText(f"坐标格式错误: {exc}")
            return
        self.coord_input.clear()
        self._on_canvas_point_committed(u, v)

    # ------------------------------------------------------------------
    # Canvas Operation Dispatch
    # ------------------------------------------------------------------
    def _on_canvas_point_committed(self, u: float, v: float) -> None:
        sm = self.canvas.state_machine
        tool = sm.tool
        try:
            sess = self._active_session()
            sec = self.section_combo.currentText().strip()
            thick_m = max(0.05, float(self.thickness_spin.value()) / 1000.0)
            auto_split = bool(self.auto_split_check.isChecked())
            sync_col = bool(self.sync_col_check.isChecked())

            if tool == DrawToolKind.COLUMN:
                restraint = self.restraint_combo.currentData() if self._active_plane.z_bot_m <= 0.05 else None
                cid = draw_column(sess, self._active_plane, (u, v), section_spec=sec, restraint=restraint)
                self._finish_edit(f"已在 ({u:.2f}, {v:.2f}) 布置柱 {cid}")
                return

            if tool == DrawToolKind.SUPPORT:
                node_hit = self.canvas._pick_at_world(u, v, allowed_types={"node"})
                if node_hit is not None and node_hit[0] == "node":
                    preset = str(self.restraint_combo.currentData() or "FIXED")
                    sess.assign_node_restraint([node_hit[1]], RESTRAINT_PRESETS[preset])
                    self._finish_edit(f"已将节点 {node_hit[1]} 支座设为 {preset}")
                else:
                    self.prompt_label.setText("未点中节点，请点击柱底或梁端节点以设置支座")
                return

            if tool == DrawToolKind.SLAB:
                sm.points.append((u, v))
                return

            need_pick = (
                tool in (DrawToolKind.MOVE, DrawToolKind.COPY, DrawToolKind.MIRROR)
                and not self._selected_items
            )
            if need_pick:
                hit = self.canvas._pick_at_world(u, v)
                if hit is not None:
                    self.set_selected_items([hit])
                    self.selectionCommitted.emit([hit])
                    step_hint = (
                        "请点击镜像轴起点，再点击终点"
                        if tool == DrawToolKind.MIRROR
                        else "请点击基点，再点击目标点"
                    )
                    self.prompt_label.setText(f"已选中 {hit[1]}，{step_hint}")
                else:
                    self.prompt_label.setText("请先点击要修改的构件/节点（或先用「选择」框选），再点击操作点")
                return

            sm.points.append((u, v))
            if tool in (DrawToolKind.GRID_ARC, DrawToolKind.ARC_BEAM, DrawToolKind.ARC_WALL):
                self._commit_arc_point(sess, tool, sec, thick_m, auto_split)
                return

            if len(sm.points) < 2:
                if tool in (DrawToolKind.MOVE, DrawToolKind.COPY):
                    self.prompt_label.setText("已定基点，请点击目标位置完成操作")
                elif tool == DrawToolKind.MIRROR:
                    self.prompt_label.setText("已定镜像轴起点，请点击镜像轴终点")
                return
            p1, p2 = sm.points[0], sm.points[1]
            self._commit_two_point_tool(sess, tool, p1, p2, sec, thick_m, auto_split, sync_col)
        except Exception as exc:
            sm.points.clear()
            self.prompt_label.setText(f"操作提示: {exc}")

    def _commit_arc_point(
        self,
        sess: ModelEditSession,
        tool: DrawToolKind,
        sec: str,
        thick_m: float,
        auto_split: bool,
    ) -> None:
        sm = self.canvas.state_machine
        if len(sm.points) == 1:
            self.prompt_label.setText("已定起点，请点击圆弧经过的第二点")
            return
        if len(sm.points) == 2:
            self.prompt_label.setText("请点击圆弧终点完成绘制")
            return
        p1, p2, p3 = sm.points[0], sm.points[1], sm.points[2]
        sm.points.clear()
        if tool == DrawToolKind.GRID_ARC:
            arc = self.custom_grids.add_arc_3pt(p1, p2, p3)
            self.refresh_projection(fit_view=False)
            self.prompt_label.setText(
                f"已绘制弧形轴网 {arc.label} (R={arc.radius_m:.2f} m, Δθ={abs(arc.sweep_deg):.1f}°)"
            )
        elif tool == DrawToolKind.ARC_BEAM:
            mids = draw_arc_beam(
                sess, self._active_plane, p1, p2, p3, section_spec=sec, auto_split=auto_split
            )
            self._finish_edit(f"已绘制弧形梁 ({len(mids)} 段: {', '.join(mids[:4])})")
        else:
            wids = draw_arc_shear_wall(sess, self._active_plane, p1, p2, p3, thickness_m=thick_m)
            self._finish_edit(f"已绘制弧形剪力墙 ({len(wids)} 片, 厚 {int(thick_m * 1000)} mm)")

    def _commit_two_point_tool(
        self,
        sess: ModelEditSession,
        tool: DrawToolKind,
        p1: tuple[float, float],
        p2: tuple[float, float],
        sec: str,
        thick_m: float,
        auto_split: bool,
        sync_col: bool,
    ) -> None:
        sm = self.canvas.state_machine
        if tool == DrawToolKind.GRID_LINE:
            sm.points.clear()
            grid_line = self.custom_grids.add_line(p1, p2)
            self.refresh_projection(fit_view=False)
            self.prompt_label.setText(f"已绘制直线轴网 {grid_line.label}")
        elif tool == DrawToolKind.BAY_INFILL:
            sm.points.clear()
            div = self.infill_div_combo.currentData()
            poly_uv = [(p1[0], p1[1]), (p2[0], p1[1]), (p2[0], p2[1]), (p1[0], p2[1])]
            mids = auto_infill_secondary_beams_in_bay(
                sess, self._active_plane, poly_uv, max_spacing_m=2.8,
                n_divisions=int(div) if div is not None else None,
                section_spec=sec, pin_ends=True, along_short_span=True,
            )
            self._finish_edit(f"已在跨内布置 {len(mids)} 段等分次梁 ({sec})")
        elif tool in (DrawToolKind.BEAM, DrawToolKind.SECONDARY_BEAM):
            pin = tool == DrawToolKind.SECONDARY_BEAM
            mids = draw_beam(
                sess, self._active_plane, p1, p2, section_spec=sec,
                role="beam", auto_split=auto_split, pin_ends=pin,
            )
            # Chain continuous primary beam drawing; reset secondary beam each span
            sm.points = [p2] if tool == DrawToolKind.BEAM else []
            self._finish_edit(f"已绘制梁 {', '.join(mids)}")
        elif tool == DrawToolKind.WALL:
            wid = draw_shear_wall(sess, self._active_plane, p1, p2, thickness_m=thick_m)
            sm.points = [p2]
            self._finish_edit(f"已绘制剪力墙 {wid} (厚 {int(thick_m * 1000)} mm)")
        elif tool == DrawToolKind.OPENING:
            sm.points.clear()
            panels = cut_rectangular_slab_opening(sess, self._active_plane, p1, p2)
            self._finish_edit(f"已完成楼板开洞拆分（生成 {len(panels)} 块板）")
        elif tool == DrawToolKind.BRACE:
            sm.points.clear()
            mids = draw_brace(sess, self._active_plane, p1, p2, section_spec=sec)
            self._finish_edit(f"已绘制斜撑 {', '.join(mids)}")
        elif tool == DrawToolKind.MOVE:
            sm.points.clear()
            nids = [oid for t, oid in self._selected_items if t == "node"]
            mids = [oid for t, oid in self._selected_items if t == "member"]
            aids = [oid for t, oid in self._selected_items if t == "area"]
            cnt = move_2d_selection(
                sess, self._active_plane, nids, mids, p2[0] - p1[0], p2[1] - p1[1],
                area_ids=aids, sync_vertical_columns=sync_col,
            )
            self._finish_edit(f"已移动 {cnt} 个节点及相关构件")
        elif tool == DrawToolKind.COPY:
            sm.points.clear()
            mids = [oid for t, oid in self._selected_items if t == "member"]
            aids = [oid for t, oid in self._selected_items if t == "area"]
            created = copy_or_array_members(
                sess, self._active_plane, mids, p2[0] - p1[0], p2[1] - p1[1], area_ids=aids
            )
            self._finish_edit(f"已复制生成 {len(created)} 个构件")
        elif tool == DrawToolKind.MIRROR:
            sm.points.clear()
            mids = [oid for t, oid in self._selected_items if t == "member"]
            aids = [oid for t, oid in self._selected_items if t == "area"]
            created = mirror_members(sess, self._active_plane, mids, p1, p2, area_ids=aids)
            self._finish_edit(f"已镜像生成 {len(created)} 个构件")

    def _on_canvas_polygon_finished(self, pts: list[tuple[float, float]]) -> None:
        try:
            sess = self._active_session()
            thick_m = max(0.05, float(self.thickness_spin.value()) / 1000.0)
            aid = draw_slab(sess, self._active_plane, pts, thickness_m=thick_m)
            self._finish_edit(f"已生成楼板 {aid} ({len(pts)} 顶点, 厚 {int(thick_m * 1000)} mm)")
        except Exception as exc:
            self.prompt_label.setText(f"生成楼板失败: {exc}")

    def _on_canvas_member_action(self, tool_str: str, member_id: str, u: float, v: float) -> None:
        try:
            sess = self._active_session()
            tool = DrawToolKind(tool_str)
            if tool == DrawToolKind.OFFSET:
                dist = float(self.offset_spin.value())
                if self._pending_offset_target is None:
                    if not member_id:
                        self.prompt_label.setText("未点中梁或剪力墙，请点击要偏移的目标构件")
                        return
                    if ":" in member_id:
                        otype, oid = member_id.split(":", 1)
                    else:
                        otype, oid = "member", member_id
                    self._pending_offset_target = (otype, oid)
                    self.canvas.set_selected_items([(otype, oid)])
                    self.prompt_label.setText(
                        f"已选中 {oid}（偏移距 {dist:.2f}m），请在目标侧点击确认方向"
                    )
                    return
                otype, oid = self._pending_offset_target
                self._pending_offset_target = None
                if otype == "area":
                    created = offset_area_2d(sess, self._active_plane, oid, dist, (u, v))
                else:
                    created = offset_member_2d(sess, self._active_plane, oid, dist, (u, v))
                self._finish_edit(f"已偏移 {dist:.2f}m 生成 {', '.join(created)}")
            elif tool in (DrawToolKind.EXTEND, DrawToolKind.TRIM):
                if not member_id:
                    self.prompt_label.setText("未点中梁/柱构件，请点击构件中心线")
                    return
                if self._pending_member_id is None:
                    self._pending_member_id = member_id
                    self._pending_click_uv = (u, v)
                    self.canvas.set_selected_items([("member", member_id)])
                    self.prompt_label.setText(f"已选中目标构件 {member_id}，请继续点击边界梁")
                else:
                    ok = trim_or_extend_member_2d(
                        sess,
                        self._active_plane,
                        self._pending_member_id,
                        member_id,
                        getattr(self, "_pending_click_uv", (u, v)),
                        mode="trim" if tool == DrawToolKind.TRIM else "extend",
                    )
                    self._pending_member_id = None
                    if ok:
                        self._finish_edit(f"已完成 {tool.value} 操作")
                    else:
                        self.prompt_label.setText("未找到有效交点或几何无法延伸/修剪")
            elif tool == DrawToolKind.MATCH_PROP:
                if not member_id:
                    self.prompt_label.setText("未点中构件，请点击源构件或目标构件")
                    return
                if self._pending_member_id is None:
                    self._pending_member_id = member_id
                    self.canvas.set_selected_items([("member", member_id)])
                    self.prompt_label.setText(f"已吸取源构件 {member_id} 属性，请点击目标构件")
                else:
                    cnt = match_member_properties(sess, self._pending_member_id, [member_id])
                    if cnt > 0:
                        self._finish_edit(f"格式刷已将 {self._pending_member_id} 属性赋予 {member_id}")
        except Exception as exc:
            self._pending_member_id = None
            self.prompt_label.setText(f"修改命令异常: {exc}")

    # ------------------------------------------------------------------
    # Quick Model Operations & Underlay Candidate Actions
    # ------------------------------------------------------------------
    def auto_generate_slabs(self) -> list[str]:
        try:
            sess = self._active_session()
            thick_m = max(0.05, float(self.thickness_spin.value()) / 1000.0)
            created = auto_generate_slabs_on_plane(
                sess, self._active_plane, thickness_m=thick_m, material_id="C30"
            )
            if created:
                self._finish_edit(
                    f"已自动识别封闭跨并生成 {len(created)} 块楼板 (厚 {int(thick_m * 1000)} mm)"
                )
            else:
                self.prompt_label.setText("当前平面未发现尚未生板的封闭梁/墙房间")
            return created
        except Exception as exc:
            self.prompt_label.setText(f"自动生成楼板失败: {exc}")
            return []

    def infill_selected_bay_or_beams(self) -> list[str]:
        try:
            sess = self._active_session()
            sec = self.section_combo.currentText().strip() or "H350x175x7x11"
            div = self.infill_div_combo.currentData()
            n_div = int(div) if div is not None else 3
            mids = [oid for t, oid in self._selected_items if t == "member"]
            aids = [oid for t, oid in self._selected_items if t == "area"]
            if len(mids) >= 2:
                created = infill_secondary_beams_between_members(
                    sess, self._active_plane, mids[0], mids[1],
                    n_divisions=n_div, section_spec=sec, pin_ends=True,
                )
                self._finish_edit(f"已在选定双梁间 {n_div} 等分生成 {len(created)} 段次梁")
                return created
            if aids:
                node_map = {n.id: n for n in sess.model.nodes}
                area = next((a for a in sess.model.areas if a.id == aids[0]), None)
                if area is not None:
                    poly = [
                        self._active_plane.project_point(node_map[nid].xyz)
                        for nid in area.node_ids
                        if nid in node_map
                    ]
                    created = auto_infill_secondary_beams_in_bay(
                        sess, self._active_plane, poly,
                        n_divisions=int(div) if div is not None else None,
                        max_spacing_m=2.8, section_spec=sec, pin_ends=True, along_short_span=True,
                    )
                    self._finish_edit(f"已在选定板跨 {n_div} 等分生成 {len(created)} 段次梁")
                    return created
            self.prompt_label.setText("请先选中 2 根平行边界梁或 1 块楼板，或切换至「跨内布次梁」框选")
            return []
        except Exception as exc:
            self.prompt_label.setText(f"次梁等分布置失败: {exc}")
            return []

    def align_beams_top(self) -> None:
        try:
            sess = self._active_session()
            mids = [oid for kind, oid in self._selected_items if kind == "member"]
            changed = align_beams_cardinal_point(sess, mids or None, cardinal_point=8)
            if changed <= 0:
                self.prompt_label.setText("当前目标梁已全部保持顶中心平齐 (cardinal_point=8)")
                return
            self._finish_edit(f"已将 {changed} 根梁设为顶面平齐 (cardinal_point=8)")
        except Exception as exc:
            QMessageBox.critical(self, "梁顶平齐失败", str(exc))

    def _finish_edit(
        self,
        note: str,
        *,
        fit: bool = False,
        sync_std_floor: bool = True,
    ) -> None:
        if (
            sync_std_floor
            and self._edit_session is not None
            and self._active_plane.story_no is not None
            and len(self._active_plane.linked_story_names) > 1
        ):
            synced = sync_standard_floor(
                self._edit_session,
                self._active_plane.story_no,
                coalesce_with_last_edit=True,
            )
            if synced > 0:
                self._model = self._edit_session.model
                note = f"{note}（已同步至同标准层其余 {synced} 层）"
        if self._edit_session is not None:
            self._model = self._edit_session.model
        self.prompt_label.setText(note)
        self.modelMutated.emit(note)
        self.sync_from_model(self._model, self._edit_session, fit_view=fit)

    def detect_underlay_candidates(self) -> Any:
        if self._underlay is None:
            self.prompt_label.setText("请先导入 DXF / PDF 底图后再识别柱墙")
            return None
        from structai.viewer.layout2d.underlay_detect import detect_columns_and_walls_from_underlay

        proposal = detect_columns_and_walls_from_underlay(self._underlay)
        self._candidate_proposal = proposal
        self.canvas.set_candidate_proposal(proposal)
        self.prompt_label.setText(
            f"已识别候选构件：{len(proposal.columns)} 根柱, {len(proposal.walls)} 段墙"
            "（青色虚线预览，点「写入模型」确认）"
        )
        return proposal

    def accept_detected_candidates(self) -> dict[str, list[str]]:
        proposal = getattr(self, "_candidate_proposal", None)
        if proposal is None:
            return {"columns": [], "walls": []}
        from structai.viewer.layout2d.underlay_detect import apply_detected_candidates

        sess = self._active_session()
        res = apply_detected_candidates(sess, self._active_plane, proposal)
        self._candidate_proposal = None
        self.canvas.set_candidate_proposal(None)
        self._finish_edit(
            f"已接受并写入 {len(res['columns'])} 根柱、{len(res['walls'])} 段剪力墙",
            fit=False,
        )
        return res

    def clear_detected_candidates(self) -> None:
        self._candidate_proposal = None
        self.canvas.set_candidate_proposal(None)
        self.prompt_label.setText("已清除候选构件预览")

    def open_wall_load_assign_dialog(self) -> tuple[int, int] | None:
        if self._underlay is None:
            self._on_load_underlay_dialog()
        if self._underlay is None:
            self.prompt_label.setText("请先导入 DXF / PDF 底图后再执行建筑墙自动导荷")
            return None
        from structai.viewer.layout2d.wall_load_assigner import apply_arch_wall_load_plan
        from structai.viewer.layout2d.wall_load_dialog import WallLoadAssignDialog

        try:
            sess = self._active_session()
            dlg = WallLoadAssignDialog(
                sess.model,
                self._underlay,
                self._active_plane,
                on_preview=self.canvas.set_wall_load_preview,
                light_theme=self._light_theme,
                parent=self,
            )
            accepted = dlg.exec() == QDialog.DialogCode.Accepted
            self.canvas.set_wall_load_preview(None)
            if not accepted:
                return None
            plan, cfg = dlg.result_payload()
            if plan is None or cfg is None:
                return None
            n_beam, n_slab = apply_arch_wall_load_plan(sess, self._active_plane, plan, cfg)
            self._finish_edit(
                f"已自动生成建筑墙荷载：梁上 {n_beam} 段、板上 {n_slab} 段"
                f"（总重 {plan.total_weight_kn:.1f} kN）",
                fit=False,
            )
            return (n_beam, n_slab)
        except Exception as exc:
            self.canvas.set_wall_load_preview(None)
            QMessageBox.critical(self, "建筑墙自动导荷失败", str(exc))
            return None


__all__ = [
    "Layout2DPanel",
    "UnderlayDrawerWidget",
    "_BatchSecondaryBeamDialog",
    "_QuickGridDialog",
    "_RAIL_DRAW_SPECS",
    "_RAIL_MODIFY_SPECS",
    "_TOOL_PROMPTS",
    "_TOOL_SPECS",
    "_pair_widget",
    "make_blank_usm_model",
]
