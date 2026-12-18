"""Solve / handoff / report actions for the workbench window.

These slots were previously inline in ``app.py`` (a single ~84 KB module) and
are the only entry points that launch commercial-solver work.  They are now a
mixin so ``app.py`` keeps just the window assembly and viewer logic, while
every long-running action goes through :class:`structai.viewer.tasks.TaskController`
(one task at a time, cancelable, busy-safe).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import QFileDialog, QMessageBox

from structai.abaqus.handoff import (
    assert_handoff_solvable,
    equilibrium_exemption,
    extract_joint_handoff,
    resolve_target_node_from_selection,
    save_handoff_spec,
)
from structai.abaqus.runner import (
    AbaqusJointRunner,
    find_abaqus_executable,
    sanitize_ascii_job_name,
)
from structai.project_paths import (
    get_configured_project_root,
    resolve_project_dir,
    set_configured_project_root,
)
from structai.usm import load_usm

_TASK_HINT = "已有后台任务在运行"


class SolveActionsMixin:
    """Slots that launch ETABS / Abaqus / report jobs plus cancel plumbing."""

    # ------------------------------------------------------------------
    # Busy-state plumbing
    # ------------------------------------------------------------------
    def _task_action_buttons(self) -> list[Any]:
        """Action buttons disabled while a background task is running."""
        panel = getattr(self, "workbench_panel", None)
        if panel is None:
            return []
        names = (
            "etabs_solve_btn",
            "yjk_solve_btn",
            "yjk_export_btn",
            "handoff_btn",
            "abaqus_run_btn",
            "report_btn",
        )
        return [getattr(panel, name) for name in names if hasattr(panel, name)]

    def _install_task_actions(self) -> None:
        """Register a window-level shortcut for cancelling the running task."""
        action = QAction("取消后台任务", self)
        action.setShortcut(QKeySequence("Ctrl+Shift+C"))
        action.triggered.connect(self.cancel_background_task)
        self.addAction(action)
        self._cancel_task_action = action

    def _on_task_busy_changed(self, busy: bool) -> None:
        for button in self._task_action_buttons():
            button.setEnabled(not busy)
        if hasattr(self, "_cancel_task_action"):
            self._cancel_task_action.setEnabled(busy)
        if busy:
            self.statusBar().showMessage(f"{_TASK_HINT}：{self._tasks.current_label}")
            if hasattr(self, "bottom_drawer") and hasattr(self.bottom_drawer, "set_progress"):
                self.bottom_drawer.set_progress(None, self._tasks.current_label)
        else:
            self.statusBar().showMessage("就绪 / Ready")
            if hasattr(self, "bottom_drawer") and hasattr(self.bottom_drawer, "set_progress"):
                self.bottom_drawer.set_progress(0, "就绪")

    def cancel_background_task(self) -> bool:
        """Ask the running solver task to stop at its next checkpoint."""
        if not self._tasks.cancel_current():
            self.log_message("当前没有可取消的后台任务")
            return False
        self.log_message(f"已请求取消：{self._tasks.current_label}（任务将在下一个检查点退出）")
        return True

    # ------------------------------------------------------------------
    # Generic launch helper (all solver actions go through here)
    # ------------------------------------------------------------------
    def _launch_background_task(
        self,
        label: str,
        fn: Any,
        on_success: Any,
        on_failure: Any = None,
    ) -> bool:
        """Submit ``fn`` to the task controller; returns ``False`` when rejected."""
        if not self._tasks.submit(label, fn, on_success, on_failure):
            self.log_message(f"{label} 未启动：{_TASK_HINT}（{self._tasks.current_label}）")
            return False
        self.log_message(f"Starting {label}...")
        return True

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Project directory resolution & actions
    # ------------------------------------------------------------------
    def get_project_output_dir(self) -> Path:
        """Return the designated engineering directory for solver and report outputs."""
        fallback = "structai_project"
        if self._model is not None and (self._model.meta.project or "").strip():
            fallback = self._model.meta.project.strip()
        return resolve_project_dir(
            model_path=self._model_path,
            fallback_name=fallback,
        )

    def set_project_output_dir(self, path: str | Path | None) -> Path | None:
        """Persist a user-selected default project root and refresh the UI readout."""
        saved = set_configured_project_root(path)
        self._sync_project_dir_display()
        return saved

    def _sync_project_dir_display(self) -> None:
        panel = getattr(self, "workbench_panel", None)
        if panel is None or not hasattr(panel, "project_dir_edit"):
            return
        proj_dir = self.get_project_output_dir()
        configured = get_configured_project_root()
        text = str(proj_dir)
        panel.project_dir_edit.setText(text)
        prefix = "指定根目录" if configured is not None else "默认工程目录"
        panel.project_dir_edit.setToolTip(f"{prefix}: {text}")

    def _on_select_project_dir_dialog(self) -> None:
        current = str(get_configured_project_root() or self.get_project_output_dir())
        chosen = QFileDialog.getExistingDirectory(self, "选择工程输出根目录", current)
        if not chosen:
            return
        saved = self.set_project_output_dir(chosen)
        self.log_message(f"已设置工程输出目录: {saved}")

    def _on_open_project_dir(self) -> None:
        proj_dir = self.get_project_output_dir()
        proj_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(proj_dir)))

    def _ensure_saved_usm_path(self) -> Path:
        if self._model is None:
            raise RuntimeError("No USM model loaded.")
        if self._model_path is not None:
            out = self._model_path
        else:
            proj_name = (self._model.meta.project or "workbench_input").strip() or "workbench_input"
            out = self.get_project_output_dir() / f"{proj_name}.usm"
        if self.edit_session is not None and (self.edit_session.dirty or self._model_path is None):
            out = self.save_model(out)
        return out

    def _on_run_etabs_clicked(self) -> None:
        try:
            usm_in = self._ensure_saved_usm_path()
        except Exception as exc:
            self.log_message(f"ETABS solve aborted: {exc}")
            return
        proj_dir = self.get_project_output_dir()
        usm_out = proj_dir / f"{usm_in.stem}_results.usm"
        final_edb = proj_dir / f"{usm_in.stem}.edb"

        def _task(token: Any) -> tuple[Path, Path, Any]:
            from structai.runners import EtabsCliRunner

            token.raise_if_cancelled()
            proj_dir.mkdir(parents=True, exist_ok=True)
            summary = EtabsCliRunner().run(usm_in, usm_out, edb_path=final_edb)[1]
            token.raise_if_cancelled()
            return usm_out, final_edb, summary

        def _done(payload: tuple[Path, Path, Any]) -> None:
            out_path, edb_saved, summary = payload
            self.load_model(load_usm(out_path), path=out_path)
            eq_ok = getattr(summary.equilibrium, "all_balanced", "N/A")
            self.log_message(
                f"ETABS solve completed -> {out_path} (edb={edb_saved}, equilibrium ok={eq_ok})"
            )

        def _failed(error: str) -> None:
            self.log_message(f"ETABS analysis failed: {error}")

        self._launch_background_task("ETABS analysis", _task, _done, _failed)

    def _on_run_yjk_clicked(self) -> None:
        try:
            usm_in = self._ensure_saved_usm_path()
        except Exception as exc:
            self.log_message(f"YJK solve aborted: {exc}")
            return
        yjk_proj_dir = self.get_project_output_dir()
        usm_out = yjk_proj_dir / f"{usm_in.stem}_yjk_results.usm"
        pre_params = getattr(self, "_yjk_preprocess_params", None)

        def _task(token: Any) -> tuple[Path, Any]:
            from structai.yjk import YjkRunner

            token.raise_if_cancelled()
            _, summary = YjkRunner().run(
                usm_in,
                usm_out,
                project_dir=yjk_proj_dir,
                preprocess_params=pre_params,
            )
            token.raise_if_cancelled()
            return usm_out, summary

        def _done(payload: tuple[Path, Any]) -> None:
            out_path, summary = payload
            if not summary.ok:
                err = "; ".join(summary.solver_errors[:5]) or "YJK 求解未生成结果文件"
                self.log_message(
                    f"YJK 8.1 求解失败（工程目录: {summary.project_dir or yjk_proj_dir}）: {err}"
                )
                return
            self.load_model(load_usm(out_path), path=out_path)
            self.log_message(
                f"YJK 8.1 solve completed -> {out_path} "
                f"(project={summary.project_dir or yjk_proj_dir}, "
                f"mass={summary.total_mass_t:.1f}t, "
                f"ratio={summary.torsion_period_ratio:.3f}, "
                f"design={summary.concrete_design_count})"
            )

        def _failed(error: str) -> None:
            self.log_message(f"YJK 8.1 analysis failed: {error}")

        self._launch_background_task("YJK 8.1 analysis", _task, _done, _failed)

    def _report_abaqus_error(self, title: str, exc_or_msg: Exception | str) -> None:
        msg = str(exc_or_msg)
        self.log_message(f"{title}: {msg}")
        self.statusBar().showMessage(f"{title}: {msg}")
        if not getattr(self, "_headless", False):
            QMessageBox.warning(self, title, msg)

    def _resolve_abaqus_target_node(self, explicit_node_id: str = "", case_name: str = "") -> str:
        clean_id = explicit_node_id.strip()
        if clean_id:
            return clean_id
        last_pick_obj = getattr(self, "_last_pick", None)
        last_pick = (
            (last_pick_obj.object_type, last_pick_obj.object_id)
            if last_pick_obj is not None
            else None
        )
        return resolve_target_node_from_selection(
            self._model,
            list(getattr(self, "_selected_objects", [])),
            last_pick=last_pick,
            case_name=case_name,
        )

    def _on_handoff_clicked(
        self,
        _checked: bool = False,
        *,
        node_id: str = "",
        case_name: str | None = None,
    ) -> tuple[Any, Path] | None:
        if self._model is None:
            return None
        try:
            req_case = self._options.case_name if case_name is None else case_name
            target_node = self._resolve_abaqus_target_node(node_id, req_case)
            spec = extract_joint_handoff(self._model, target_node, req_case)
            out_dir = self.get_project_output_dir() / "abaqus"
            safe_node = sanitize_ascii_job_name(spec.node_id)
            handoff_path = save_handoff_spec(spec, out_dir / f"handoff_{safe_node}.json")
        except Exception as exc:
            self._report_abaqus_error("Abaqus 节点下传失败", exc)
            return None

        self._last_handoff_path = handoff_path
        self.focus_object("node", spec.node_id)
        exemption = equilibrium_exemption(spec.equilibrium)
        if exemption:
            eq_desc = f"exempt={exemption}, residual={spec.equilibrium.residual_force_ratio:.2%}"
        else:
            eq_status = "OK" if spec.equilibrium.is_balanced else "EXCEEDED"
            eq_desc = f"equilibrium={eq_status}, residual={spec.equilibrium.residual_force_ratio:.2%}"
        self.log_message(
            f"Joint handoff '{spec.node_id}' ({spec.joint_type.value}, "
            f"case={spec.case_name}, {eq_desc}) -> {handoff_path}"
        )
        return spec, handoff_path

    def _on_run_abaqus_clicked(
        self,
        _checked: bool = False,
        *,
        node_id: str = "",
        case_name: str | None = None,
        joint_type: str | None = None,
        use_solid_elements: bool = False,
        num_cpus: int = 2,
    ) -> None:
        if self._model is None:
            return None
        try:
            req_case = self._options.case_name if case_name is None else case_name
            target_node = self._resolve_abaqus_target_node(node_id, req_case)
            spec = extract_joint_handoff(
                self._model,
                target_node,
                req_case,
                joint_type=joint_type,
            )
            if use_solid_elements:
                spec.geometry_params_mm["use_solid_elements"] = 1.0
            assert_handoff_solvable(spec)
            find_abaqus_executable()
        except Exception as exc:
            self._report_abaqus_error("Abaqus 2025 求解未启动", exc)
            return None

        safe_job = sanitize_ascii_job_name(f"{spec.node_id}_{spec.case_name}")
        out_dir = self.get_project_output_dir() / "abaqus" / safe_job

        def _task(token: Any) -> Any:
            token.raise_if_cancelled()
            result = AbaqusJointRunner(keep_odb=True, num_cpus=num_cpus).run(
                spec,
                out_dir,
                job_name=safe_job,
            )
            token.raise_if_cancelled()
            return result

        def _done(res: Any) -> None:
            self._last_abaqus_result = res
            self.load_vtu_file(res.vtu_path, scalar="Mises_MPa")
            self.log_message(
                f"Abaqus 2025 converged in {res.elapsed_s:.1f}s -> {out_dir} "
                f"(max_mises={res.summary.max_mises_mpa:.1f} MPa)"
            )

        def _failed(error: str) -> None:
            self._report_abaqus_error("Abaqus 2025 求解失败", error)

        self._launch_background_task(f"Abaqus 2025 solve ({spec.node_id})", _task, _done, _failed)

    def _on_build_report_clicked(self) -> None:
        if self._model is None:
            return
        out_dir = self.get_project_output_dir() / "reports"
        model_snap = self._model.model_copy(deep=True)
        code_rep = self._last_code_report
        abq_res = self._last_abaqus_result
        jgj7 = getattr(abq_res, "jgj7_report", None) if abq_res is not None else None
        model_path = self._model_path

        def _task(token: Any) -> Any:
            from structai.report import generate_calculation_book
            from structai.run_manifest import find_manifest_for_usm

            token.raise_if_cancelled()
            manifest = find_manifest_for_usm(model_path) if model_path else None
            return generate_calculation_book(
                model_snap,
                out_dir,
                code_report=code_rep,
                jgj7_report=jgj7,
                auto_render=True,
                background_color="white",
                run_manifest=manifest,
            )

        def _done(bundle: Any) -> None:
            self.log_message(f"Calculation book saved: {bundle.docx_path}")

        def _failed(error: str) -> None:
            self.log_message(f"Calculation book export failed: {error}")

        self._launch_background_task("Calculation book export", _task, _done, _failed)


__all__ = ["SolveActionsMixin"]
