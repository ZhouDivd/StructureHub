"""Export, file-open, and member-analysis dialog actions for ``StructAIViewerWindow``."""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtWidgets import QFileDialog, QMessageBox

from structai.usm import load_usm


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


def _format_yjk_import_summary(model: Any, report: Any, ydb_path: str | Path) -> str:
    """Format a concise summary string for an imported YJK model and results."""
    stories = int(getattr(report, "story_count", 0) or 0)
    cols = int(getattr(report, "column_count", sum(1 for m in model.members if m.role == "column")) or 0)
    beams = int(getattr(report, "beam_count", sum(1 for m in model.members if m.role == "beam")) or 0)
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


class ExportActionsMixin:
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
        default_stem = (
            self._model_path.stem
            if self._model_path is not None
            else (self._model.meta.project or "structai_model")
        )
        default_dir = (
            str(self.get_project_output_dir())
            if hasattr(self, "get_project_output_dir")
            else (str(self._model_path.parent) if self._model_path is not None else ".")
        )
        default_path = str(Path(default_dir) / f"{default_stem}.ydb")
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
        default_stem = (
            self._model_path.stem
            if self._model_path is not None
            else (self._model.meta.project or "structai_model")
        )
        default_dir = (
            str(self.get_project_output_dir())
            if hasattr(self, "get_project_output_dir")
            else (str(self._model_path.parent) if self._model_path is not None else ".")
        )
        default_path = str(Path(default_dir) / f"{default_stem}.edb")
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


__all__ = ["ExportActionsMixin"]
