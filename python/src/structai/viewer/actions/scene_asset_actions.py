"""Architectural scene asset (.3dm / .glb / .obj / .stl / Rhino 9) management and VTK overlay."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import numpy as np
import pyvista as pv
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from structai.usm import SceneAsset


class SceneAssetActionsMixin:
    """Mixin providing scene asset import, Rhino live bridge dialog, transforms, and VTK overlay."""

    def _scene_assets_base_dir(self) -> Path | None:
        if self._model_path is not None:
            return self._model_path.parent
        if hasattr(self, "get_project_output_dir"):
            try:
                out_dir = self.get_project_output_dir()
                if out_dir is not None and str(out_dir).strip():
                    return Path(out_dir)
            except Exception:
                pass
        return None

    def _scene_assets_storage_dir(self) -> Path:
        raw_stem = (
            self._model_path.stem
            if self._model_path is not None
            else (
                (self._model.meta.project if self._model is not None else "")
                or "structai_model"
            )
        )
        stem = re.sub(r'[<>:"/\\|?*]+', "_", str(raw_stem)).strip() or "structai_model"
        base_dir = self._scene_assets_base_dir()
        if base_dir is not None:
            return base_dir / f"{stem}_assets"
        return Path("output") / f"{stem}_assets"

    @staticmethod
    def _format_scene_asset_import_summary(asset: SceneAsset, report: dict[str, Any]) -> str:
        missing = int(report.get("breps_missing_render_mesh", 0) or 0)
        summary = (
            f"已导入建筑场景 '{asset.name}' ({asset.id}) "
            f"[{asset.source_format.upper()} | {asset.triangle_count} 三角面 | "
            f"碰撞={asset.collision}] -> {asset.asset_path}"
        )
        if missing > 0:
            summary += (
                f" | 警告: {missing} 个 Brep 缺少缓存渲染网格，"
                "建议在 Rhino 中切换到 Shaded 模式保存后重导，或使用“从 Rhino 9 导入...”"
            )
        return summary

    def _sync_scene_assets_after_mutation(
        self,
        note: str,
        *,
        select_id: str | None = None,
    ) -> None:
        if self._model is None:
            return
        if self.edit_session is not None:
            if self.edit_session.model is not self._model:
                self.edit_session.model.scene_assets = [
                    a.model_copy(deep=True) for a in self._model.scene_assets
                ]
            self.edit_session._saved_evicted = True
        if hasattr(self, "_update_window_title"):
            self._update_window_title()
        if hasattr(self, "scene_assets_panel") and self.scene_assets_panel is not None:
            self.scene_assets_panel.sync_from_model(self._model, select_id=select_id)
        if hasattr(self, "_refresh_scene_assets_vtk_overlay"):
            self._refresh_scene_assets_vtk_overlay()
        if hasattr(self, "walkthrough_widget") and self.walkthrough_widget is not None:
            self.walkthrough_widget.set_model(
                self._model,
                case_name=self._options.case_name,
                base_dir=self._scene_assets_base_dir(),
            )
        if getattr(self, "_copilot_controller", None) is not None:
            self._copilot_controller.get_context_snapshot()
        self.log_message(note)

    def _refresh_scene_assets_vtk_overlay(self) -> None:
        """Render visible architectural scene assets as pickable VTK overlay meshes."""
        plotter = getattr(self, "plotter", None)
        if plotter is None:
            return

        to_remove = set(self._scene_asset_actors)
        renderer = getattr(plotter, "renderer", None)
        actors_map = getattr(renderer, "actors", None)
        if isinstance(actors_map, dict):
            for name in list(actors_map.keys()):
                if str(name).startswith("scene_asset_"):
                    to_remove.add(str(name))
        for actor_name in to_remove:
            try:
                plotter.remove_actor(actor_name, render=False)
            except Exception:
                pass
        self._scene_asset_actors.clear()
        self._scene_asset_bounds.clear()

        if (
            self._model is None
            or not self._show_scene_assets_overlay
            or not self._model.scene_assets
        ):
            try:
                plotter.render()
            except Exception:
                pass
            return

        from structai.export.scene_assets import (
            read_glb_triangles_and_colors_yup,
            resolve_scene_asset_path,
        )

        base_dir = self._scene_assets_base_dir()
        for asset in self._model.scene_assets:
            if not asset.visible:
                continue
            try:
                resolved = resolve_scene_asset_path(asset.asset_path, base_dir=base_dir)
                if not resolved.is_file():
                    continue
                cache_key = (str(resolved), float(resolved.stat().st_mtime))
                cached = self._scene_asset_mesh_cache.get(cache_key)
                if cached is None or len(cached) != 3:
                    cached = read_glb_triangles_and_colors_yup(resolved)
                    self._scene_asset_mesh_cache[cache_key] = cached
                verts_yup, tris, face_rgba = cached
                if len(verts_yup) == 0 or len(tris) == 0:
                    continue

                # glTF Y-up -> USM Z-up: x = vx, y = -vz, z = vy
                pts = np.column_stack(
                    (verts_yup[:, 0], -verts_yup[:, 2], verts_yup[:, 1])
                ).astype(np.float64)
                scale = float(asset.scale)
                if abs(scale - 1.0) > 1e-12:
                    pts *= scale
                angle_rad = math.radians(float(asset.rotation_z_deg))
                if abs(angle_rad) > 1e-12:
                    c = math.cos(angle_rad)
                    s = math.sin(angle_rad)
                    rx = pts[:, 0] * c - pts[:, 1] * s
                    ry = pts[:, 0] * s + pts[:, 1] * c
                    pts[:, 0] = rx
                    pts[:, 1] = ry
                ox, oy, oz = asset.offset_xyz
                pts[:, 0] += float(ox)
                pts[:, 1] += float(oy)
                pts[:, 2] += float(oz)

                self._scene_asset_bounds[asset.id] = (
                    float(pts[:, 0].min()),
                    float(pts[:, 0].max()),
                    float(pts[:, 1].min()),
                    float(pts[:, 1].max()),
                    float(pts[:, 2].min()),
                    float(pts[:, 2].max()),
                )

                n_tris = int(tris.shape[0])
                faces = np.hstack(
                    (np.full((n_tris, 1), 3, dtype=np.int64), tris.astype(np.int64))
                ).ravel()
                poly = pv.PolyData(pts.astype(np.float32), faces)

                rgba = np.array(face_rgba, dtype=np.uint8, copy=True)
                asset_opacity = float(asset.opacity)
                if asset_opacity < 0.999 or len(self._model.members) > 0 or len(self._model.areas) > 0:
                    max_alpha = 0.85 if asset_opacity >= 0.999 else asset_opacity
                    cap_alpha = int(round(255.0 * min(asset_opacity, max_alpha)))
                    if asset_opacity < 0.999:
                        scaled_a = np.round(rgba[:, 3].astype(np.float64) * asset_opacity)
                    else:
                        scaled_a = np.minimum(rgba[:, 3].astype(np.float64), float(cap_alpha))
                    rgba[:, 3] = np.clip(scaled_a, 15.0, 255.0).astype(np.uint8)
                poly.cell_data["RGBA"] = rgba

                actor_name = f"scene_asset_{asset.id}"
                plotter.add_mesh(
                    poly,
                    name=actor_name,
                    scalars="RGBA",
                    rgba=True,
                    smooth_shading=False,
                    pickable=True,
                    reset_camera=False,
                )
                self._scene_asset_actors.append(actor_name)
            except Exception as exc:
                self.log_message(f"场景配景叠加渲染跳过 ({asset.id}): {exc}")

        if (
            self._scene_asset_actors
            and len(self._model.nodes) == 0
            and len(self._model.members) == 0
            and len(self._model.areas) == 0
        ):
            try:
                plotter.view_isometric()
                plotter.reset_camera()
                self._camera_initialized = True
            except Exception:
                pass

        if any(otype == "scene_asset" for otype, _ in getattr(self, "_selected_objects", [])):
            self._render_selection_highlights()
        else:
            try:
                plotter.render()
            except Exception:
                pass

    def import_scene_asset_file(
        self,
        input_path: str | Path,
        *,
        name: str | None = None,
        category: str = "facade",
        collision: str = "none",
        offset_xyz: tuple[float, float, float] = (0.0, 0.0, 0.0),
        rotation_z_deg: float = 0.0,
        scale: float = 1.0,
        opacity: float = 1.0,
        z_up: bool = True,
    ) -> tuple[Any, dict[str, Any]]:
        """Convert/copy a 3D architectural file and mount it onto ``self._model.scene_assets``."""
        if self._model is None:
            raise RuntimeError("No USM model loaded.")

        from structai.export import import_scene_asset_to_usm

        asset, report = import_scene_asset_to_usm(
            self._model,
            input_path,
            assets_dir=self._scene_assets_storage_dir(),
            base_dir=self._scene_assets_base_dir(),
            name=name,
            category=category,
            collision=collision,
            offset_xyz=offset_xyz,
            rotation_z_deg=rotation_z_deg,
            scale=scale,
            opacity=opacity,
            z_up=z_up,
        )
        summary = self._format_scene_asset_import_summary(asset, report)
        self._sync_scene_assets_after_mutation(summary, select_id=asset.id)
        return asset, report

    def _start_import_scene_asset(
        self,
        input_path: str | Path,
        *,
        show_popup: bool = True,
    ) -> None:
        if self._model is None:
            if show_popup and not getattr(self, "_headless", False):
                QMessageBox.information(self, "导入建筑场景", "请先打开或新建结构 USM 模型。")
            return

        src = Path(input_path)
        assets_dir = self._scene_assets_storage_dir()
        base_dir = self._scene_assets_base_dir()
        model_snap = self._model.model_copy(
            update={"scene_assets": [a.model_copy(deep=True) for a in self._model.scene_assets]}
        )

        def _task(token: Any) -> tuple[SceneAsset, dict[str, Any]]:
            from structai.export import import_scene_asset_to_usm

            token.raise_if_cancelled()
            asset, report = import_scene_asset_to_usm(
                model_snap,
                src,
                assets_dir=assets_dir,
                base_dir=base_dir,
            )
            token.raise_if_cancelled()
            return asset, report

        def _done(payload: tuple[SceneAsset, dict[str, Any]]) -> None:
            if self._model is None:
                return
            asset, report = payload
            existing_ids = {a.id for a in self._model.scene_assets}
            if asset.id in existing_ids:
                idx = 1
                while f"SA{idx}" in existing_ids:
                    idx += 1
                asset = asset.model_copy(update={"id": f"SA{idx}"})
            self._model.scene_assets.append(asset)
            summary = self._format_scene_asset_import_summary(asset, report)
            self._sync_scene_assets_after_mutation(summary, select_id=asset.id)
            if hasattr(self, "_open_rail_page"):
                self._open_rail_page("scene", drawer_open=True)
            self.statusBar().showMessage(f"已导入建筑场景: {asset.name}", 5000)

            missing = int(report.get("breps_missing_render_mesh", 0) or 0)
            if show_popup and not getattr(self, "_headless", False):
                if missing > 0:
                    QMessageBox.warning(
                        self,
                        "导入建筑场景（部分 Brep 缺少渲染网格）",
                        f"已导入 '{asset.name}'（{asset.triangle_count} 三角面）。\n\n"
                        f"检测到 {missing} 个 Brep/Extrusion 缺少缓存渲染网格而被跳过。\n"
                        "建议在 Rhino 9 中切换到 Shaded 视图并保存 .3dm 后重新导入，"
                        "或使用“从 Rhino 9 导入...”实时网格化导出。",
                    )
                else:
                    QMessageBox.information(
                        self,
                        "导入建筑场景成功",
                        f"已挂载 '{asset.name}' ({asset.id})\n"
                        f"格式={asset.source_format.upper()} | 三角面={asset.triangle_count}",
                    )

        def _failed(error: str) -> None:
            self.log_message(f"Scene asset import failed ({src.name}): {error}")
            if show_popup and not getattr(self, "_headless", False):
                QMessageBox.critical(self, "导入建筑场景失败", error)

        self._launch_background_task(f"Import Scene ({src.name})", _task, _done, _failed)

    def _on_import_scene_asset_dialog(self) -> None:
        if self._model is None:
            if not getattr(self, "_headless", False):
                QMessageBox.information(self, "导入建筑场景", "当前未加载结构模型，请先打开或新建 USM。")
            return
        start_dir = str(self._model_path.parent) if self._model_path is not None else ""
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "导入游戏场景 / Rhino 模型",
            start_dir,
            "3D 场景与 Rhino 模型 (*.3dm *.glb *.obj *.stl);;"
            "Rhino 3DM (*.3dm);;"
            "glTF 2.0 (*.glb);;"
            "Wavefront OBJ (*.obj);;"
            "STL 网格 (*.stl)",
        )
        if not path_str:
            return
        self._start_import_scene_asset(Path(path_str), show_popup=True)

    def _on_import_rhino_scene_dialog(self) -> Any:
        if self._model is None:
            if not getattr(self, "_headless", False):
                QMessageBox.information(self, "从 Rhino 9 导入", "当前未加载结构模型，请先打开或新建 USM。")
            return None

        from structai.runners.rhino_bridge import build_export_scene_asset_csharp_script

        dlg = QDialog(self)
        dlg.setWindowTitle("从 Rhino 9 导入建筑场景")
        dlg.resize(620, 440)
        root = QVBoxLayout(dlg)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        hint = QLabel(
            "配置目标 GLB 路径与网格质量，复制下方 C# 脚本在 Rhino 9 ScriptEditor "
            "（或通过 Rhino AI Copilot）运行后，点击“已完成导出，立即挂载该 GLB”。",
            dlg,
        )
        hint.setWordWrap(True)
        root.addWidget(hint)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        path_row = QWidget(dlg)
        path_row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        path_hbox = QHBoxLayout(path_row)
        path_hbox.setContentsMargins(0, 0, 0, 0)
        path_hbox.setSpacing(6)

        default_glb = self._scene_assets_storage_dir() / "rhino_scene.glb"
        path_edit = QLineEdit(str(default_glb), path_row)
        path_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        browse_btn = QPushButton("浏览...", path_row)
        path_hbox.addWidget(path_edit, stretch=1)
        path_hbox.addWidget(browse_btn)
        form.addRow("目标 GLB 路径:", path_row)

        selected_check = QCheckBox("仅导出 Rhino 当前选中对象", dlg)
        form.addRow("", selected_check)

        quality_combo = QComboBox(dlg)
        quality_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        quality_combo.addItem("粗糙 (coarse - 轻量漫游)", "coarse")
        quality_combo.addItem("标准 (standard - 推荐)", "standard")
        quality_combo.addItem("精细 (fine - 高精度曲面)", "fine")
        quality_combo.setCurrentIndex(1)
        form.addRow("网格质量:", quality_combo)

        root.addLayout(form)

        script_edit = QPlainTextEdit(dlg)
        script_edit.setReadOnly(True)
        script_edit.setMinimumHeight(170)
        root.addWidget(script_edit, stretch=1)

        def _refresh_script() -> None:
            target_str = path_edit.text().strip() or str(default_glb)
            quality = str(quality_combo.currentData() or "standard")
            try:
                code = build_export_scene_asset_csharp_script(
                    target_str,
                    selected_only=bool(selected_check.isChecked()),
                    quality=quality,
                )
            except Exception as exc:
                code = f"// 生成脚本失败: {exc}"
            script_edit.setPlainText(code)

        def _on_browse() -> None:
            picked, _ = QFileDialog.getSaveFileName(
                dlg,
                "选择 Rhino 导出目标 GLB 路径",
                path_edit.text().strip() or str(default_glb),
                "glTF 2.0 (*.glb)",
            )
            if picked:
                if not picked.lower().endswith(".glb"):
                    picked += ".glb"
                path_edit.setText(picked)

        def _on_copy_script() -> None:
            clipboard = QApplication.clipboard()
            if clipboard is not None:
                clipboard.setText(script_edit.toPlainText())
            self.log_message("已复制 Rhino 9 场景导出 C# 脚本到剪贴板。")

        def _on_attach_glb() -> None:
            glb_path = Path(path_edit.text().strip())
            if not glb_path.is_file():
                QMessageBox.warning(
                    dlg,
                    "未找到 GLB 文件",
                    f"尚未检测到导出文件：\n{glb_path}\n\n请先在 Rhino 9 中运行脚本生成该 GLB。",
                )
                return
            try:
                asset, _report = self.import_scene_asset_file(
                    glb_path,
                    name=glb_path.stem,
                )
                self._on_scene_asset_updated(asset.id, {"source_format": "rhino_live"})
                if hasattr(self, "_open_rail_page"):
                    self._open_rail_page("scene", drawer_open=True)
                dlg.accept()
            except Exception as exc:
                QMessageBox.critical(dlg, "挂载 GLB 失败", str(exc))

        browse_btn.clicked.connect(_on_browse)
        path_edit.textChanged.connect(_refresh_script)
        selected_check.toggled.connect(_refresh_script)
        quality_combo.currentIndexChanged.connect(_refresh_script)
        _refresh_script()

        btn_row = QHBoxLayout()
        copy_btn = QPushButton("复制 Rhino C# 脚本", dlg)
        copy_btn.clicked.connect(_on_copy_script)
        attach_btn = QPushButton("已完成导出，立即挂载该 GLB", dlg)
        attach_btn.clicked.connect(_on_attach_glb)
        close_btn = QPushButton("关闭", dlg)
        close_btn.clicked.connect(dlg.reject)
        btn_row.addWidget(copy_btn)
        btn_row.addWidget(attach_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

        if not getattr(self, "_headless", False):
            dlg.exec()
        return dlg

    def _resolve_target_scene_asset_ids(
        self, asset_ids: list[str] | None = None
    ) -> list[str]:
        if self._model is None:
            return []
        existing = {a.id for a in self._model.scene_assets}
        if asset_ids is not None:
            return [aid for aid in asset_ids if aid in existing]
        selected = [
            oid
            for otype, oid in getattr(self, "_selected_objects", [])
            if otype == "scene_asset" and oid in existing
        ]
        if selected:
            return selected
        panel = getattr(self, "scene_assets_panel", None)
        if panel is not None and hasattr(panel, "selected_asset_id"):
            pid = panel.selected_asset_id()
            if pid and pid in existing:
                return [pid]
        return []

    def set_scene_drag_move_mode(self, enabled: bool) -> None:
        """Toggle interactive 3D viewport XY drag-move mode for scene blocks."""
        self._scene_drag_mode = bool(enabled)
        panel = getattr(self, "scene_assets_panel", None)
        if panel is not None and hasattr(panel, "set_drag_move_checked"):
            panel.set_drag_move_checked(self._scene_drag_mode)
        if self._scene_drag_mode:
            msg = "已开启体块 3D 拖拽移动：左键按住体块拖动即可移动 (按住 Ctrl 可上下调整 Z，Esc 退出)。"
        else:
            msg = "已退出体块 3D 拖拽移动模式。"
        self.log_message(msg)

    def move_selected_scene_assets(
        self,
        dx: float,
        dy: float,
        dz: float = 0.0,
        *,
        asset_ids: list[str] | None = None,
    ) -> int:
        """Translate selected scene asset(s) by ``(dx, dy, dz)`` meters."""
        if self._model is None:
            return 0
        targets = set(self._resolve_target_scene_asset_ids(asset_ids))
        if not targets:
            self.log_message("未选中可移动的场景体块。")
            return 0

        moved = 0
        last_id: str | None = None
        for idx, existing in enumerate(self._model.scene_assets):
            if existing.id not in targets:
                continue
            ox, oy, oz = existing.offset_xyz
            new_offset = (
                round(float(ox) + float(dx), 4),
                round(float(oy) + float(dy), 4),
                round(float(oz) + float(dz), 4),
            )
            self._model.scene_assets[idx] = existing.model_copy(
                update={"offset_xyz": new_offset}
            )
            moved += 1
            last_id = existing.id

        if moved > 0:
            self._sync_scene_assets_after_mutation(
                f"已移动 {moved} 个场景体块 (ΔX={dx:+.2f}m, ΔY={dy:+.2f}m, ΔZ={dz:+.2f}m).",
                select_id=last_id,
            )
        return moved

    def rotate_selected_scene_assets(
        self,
        delta_deg: float,
        *,
        asset_ids: list[str] | None = None,
    ) -> int:
        """Rotate selected scene asset(s) around Z by ``delta_deg`` degrees."""
        if self._model is None:
            return 0
        targets = set(self._resolve_target_scene_asset_ids(asset_ids))
        if not targets:
            self.log_message("未选中可旋转的场景体块。")
            return 0

        rotated = 0
        last_id: str | None = None
        for idx, existing in enumerate(self._model.scene_assets):
            if existing.id not in targets:
                continue
            raw_deg = (float(existing.rotation_z_deg) + float(delta_deg)) % 360.0
            if raw_deg > 180.0:
                raw_deg -= 360.0
            self._model.scene_assets[idx] = existing.model_copy(
                update={"rotation_z_deg": round(raw_deg, 3)}
            )
            rotated += 1
            last_id = existing.id

        if rotated > 0:
            self._sync_scene_assets_after_mutation(
                f"已旋转 {rotated} 个场景体块 ({delta_deg:+.1f}°).",
                select_id=last_id,
            )
        return rotated

    def delete_selected_scene_assets(
        self, *, asset_ids: list[str] | None = None
    ) -> int:
        """Delete selected or explicit scene asset(s) from the model."""
        if self._model is None:
            return 0
        targets = set(self._resolve_target_scene_asset_ids(asset_ids))
        if not targets:
            self.log_message("未选中可删除的场景体块。")
            return 0

        kept = []
        removed_names: list[str] = []
        for existing in self._model.scene_assets:
            if existing.id in targets:
                removed_names.append(existing.name)
            else:
                kept.append(existing)
        if not removed_names:
            return 0

        self._model.scene_assets = kept
        remaining_sel = [
            (otype, oid)
            for otype, oid in getattr(self, "_selected_objects", [])
            if not (otype == "scene_asset" and oid in targets)
        ]
        if remaining_sel != getattr(self, "_selected_objects", []):
            if remaining_sel and hasattr(self, "set_selection"):
                self.set_selection(remaining_sel, append=False)
            elif hasattr(self, "clear_selection"):
                self.clear_selection()

        note = (
            f"已删除场景体块 '{removed_names[0]}'."
            if len(removed_names) == 1
            else f"已删除 {len(removed_names)} 个场景体块。"
        )
        self._sync_scene_assets_after_mutation(note, select_id=None)
        return len(removed_names)

    def clear_generated_scene_assets(self) -> int:
        """Remove all procedurally generated ``[环境]`` / ``[配景]`` scene blocks."""
        if self._model is None:
            return 0
        gen_ids = [
            a.id
            for a in self._model.scene_assets
            if a.name.startswith("[环境]") or a.name.startswith("[配景]")
        ]
        if not gen_ids:
            self.log_message("当前模型没有 AI 生成的周边环境体块。")
            return 0
        return self.delete_selected_scene_assets(asset_ids=gen_ids)

    def _on_scene_asset_selected_in_panel(self, asset_id: str) -> None:
        if not asset_id or self._model is None:
            return
        if any(a.id == asset_id for a in self._model.scene_assets) and hasattr(self, "set_selection"):
            self.set_selection([("scene_asset", asset_id)], append=False)

    def _on_scene_asset_updated(self, asset_id: str, updates: dict[str, Any]) -> None:
        if self._model is None or not asset_id or not updates:
            return
        for idx, existing in enumerate(self._model.scene_assets):
            if existing.id != asset_id:
                continue
            merged = existing.model_dump()
            merged.update(updates)
            updated = SceneAsset.model_validate(merged)
            self._model.scene_assets[idx] = updated
            if not updated.visible:
                remaining_sel = [
                    (otype, oid)
                    for otype, oid in getattr(self, "_selected_objects", [])
                    if not (otype == "scene_asset" and oid == asset_id)
                ]
                if len(remaining_sel) != len(getattr(self, "_selected_objects", [])):
                    if remaining_sel and hasattr(self, "set_selection"):
                        self.set_selection(remaining_sel, append=False)
                    elif hasattr(self, "clear_selection"):
                        self.clear_selection()
            self._sync_scene_assets_after_mutation(
                f"已更新建筑场景 '{updated.name}' ({updated.id}).",
                select_id=updated.id,
            )
            return

    def _on_scene_asset_removed(self, asset_id: str) -> None:
        self.delete_selected_scene_assets(asset_ids=[asset_id])

    def _on_scene_overlay_toggled(self, enabled: bool) -> None:
        self._show_scene_assets_overlay = bool(enabled)
        if hasattr(self, "_refresh_scene_assets_vtk_overlay"):
            self._refresh_scene_assets_vtk_overlay()


__all__ = ["SceneAssetActionsMixin"]
