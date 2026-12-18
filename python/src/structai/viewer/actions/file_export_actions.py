"""File open, YJK/ETABS/digital-asset/walkthrough export, and analysis dialog actions."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtWidgets import QFileDialog, QMessageBox

from structai.usm import load_usm
from structai.viewer.control_sync import _call_with_supported_kwargs, _import_optional


def _format_yjk_import_summary(model: Any, report: Any, ydb_path: str | Path) -> str:
    """Format a concise summary string for an imported YJK model and results."""
    stories = int(getattr(report, "story_count", 0) or 0)
    cols = int(
        getattr(report, "column_count", sum(1 for m in model.members if m.role == "column")) or 0
    )
    beams = int(
        getattr(report, "beam_count", sum(1 for m in model.members if m.role == "beam")) or 0
    )
    slabs = int(getattr(report, "slab_count", len(model.areas)) or 0)
    loads = int(getattr(report, "load_count", 0) or 0)
    cases = len(getattr(report, "result_cases", []) or [])
    if not cases:
        cases = int(getattr(report, "result_case_count", 0) or 0)
    source = (
        getattr(report, "source", "")
        or getattr(report, "ydb_path", "")
        or str(ydb_path)
    )
    return (
        f"已导入 YJK 模型 <- {source}\n"
        f"楼层={stories}, 构件={len(model.members)} (柱={cols}, 梁={beams}), "
        f"楼板={slabs}, 荷载={loads}, 结果工况={cases}"
    )


class FileExportActionsMixin:
    """Mixin providing screenshot/model export, file open, and member dialog actions."""

    def export_screenshot(self, output_path: str | Path, *, scale: int | None = None) -> Path:
        """Save the current viewport render as a high-DPI PNG image and return its path."""
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.plotter.render()
        raw_scale = scale if scale is not None else getattr(self._options, "export_scale", 2)
        eff_scale = max(1, min(4, int(raw_scale)))
        try:
            image = np.asarray(self.plotter.screenshot(return_img=True, scale=eff_scale))
        except TypeError:
            image = np.asarray(self.plotter.screenshot(return_img=True))

        legend_mod = _import_optional("structai.viewer.legend")
        spec = self._current_legend_spec()
        if legend_mod is not None and spec is not None:
            image = legend_mod.draw_legend_pil(
                image,
                spec,
                theme=self._legend_theme(),
                position="top-right",
                top_inset=18 * eff_scale,
                bottom_inset=18 * eff_scale,
            )

        from PIL import Image as _PILImage

        _PILImage.fromarray(np.ascontiguousarray(image)).save(str(out))
        return out

    def show_member_force_dialog(self, member_id: str | None = None) -> Any:
        """Open the in-place internal force diagram & station table dialog for a member."""
        if self._model is None:
            return None
        target = member_id
        if not target:
            mids = self._selected_member_ids()
            target = mids[0] if mids else ""
        if not target:
            self.log_message("请先左键选中一根杆件，再查看原位内力图。")
            return None
        from structai.viewer.member_force_dialog import MemberForceDialog

        dlg = MemberForceDialog(self._model, target, case_name=self._options.case_name, parent=self)
        if not self._headless:
            dlg.show()
            self._member_force_dialog = dlg
        return dlg

    def show_column_pmm_dialog(self, member_id: str | None = None) -> Any:
        """Open the 4-panel P-M2-M3 interaction curve dialog for the selected column."""
        if self._model is None:
            return None
        target = member_id
        if not target:
            mids = self._selected_member_ids()
            target = mids[0] if mids else ""
        if not target:
            self.log_message("请先左键选中一根柱子，再绘制 PMM 曲线。")
            return None
        from structai.viewer.pmm_dialog import ColumnPmmDialog

        try:
            dlg = ColumnPmmDialog(self._model, target, parent=self)
        except Exception as exc:
            self.log_message(f"绘制 PMM 曲线失败: {exc}")
            return None
        if not self._headless:
            dlg.show()
            self._column_pmm_dialog = dlg
        return dlg

    def _apply_imported_yjk_params(self, raw_params: Any) -> None:
        if not raw_params:
            return
        try:
            from structai.yjk.params import YjkPreprocessParams

            base = (
                getattr(self, "_yjk_preprocess_params", None)
                or getattr(self, "_yjk_params", None)
                or YjkPreprocessParams()
            )
            base_dict = base.model_dump() if hasattr(base, "model_dump") else dict(base)
            extra = (
                raw_params.model_dump()
                if hasattr(raw_params, "model_dump")
                else dict(raw_params)
            )
            merged = YjkPreprocessParams(**{**base_dict, **extra})
            self._yjk_preprocess_params = merged
            self._yjk_params = merged
        except Exception:
            pass

    def import_yjk_ydb(
        self,
        ydb_path: str | Path,
        *,
        calc_ydb_path: str | Path | None = None,
        design_dir: str | Path | None = None,
        save_usm_path: str | Path | None = None,
        primary_cases_only: bool = True,
    ) -> Any:
        """Import a YJK ``.ydb`` (and optional calc/design outputs) into the viewer."""
        from structai.yjk import import_yjk_project_to_usm

        model, report = import_yjk_project_to_usm(
            ydb_path,
            calc_ydb_path=calc_ydb_path,
            design_dir=design_dir,
            output_usm_path=save_usm_path,
            primary_cases_only=primary_cases_only,
        )
        self._apply_imported_yjk_params(getattr(report, "preprocess_params", None))
        target_path = Path(save_usm_path) if save_usm_path else None
        if target_path is None:
            self._model_path = None
        self.load_model(model, path=target_path)
        if target_path is None:
            self._unsaved_import = True
            self._update_window_title()
        if hasattr(self, "_add_recent_file"):
            self._add_recent_file(Path(ydb_path))
        msg = _format_yjk_import_summary(model, report, ydb_path)
        self.log_message(msg.replace("\n", " | "))
        return report

    def _start_import_yjk_ydb(self, ydb_path: str | Path, *, show_popup: bool = True) -> None:
        ydb_p = Path(ydb_path)

        def _task(token: Any) -> tuple[Any, Any]:
            from structai.yjk import import_yjk_project_to_usm

            token.raise_if_cancelled()
            result = import_yjk_project_to_usm(ydb_p, output_usm_path=None)
            token.raise_if_cancelled()
            return result

        def _done(payload: tuple[Any, Any]) -> None:
            model, report = payload
            self._apply_imported_yjk_params(getattr(report, "preprocess_params", None))
            self._model_path = None
            self.load_model(model, path=None)
            self._unsaved_import = True
            self._update_window_title()
            if hasattr(self, "_add_recent_file"):
                self._add_recent_file(ydb_p)
            msg = _format_yjk_import_summary(model, report, ydb_p)
            self.log_message(msg.replace("\n", " | "))
            self.statusBar().showMessage(f"已导入 YJK 模型: {ydb_p.name}", 5000)
            if show_popup and not getattr(self, "_headless", False):
                QMessageBox.information(self, "导入 YJK 成功", msg)

        def _failed(error: str) -> None:
            self.log_message(f"YJK import failed: {error}")
            if not getattr(self, "_headless", False):
                QMessageBox.critical(self, "导入 YJK 失败", error)

        self._launch_background_task("Import YJK (.ydb)", _task, _done, _failed)

    def _on_import_yjk_ydb_dialog(self) -> None:
        if hasattr(self, "_confirm_unsaved_changes") and not self._confirm_unsaved_changes(
            "导入 YJK 工程"
        ):
            return
        start_dir = str(self._model_path.parent) if self._model_path is not None else ""
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "导入 YJK 模型/结果 (.ydb)",
            start_dir,
            "YJK Database (*.ydb);;All Files (*)",
        )
        if not path_str:
            return
        self._start_import_yjk_ydb(Path(path_str), show_popup=True)

    def _on_open_dialog(self) -> None:
        if hasattr(self, "_confirm_unsaved_changes") and not self._confirm_unsaved_changes(
            "打开其他工程"
        ):
            return
        start_dir = str(self._model_path.parent) if self._model_path is not None else ""
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "打开 USM 模型文件",
            start_dir,
            "StructAI USM (*.usm *.json);;USM Files (*.usm);;USM JSON (*.json);;All Files (*)",
        )
        if not path_str:
            return
        try:
            self.load_model(load_usm(path_str), path=path_str)
        except Exception as exc:
            QMessageBox.critical(self, "加载失败", str(exc))

    def _on_export_screenshot_dialog(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出截图", "viewer_snapshot.png", "PNG Images (*.png)"
        )
        if path_str:
            self.export_screenshot(path_str)

    def _on_export_multiview_dialog(self) -> None:
        if self._model is None:
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出四视图", "viewer_multiview.png", "PNG Images (*.png)"
        )
        if not path_str:
            return
        render_mod = _import_optional("structai.viewer.render")
        if render_mod is not None and hasattr(render_mod, "render_multiview_grid"):
            _call_with_supported_kwargs(
                render_mod.render_multiview_grid,
                self._model,
                path_str,
                options=self._options,
                flt=self._filter,
            )

    def _on_export_animation_dialog(self) -> None:
        if self._model is None:
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出变形动画", "viewer_deformed.mp4", "MP4 Video (*.mp4)"
        )
        if not path_str:
            return
        render_mod = _import_optional("structai.viewer.render")
        if render_mod is not None and hasattr(render_mod, "render_deformed_animation"):
            _call_with_supported_kwargs(
                render_mod.render_deformed_animation,
                self._model,
                path_str,
                options=self._options,
                flt=self._filter,
            )

    def open_yjk_params_dialog(self, *, headless_test: bool = False) -> Any:
        """Open the YJK pre-processing parameter dialog and store confirmed values."""
        from structai.viewer.yjk_params_dialog import YjkPreprocessDialog

        current = getattr(self, "_yjk_preprocess_params", None)
        default_dir = self._model_path.parent if self._model_path is not None else None

        def _apply(params: Any) -> None:
            self._yjk_preprocess_params = params
            self.log_message(
                f"已更新 YJK 前处理参数（柱={params.col_concrete_grade}, "
                f"梁={params.beam_concrete_grade}, 主筋={params.main_rebar_grade}, "
                f"振型={params.modal_count}, Tg={params.tg_s:.2f}s）"
            )

        dlg = YjkPreprocessDialog(current, on_apply=_apply, default_json_dir=default_dir, parent=self)
        if not headless_test and not getattr(self, "_headless", False):
            dlg.exec()
        return dlg

    def _on_yjk_params_dialog(self) -> None:
        self.open_yjk_params_dialog()

    def _on_export_yjk_dialog(self) -> None:
        if self._model is None:
            return
        default_stem, default_dir = self._default_export_stem_and_dir()
        default_path = str(default_dir / f"{default_stem}.ydb")
        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出 YJK 模型 (.ydb)", default_path, "YJK Database (*.ydb)"
        )
        if not path_str:
            return
        if not path_str.lower().endswith(".ydb"):
            path_str += ".ydb"
        target_ydb = Path(path_str)
        try:
            usm_in = self._ensure_saved_usm_path()
        except Exception as exc:
            QMessageBox.critical(self, "导出 YJK 失败", str(exc))
            return

        pre_params = getattr(self, "_yjk_preprocess_params", None)

        def _task(token: Any) -> Any:
            from structai.runners.yjk_bridge import export_ydb

            token.raise_if_cancelled()
            report = export_ydb(usm_in, target_ydb, preprocess_params=pre_params)
            token.raise_if_cancelled()
            return report

        def _done(report: Any) -> None:
            msg = (
                f"已导出 YJK 模型 -> {report.output_ydb}\n"
                f"楼层={report.story_count}, 节点={report.joint_count}, "
                f"柱={report.column_count}, 梁={report.beam_count}, "
                f"斜撑={report.brace_count}, 墙={report.wall_count}, 板={report.slab_count}"
            )
            self.log_message(msg.replace("\n", " | "))
            self.statusBar().showMessage(f"YJK 模型已导出: {target_ydb.name}", 5000)
            QMessageBox.information(self, "导出 YJK 成功", msg)

        def _failed(error: str) -> None:
            self.log_message(f"YJK export failed: {error}")
            QMessageBox.critical(self, "导出 YJK 失败", error)

        self._launch_background_task("Export YJK (.ydb)", _task, _done, _failed)

    def _on_export_etabs_dialog(self) -> None:
        if self._model is None:
            return
        default_stem, default_dir = self._default_export_stem_and_dir()
        default_path = str(default_dir / f"{default_stem}.edb")
        path_str, _ = QFileDialog.getSaveFileName(
            self, "导出 ETABS 模型 (.edb)", default_path, "ETABS Model (*.edb)"
        )
        if not path_str:
            return
        if not path_str.lower().endswith(".edb"):
            path_str += ".edb"
        target_edb = Path(path_str)
        try:
            usm_in = self._ensure_saved_usm_path()
        except Exception as exc:
            QMessageBox.critical(self, "导出 ETABS 失败", str(exc))
            return

        def _task(token: Any) -> Path:
            from structai.runners import EtabsCliRunner

            token.raise_if_cancelled()
            target_edb.parent.mkdir(parents=True, exist_ok=True)
            EtabsCliRunner().push(usm_in, target_edb)
            token.raise_if_cancelled()
            return target_edb

        def _done(out_path: Path) -> None:
            msg = f"已导出 ETABS 模型 -> {out_path}"
            self.log_message(msg)
            self.statusBar().showMessage(f"ETABS 模型已导出: {out_path.name}", 5000)
            QMessageBox.information(self, "导出 ETABS 成功", msg)

        def _failed(error: str) -> None:
            self.log_message(f"ETABS export failed: {error}")
            QMessageBox.critical(self, "导出 ETABS 失败", error)

        self._launch_background_task("Export ETABS (.edb)", _task, _done, _failed)

    def show_walkthrough_tab(self) -> None:
        """Switch to the walkthrough tab and open the isolated 3D game window when interactive."""
        if hasattr(self, "doc_tabs"):
            self.doc_tabs.show_walkthrough_tab()
        wt = getattr(self, "walkthrough_widget", None)
        if wt is not None and not getattr(self, "_headless", False):
            wt.open_walkthrough_window()

    def _default_export_stem_and_dir(self) -> tuple[str, Path]:
        default_stem = (
            self._model_path.stem
            if self._model_path is not None
            else (
                (self._model.meta.project if self._model is not None else "")
                or "structai_model"
            )
        )
        default_dir = (
            Path(self.get_project_output_dir())
            if hasattr(self, "get_project_output_dir")
            else (self._model_path.parent if self._model_path is not None else Path("."))
        )
        return default_stem, default_dir

    @staticmethod
    def _format_digital_asset_summary(fmt: str, report: dict[str, Any]) -> str:
        if fmt == "glb":
            size_kb = float(report.get("file_size_bytes", 0)) / 1024.0
            return (
                f"已导出 glTF 2.0 数字资产 (.glb) -> {report.get('path', '')}\n"
                f"大小={size_kb:.1f} KB, 网格={report.get('mesh_count', 0)}, "
                f"三角形={report.get('triangle_count', 0)}, 顶点={report.get('vertex_count', 0)}"
            )
        if fmt == "obj":
            return (
                f"已导出 Wavefront OBJ 数字资产 -> {report.get('obj_path', '')}\n"
                f"材质库={Path(str(report.get('mtl_path', ''))).name}, "
                f"分组={report.get('group_count', 0)}, "
                f"三角形={report.get('triangle_count', 0)}, 顶点={report.get('vertex_count', 0)}"
            )
        size_kb = float(report.get("file_size_bytes", 0)) / 1024.0
        return (
            f"已导出 IFC4 BIM 模型 (.ifc) -> {report.get('path', '')}\n"
            f"大小={size_kb:.1f} KB, 楼层={report.get('storey_count', 0)}, "
            f"柱={report.get('column_count', 0)}, 梁={report.get('beam_count', 0)}, "
            f"板={report.get('slab_count', 0)}, 墙={report.get('wall_count', 0)}, "
            f"STEP 实体={report.get('entity_count', 0)}"
        )

    def export_digital_asset(
        self,
        output_path: str | Path,
        *,
        fmt: str | None = None,
        y_up: bool = False,
    ) -> dict[str, Any]:
        """Export the active USM model to glTF 2.0 (`.glb`), Wavefront (`.obj`), or IFC4 (`.ifc`)."""
        if self._model is None:
            raise RuntimeError("No USM model loaded.")

        out = Path(output_path)
        resolved_fmt = (
            fmt.strip().lower().lstrip(".")
            if fmt is not None and fmt.strip()
            else out.suffix.lower().lstrip(".")
        )
        if resolved_fmt not in ("glb", "obj", "ifc"):
            raise ValueError(
                f"Unsupported digital asset format '{resolved_fmt or out.suffix}'. "
                "Supported formats: glb, obj, ifc."
            )

        from structai.export import export_usm_to_glb, export_usm_to_ifc, export_usm_to_obj

        case_name = self._options.case_name
        if resolved_fmt == "glb":
            report = export_usm_to_glb(self._model, out, case_name=case_name)
        elif resolved_fmt == "obj":
            report = export_usm_to_obj(self._model, out, y_up=y_up)
        else:
            report = export_usm_to_ifc(self._model, out, case_name=case_name)

        summary = self._format_digital_asset_summary(resolved_fmt, report)
        self.log_message(summary.replace("\n", " | "))
        return report

    def export_walkthrough_html_file(self, output_path: str | Path) -> dict[str, Any]:
        """Export the active USM model to a self-contained offline HTML5 3D walkthrough file."""
        if self._model is None:
            raise RuntimeError("No USM model loaded.")

        from structai.viewer.walkthrough.exporter import export_walkthrough_html

        report = export_walkthrough_html(
            self._model,
            output_path,
            case_name=self._options.case_name,
            base_dir=self._scene_assets_base_dir(),
        )
        size_kb = float(report.get("file_size_bytes", 0)) / 1024.0
        msg = (
            f"已导出离线漫游网页 (.html) -> {report.get('path', '')} | "
            f"大小={size_kb:.1f} KB, 楼层={report.get('story_count', 0)}, "
            f"巡检信标={report.get('inspection_target_count', 0)}"
        )
        self.log_message(msg)
        return report

    def _on_export_digital_asset_dialog(self) -> None:
        if self._model is None:
            if not getattr(self, "_headless", False):
                QMessageBox.information(self, "导出数字资产", "当前未加载结构模型。")
            return

        default_stem, default_dir = self._default_export_stem_and_dir()
        default_path = str(default_dir / f"{default_stem}.glb")
        filters = "glTF 2.0 3D 数字资产 (*.glb);;Wavefront OBJ (*.obj);;IFC4 BIM (*.ifc)"
        path_str, selected_filter = QFileDialog.getSaveFileName(
            self,
            "导出数字资产 (GLB / OBJ / IFC)",
            default_path,
            filters,
        )
        if not path_str:
            return

        target = Path(path_str)
        suffix = target.suffix.lower().lstrip(".")
        if suffix not in ("glb", "obj", "ifc"):
            filter_lower = (selected_filter or "").lower()
            if "*.obj" in filter_lower:
                fmt = "obj"
            elif "*.ifc" in filter_lower:
                fmt = "ifc"
            else:
                fmt = "glb"
            target = target.with_name(f"{target.name}.{fmt}")
        else:
            fmt = suffix

        model_snap = self._model.model_copy(deep=True)
        case_name = self._options.case_name

        def _task(token: Any) -> dict[str, Any]:
            from structai.export import export_usm_to_glb, export_usm_to_ifc, export_usm_to_obj

            token.raise_if_cancelled()
            if fmt == "glb":
                report = export_usm_to_glb(model_snap, target, case_name=case_name)
            elif fmt == "obj":
                report = export_usm_to_obj(model_snap, target, y_up=False)
            else:
                report = export_usm_to_ifc(model_snap, target, case_name=case_name)
            token.raise_if_cancelled()
            return report

        def _done(report: dict[str, Any]) -> None:
            msg = self._format_digital_asset_summary(fmt, report)
            self.log_message(msg.replace("\n", " | "))
            self.statusBar().showMessage(f"数字资产已导出: {target.name}", 5000)
            if not getattr(self, "_headless", False):
                QMessageBox.information(self, "导出数字资产成功", msg)

        def _failed(error: str) -> None:
            self.log_message(f"Digital asset export ({fmt}) failed: {error}")
            if not getattr(self, "_headless", False):
                QMessageBox.critical(self, "导出数字资产失败", error)

        self._launch_background_task(f"Export {fmt.upper()}", _task, _done, _failed)

    def _on_export_walkthrough_dialog(self) -> None:
        if self._model is None:
            if not getattr(self, "_headless", False):
                QMessageBox.information(self, "导出离线漫游网页", "当前未加载结构模型。")
            return

        default_stem, default_dir = self._default_export_stem_and_dir()
        default_path = str(default_dir / f"{default_stem}_walkthrough.html")
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "导出离线漫游网页 (.html)",
            default_path,
            "离线交互漫游网页 (*.html)",
        )
        if not path_str:
            return
        if not path_str.lower().endswith(".html"):
            path_str += ".html"
        target_html = Path(path_str)

        model_snap = self._model.model_copy(deep=True)
        case_name = self._options.case_name
        base_dir = self._scene_assets_base_dir()

        def _task(token: Any) -> dict[str, Any]:
            from structai.viewer.walkthrough.exporter import export_walkthrough_html

            token.raise_if_cancelled()
            report = export_walkthrough_html(
                model_snap,
                target_html,
                case_name=case_name,
                base_dir=base_dir,
            )
            token.raise_if_cancelled()
            return report

        def _done(report: dict[str, Any]) -> None:
            size_kb = float(report.get("file_size_bytes", 0)) / 1024.0
            size_text = (
                f"{size_kb / 1024.0:.2f} MB" if size_kb >= 1024.0 else f"{size_kb:.1f} KB"
            )
            msg = (
                f"已导出离线漫游网页 -> {report.get('path', target_html)}\n"
                f"文件大小={size_text}, 楼层数={report.get('story_count', 0)}, "
                f"巡检信标数={report.get('inspection_target_count', 0)}"
            )
            self.log_message(msg.replace("\n", " | "))
            self.statusBar().showMessage(f"离线漫游网页已导出: {target_html.name}", 5000)
            if not getattr(self, "_headless", False):
                QMessageBox.information(self, "导出离线漫游网页成功", msg)

        def _failed(error: str) -> None:
            self.log_message(f"Walkthrough HTML export failed: {error}")
            if not getattr(self, "_headless", False):
                QMessageBox.critical(self, "导出离线漫游网页失败", error)

        self._launch_background_task("Export Walkthrough (.html)", _task, _done, _failed)


__all__ = ["FileExportActionsMixin", "_format_yjk_import_summary"]
