"""Right-click context menu and edit-drawer helpers for the 3D viewport."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QMenu, QWidget

from .picking_select import _role_str


class ContextMenuMixin:
    """Context-sensitive right-click menu for structural objects and scene assets."""

    def _open_edit_section_drawer(self) -> None:
        if hasattr(self, "activity_rail") and hasattr(self.activity_rail, "set_active_page"):
            self.activity_rail.set_active_page("edit", True)
        if hasattr(self, "_on_rail_page_toggled"):
            self._on_rail_page_toggled("edit", True)

    def _show_viewport_context_menu(
        self,
        global_pos: Any,
        widget: Any = None,
        local_pos: Any = None,
    ) -> QMenu | None:
        """Build and optionally execute the 3D viewport right-click context menu."""
        target_w = (
            widget
            if widget is not None
            else getattr(getattr(self, "plotter", None), "interactor", None)
        )
        if (
            not getattr(self, "_selected_objects", [])
            and local_pos is not None
            and target_w is not None
            and not getattr(self, "_headless", False)
        ):
            try:
                dpr = float(target_w.devicePixelRatioF()) if hasattr(target_w, "devicePixelRatioF") else 1.0
                h_qt = float(target_w.height()) if hasattr(target_w, "height") else 0.0
                lx = float(local_pos.x()) if hasattr(local_pos, "x") else float(local_pos[0])
                ly = float(local_pos.y()) if hasattr(local_pos, "y") else float(local_pos[1])
                self._pick_at_display_pos(lx * dpr, (h_qt - ly) * dpr, multi=False)
            except Exception:
                pass

        parent_w = self if isinstance(self, QWidget) else None
        menu = QMenu(parent_w)
        sel = list(getattr(self, "_selected_objects", []) or [])

        if sel:
            mids = [oid for otype, oid in sel if otype == "member"]
            aids = [oid for otype, oid in sel if otype == "area"]
            sa_ids = [oid for otype, oid in sel if otype == "scene_asset"]
            has_area = bool(aids)
            has_member = bool(mids)
            has_node_or_member = any(otype in ("node", "member") for otype, _ in sel)
            has_structural = bool(mids or aids or any(otype == "node" for otype, _ in sel))

            if sa_ids:
                act_drag = menu.addAction("3D 拖拽移动体块 (XY 平面)")
                act_drag.setCheckable(True)
                act_drag.setChecked(bool(getattr(self, "_scene_drag_mode", False)))
                if hasattr(self, "set_scene_drag_move_mode"):
                    act_drag.triggered.connect(
                        lambda checked=False: self.set_scene_drag_move_mode(bool(checked))
                    )
                if hasattr(self, "rotate_selected_scene_assets"):
                    act_rot_cw = menu.addAction("顺时针旋转 15°")
                    act_rot_cw.triggered.connect(
                        lambda _checked=False, ids=sa_ids: self.rotate_selected_scene_assets(
                            -15.0, asset_ids=ids
                        )
                    )
                    act_rot_ccw = menu.addAction("逆时针旋转 15°")
                    act_rot_ccw.triggered.connect(
                        lambda _checked=False, ids=sa_ids: self.rotate_selected_scene_assets(
                            15.0, asset_ids=ids
                        )
                    )
                if hasattr(self, "_open_rail_page"):
                    act_panel = menu.addAction("在左侧场景面板编辑属性...")
                    act_panel.triggered.connect(
                        lambda _checked=False, target_id=sa_ids[-1]: (
                            self._open_rail_page("scene", drawer_open=True),
                            hasattr(self, "scene_assets_panel")
                            and self.scene_assets_panel.select_asset(target_id, emit_signal=False),
                        )
                    )
                if hasattr(self, "_on_scene_asset_updated"):
                    act_hide_sa = menu.addAction("隐藏选中体块")
                    act_hide_sa.triggered.connect(
                        lambda _checked=False, ids=sa_ids: [
                            self._on_scene_asset_updated(aid, {"visible": False}) for aid in ids
                        ]
                    )
                if hasattr(self, "delete_selected_scene_assets"):
                    act_del_sa = menu.addAction("删除选中体块 (Delete)")
                    act_del_sa.triggered.connect(
                        lambda _checked=False, ids=sa_ids: self.delete_selected_scene_assets(
                            asset_ids=ids
                        )
                    )
                if has_structural:
                    menu.addSeparator()

            if has_structural:
                if hasattr(self, "isolate_selected"):
                    act_iso = menu.addAction("隔离选中 (Isolate)")
                    act_iso.triggered.connect(lambda _checked=False: self.isolate_selected())
                if hasattr(self, "hide_selected"):
                    act_hide = menu.addAction("隐藏选中 (Hide)")
                    act_hide.triggered.connect(lambda _checked=False: self.hide_selected())
                act_same = menu.addAction("选中同截面构件")
                act_same.triggered.connect(lambda _checked=False: self.select_same_section())
                act_edit = menu.addAction("替换截面 / 指派...")
                act_edit.triggered.connect(lambda _checked=False: self._open_edit_section_drawer())

                if hasattr(self, "_on_tree_assign_load_requested"):
                    act_load = menu.addAction("施加荷载 (面/线/节点)...")
                    load_kind = "area" if has_area else "member"
                    act_load.triggered.connect(
                        lambda _checked=False, k=load_kind, m=mids, a=aids: (
                            self._on_tree_assign_load_requested(k, m, a)
                        )
                    )

                menu.addSeparator()

                if has_member and hasattr(self, "show_member_force_dialog"):
                    act_force = menu.addAction("查看内力图 (M/V/P)...")
                    act_force.triggered.connect(lambda _checked=False: self.show_member_force_dialog())

                model = getattr(self, "_model", None)
                mid_set = set(mids)
                has_column = bool(
                    model is not None
                    and mid_set
                    and any(
                        m.id in mid_set and _role_str(getattr(m, "role", "")) == "column"
                        for m in model.members
                    )
                )
                if has_column and hasattr(self, "show_column_pmm_dialog"):
                    act_pmm = menu.addAction("查看柱 PMM 曲线...")
                    act_pmm.triggered.connect(lambda _checked=False: self.show_column_pmm_dialog())

                if has_node_or_member:
                    if hasattr(self, "_on_handoff_clicked"):
                        act_handoff = menu.addAction("节点下传 (导出 Abaqus Handoff)")
                        act_handoff.triggered.connect(
                            lambda _checked=False: self._on_handoff_clicked()
                        )
                    if hasattr(self, "_on_run_abaqus_clicked"):
                        act_abaqus = menu.addAction("送 Abaqus 2025 算细部节点...")
                        act_abaqus.triggered.connect(
                            lambda _checked=False: self._on_run_abaqus_clicked()
                        )

            menu.addSeparator()

        if hasattr(self, "show_all_objects"):
            act_all = menu.addAction("显示全部构件")
            act_all.triggered.connect(lambda _checked=False: self.show_all_objects())

        opts = getattr(self, "_options", None)
        act_loads = menu.addAction("显示荷载箭头与数值")
        act_loads.setCheckable(True)
        act_loads.setChecked(bool(getattr(opts, "show_loads", False)))

        def _toggle_show_loads(_checked: bool = False) -> None:
            toggles = getattr(self, "toggle_actions", {}) or {}
            if "show_loads" in toggles:
                toggles["show_loads"].trigger()
            elif opts is not None:
                opts.show_loads = not bool(getattr(opts, "show_loads", False))
                if hasattr(self, "refresh_scene"):
                    self.refresh_scene()

        act_loads.triggered.connect(_toggle_show_loads)

        if hasattr(self, "reset_3d_view"):
            act_reset = menu.addAction("恢复 3D 全楼视图")
            act_reset.triggered.connect(lambda _checked=False: self.reset_3d_view())

        if not getattr(self, "_headless", False) and global_pos is not None:
            menu.exec(global_pos)
        return menu
