"""Keyboard, pick-event dispatch, and drag-and-drop file loading actions."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLineEdit,
    QPlainTextEdit,
    QTextEdit,
)

from structai.usm import load_usm
from structai.viewer.control_sync import _import_optional
from structai.viewer.state import PickEvent


class WindowIoActionsMixin:
    """Mixin handling keyboard shortcuts, pick inspector updates, and drag/drop file loading."""

    def _is_text_input_focused(self) -> bool:
        fw = QApplication.focusWidget()
        if fw is None:
            return False
        if isinstance(fw, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox)):
            return True
        if isinstance(fw, QComboBox) and fw.isEditable():
            return True
        return False

    def _handle_viewer_key_press(self, event: Any) -> bool:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            if getattr(self, "_scene_drag_mode", False) and hasattr(self, "set_scene_drag_move_mode"):
                self.set_scene_drag_move_mode(False)
            self.clear_selection()
            return True

        if self._is_text_input_focused():
            return False

        selected = list(getattr(self, "_selected_objects", []) or [])
        sa_ids = [oid for otype, oid in selected if otype == "scene_asset" and oid]

        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if sa_ids and hasattr(self, "delete_selected_scene_assets"):
                self.delete_selected_scene_assets(asset_ids=sa_ids)
                return True
            if selected:
                aids = [oid for otype, oid in selected if otype == "area" and oid]
                mids = [oid for otype, oid in selected if otype == "member" and oid]
                nids = [oid for otype, oid in selected if otype == "node" and oid]
                deleted_any = False
                if aids and hasattr(self, "delete_selected_areas"):
                    deleted_any = bool(self.delete_selected_areas(area_ids=aids)) or deleted_any
                if mids and hasattr(self, "delete_selected_members"):
                    deleted_any = bool(self.delete_selected_members(member_ids=mids)) or deleted_any
                if not deleted_any and nids and hasattr(self, "delete_selected_nodes"):
                    deleted_any = bool(self.delete_selected_nodes(node_ids=nids))
                if deleted_any:
                    return True

        if sa_ids and hasattr(self, "move_selected_scene_assets"):
            shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            panel = getattr(self, "scene_assets_panel", None)
            base_step = (
                float(panel.nudge_step_spin.value())
                if panel is not None and hasattr(panel, "nudge_step_spin")
                else 1.0
            )
            step = 0.2 if shift_held else max(0.05, base_step)
            nudge_map = {
                Qt.Key.Key_Left: (-step, 0.0, 0.0),
                Qt.Key.Key_Right: (step, 0.0, 0.0),
                Qt.Key.Key_Up: (0.0, step, 0.0),
                Qt.Key.Key_Down: (0.0, -step, 0.0),
                Qt.Key.Key_PageUp: (0.0, 0.0, step),
                Qt.Key.Key_PageDown: (0.0, 0.0, -step),
            }
            if key in nudge_map:
                dx, dy, dz = nudge_map[key]
                self.move_selected_scene_assets(dx, dy, dz, asset_ids=sa_ids)
                return True

        return False

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
        if self._handle_viewer_key_press(event):
            return
        super().keyPressEvent(event)

    def handle_pick_event(self, event: PickEvent, *, multi: bool = False) -> None:
        """Update the Inspector dock, selection set, and status bar from a ``PickEvent``."""
        self._last_pick = event
        if event.object_type == "none":
            if not multi:
                self._selected_object = None
                self._selected_objects = []
                self._update_selection_badge()
                for lbl in self.pick_labels.values():
                    lbl.setText("-")
                if hasattr(self, "floating_inspector"):
                    self.floating_inspector.set_context_kind("none")
                    self.floating_inspector.hide_card()
                if hasattr(self, "inspector_panel"):
                    self.inspector_panel.clear_selection()
                if getattr(self, "_copilot_controller", None) is not None:
                    self._copilot_controller.get_context_snapshot()
            return
        key = (event.object_type, event.object_id)
        if multi:
            if key in self._selected_objects:
                self._selected_objects.remove(key)
            else:
                self._selected_objects.append(key)
        else:
            self._selected_objects = [key]
        self._selected_object = self._selected_objects[-1] if self._selected_objects else None
        self._update_selection_badge()

        if hasattr(self, "results_table_panel"):
            mids = [oid for otype, oid in self._selected_objects if otype == "member"]
            self.results_table_panel.select_members(mids)
        if hasattr(self, "layout2d_panel"):
            self.layout2d_panel.set_selected_items(self._selected_objects)
        if (
            event.object_type == "scene_asset"
            and event.object_id
            and hasattr(self, "scene_assets_panel")
            and self.scene_assets_panel is not None
        ):
            self.scene_assets_panel.select_asset(event.object_id, emit_signal=False)
        if event.object_type == "node" and event.object_id and hasattr(self, "workbench_panel"):
            wp = self.workbench_panel
            node = (
                next((n for n in self._model.nodes if n.id == event.object_id), None)
                if self._model is not None
                else None
            )
            if node is not None:
                wp.node_x_spin.setValue(float(node.xyz[0]))
                wp.node_y_spin.setValue(float(node.xyz[1]))
                wp.node_z_spin.setValue(float(node.xyz[2]))
            if wp.pick_connect_btn.isChecked():
                first = wp.member_i_edit.text().strip()
                if not first:
                    wp.member_i_edit.setText(event.object_id)
                    self.log_message(f"连杆起点已选: {event.object_id}，请点击终点节点。")
                elif first != event.object_id:
                    wp.member_j_edit.setText(event.object_id)
                    sec = wp.edit_section_combo.currentText().strip()
                    role = str(wp.edit_role_combo.currentData() or "") or "beam"
                    try:
                        self.add_member_between(first, event.object_id, section_spec=sec, role=role)
                    except Exception as exc:
                        self.log_message(f"点选连杆失败: {exc}")
                    wp.member_i_edit.clear()
                    wp.member_j_edit.clear()

        id_text = event.object_id or "-"
        if event.label and event.label != event.object_id:
            id_text = f"{id_text} ({event.label})"
        self.pick_labels["id"].setText(id_text)
        self.pick_labels["role"].setText(event.role or event.object_type)
        self.pick_labels["story"].setText(event.story or event.group or "-")
        self.pick_labels["section"].setText(event.section_id or "-")
        self.pick_labels["material"].setText(event.material_id or "-")
        if event.world_point is not None:
            x, y, z = event.world_point
            self.pick_labels["coords"].setText(f"({x:.3f}, {y:.3f}, {z:.3f}) m")
        else:
            self.pick_labels["coords"].setText("-")

        if event.metrics:
            lines = []
            for k, v in event.metrics.items():
                lines.append(f"{k}: {v:.4g}" if isinstance(v, float) else f"{k}: {v}")
            self.pick_labels["metrics"].setText("\n".join(lines))
        else:
            self.pick_labels["metrics"].setText("-")

        if hasattr(self, "floating_inspector"):
            self.floating_inspector.set_context_kind(event.object_type)
            self.floating_inspector.show_card()
            if hasattr(self, "_reposition_overlays"):
                self._reposition_overlays()
        if hasattr(self, "inspector_panel"):
            self.inspector_panel.sync_selection(
                event,
                model=self._model,
                active_case=getattr(self._options, "case_name", "") or "",
                code_report=getattr(self, "_last_code_report", None),
            )
            if not getattr(self.inspector_panel.dc_chip, "isVisible", lambda: False)():
                dc_ratio, verdict, code_ref = self._resolve_pick_inspector_metrics(event)
                self.inspector_panel.update_selection_metrics(
                    dc_ratio=dc_ratio,
                    verdict=verdict,
                    code_ref=code_ref,
                )

        picking_mod = _import_optional("structai.viewer.picking")
        if picking_mod is not None and hasattr(picking_mod, "format_pick_summary"):
            summary = picking_mod.format_pick_summary(event)
        else:
            summary = f"{event.object_type}:{event.object_id} ({event.role})"
        self.statusBar().showMessage(summary)

        if self._ipc_bridge is not None:
            ipc_mod = _import_optional("structai.viewer.ipc")
            if ipc_mod is not None and hasattr(ipc_mod, "ViewerEvent"):
                self._publish_ipc_event(
                    ipc_mod.ViewerEvent(event_type="pick", payload=event.model_dump())
                )
        if getattr(self, "_copilot_controller", None) is not None:
            self._copilot_controller.get_context_snapshot()

    def _resolve_pick_inspector_metrics(
        self, event: PickEvent
    ) -> tuple[float | None, str, str]:
        """Extract D/C ratio, verdict, and code reference from ``event`` or ``_last_code_report``."""
        dc_ratio: float | None = None
        verdict = ""
        code_ref = ""
        metrics = event.metrics or {}

        for key in ("max_dc", "dc_ratio", "ratio", "stress_ratio"):
            raw = metrics.get(key)
            if raw is None or isinstance(raw, bool):
                continue
            try:
                val = float(raw)
            except (TypeError, ValueError):
                continue
            if math.isfinite(val):
                dc_ratio = val
                break

        for key in ("verdict", "status", "check_status"):
            raw = metrics.get(key)
            if raw is not None and str(raw).strip():
                verdict = str(raw).strip()
                break

        for key in ("code_ref", "clause", "governing_clause"):
            raw = metrics.get(key)
            if raw is not None and str(raw).strip():
                code_ref = str(raw).strip()
                break

        report = getattr(self, "_last_code_report", None)
        if report is not None and event.object_type == "member" and event.object_id:
            steel_checks = getattr(report, "steel_checks", ()) or ()
            rc_checks = getattr(report, "rc_checks", ()) or ()
            all_checks = [(chk, "GB 50017-2017") for chk in steel_checks] + [
                (chk, "GB 50010 / GB 50011") for chk in rc_checks
            ]
            for chk, default_code in all_checks:
                if getattr(chk, "member_id", None) != event.object_id:
                    continue
                if dc_ratio is None:
                    raw_ratio = getattr(chk, "governing_ratio", None)
                    if raw_ratio is not None:
                        try:
                            val = float(raw_ratio)
                            if math.isfinite(val):
                                dc_ratio = val
                        except (TypeError, ValueError):
                            pass
                if not verdict:
                    raw_st = getattr(chk, "status", "")
                    verdict = str(getattr(raw_st, "value", raw_st) or "").strip()
                if not code_ref:
                    parts = [default_code]
                    gov_case = str(getattr(chk, "governing_case", "") or "").strip()
                    if gov_case:
                        parts.append(gov_case)
                    notes = str(getattr(chk, "notes", "") or "").strip()
                    if notes:
                        parts.append(notes)
                    code_ref = " · ".join(parts)
                break

        return dc_ratio, verdict, code_ref

    def _extract_drop_paths(self, event: Any) -> list[Path]:
        mime = event.mimeData() if hasattr(event, "mimeData") else None
        if mime is None or not mime.hasUrls():
            return []
        paths: list[Path] = []
        for url in mime.urls():
            local = url.toLocalFile() if hasattr(url, "toLocalFile") else ""
            if local:
                p = Path(local)
                if p.suffix.lower() in {
                    ".usm",
                    ".json",
                    ".dxf",
                    ".pdf",
                    ".vtu",
                    ".ydb",
                    ".3dm",
                    ".glb",
                    ".obj",
                    ".stl",
                }:
                    paths.append(p)
        return paths

    def _load_dropped_underlay(self, path: Path) -> None:
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_layout2d_tab()
        widget = getattr(getattr(self, "doc_tabs", None), "layout2d_widget", None)
        if widget is None:
            widget = getattr(self, "layout2d_panel", None)
        if widget is None:
            return
        from structai.viewer.layout2d import load_underlay

        doc = load_underlay(path)
        if hasattr(widget, "set_underlay"):
            widget.set_underlay(doc, fit_view=True)
        if hasattr(widget, "underlay_drawer_btn"):
            widget.underlay_drawer_btn.setChecked(True)
        if hasattr(widget, "prompt_label"):
            widget.prompt_label.setText(
                f"已加载底图 {path.name}：{doc.segment_count} 条线段, {len(doc.layers)} 个图层"
            )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt naming
        if self._extract_drop_paths(event):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt naming
        paths = self._extract_drop_paths(event)
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        for path in paths:
            ext = path.suffix.lower()
            try:
                if ext in {".usm", ".json"}:
                    if hasattr(self, "_confirm_unsaved_changes") and not self._confirm_unsaved_changes(
                        "加载拖入工程"
                    ):
                        continue
                    self.load_model(load_usm(path), path=path, reset_filter=True)
                elif ext in {".dxf", ".pdf"}:
                    self._load_dropped_underlay(path)
                elif ext == ".vtu":
                    scalar = (
                        str(self.workbench_panel.vtu_scalar_combo.currentData() or "Mises_MPa")
                        if hasattr(self, "workbench_panel")
                        else "Mises_MPa"
                    )
                    self.load_vtu_file(path, scalar=scalar, reset_camera=True, switch_tab=True)
                elif ext == ".ydb":
                    if hasattr(self, "_confirm_unsaved_changes") and not self._confirm_unsaved_changes(
                        "导入拖入 YJK 工程"
                    ):
                        continue
                    if getattr(self, "_headless", False) or not hasattr(
                        self, "_start_import_yjk_ydb"
                    ):
                        self.import_yjk_ydb(path)
                    else:
                        self._start_import_yjk_ydb(path)
                    self._add_recent_file(path)
                elif ext in {".3dm", ".glb", ".obj", ".stl"}:
                    if self._model is None:
                        self.log_message(
                            f"请先加载结构 USM 模型，再拖入建筑场景文件 ({path.name})。"
                        )
                    elif getattr(self, "_headless", False) or not hasattr(
                        self, "_start_import_scene_asset"
                    ):
                        self.import_scene_asset_file(path)
                    else:
                        self._start_import_scene_asset(path)
            except Exception as exc:
                self.log_message(f"拖放加载失败 ({path.name}): {exc}")


__all__ = ["WindowIoActionsMixin"]
