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


class ExportActionsMixin:
    """Mixin providing screenshot/model export, file open, and member dialog actions."""

    def export_screenshot(self, output_path: str | Path, *, scale: int | None = None) -> Path:
        """Save the current viewport render as a high-DPI PNG image and return its path."""
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self.plotter.render()
        eff_scale = max(1, min(4, int(scale if scale is not None else getattr(self._options, "export_scale", 2))))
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
        default_stem = self._model_path.stem if self._model_path is not None else (self._model.meta.project or "structai_model")
        default_dir = str(self._model_path.parent) if self._model_path is not None else "."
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
        default_stem = self._model_path.stem if self._model_path is not None else (self._model.meta.project or "structai_model")
        default_dir = str(self._model_path.parent) if self._model_path is not None else "."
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
            self._ensure_saved_usm_path()
        except Exception as exc:
            QMessageBox.critical(self, "导出 ETABS 失败", str(exc))
            return

        # Always stage ETABS COM/save in pure-ASCII directory (rule: never launch ETABS in non-ASCII dirs).
        staging_dir = Path(r"C:\Temp\structai_run")
        staging_dir.mkdir(parents=True, exist_ok=True)
        ascii_usm = staging_dir / "workbench_etabs_export.json"
        self.save_model(ascii_usm)
        ascii_edb = staging_dir / "workbench_etabs_export.edb"

        def _task(token: Any) -> Path:
            import shutil
            from structai.runners import EtabsCliRunner

            token.raise_if_cancelled()
            EtabsCliRunner().push(ascii_usm, ascii_edb)
            token.raise_if_cancelled()
            target_edb.parent.mkdir(parents=True, exist_ok=True)
            if target_edb.resolve() != ascii_edb.resolve():
                shutil.copy2(ascii_edb, target_edb)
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
