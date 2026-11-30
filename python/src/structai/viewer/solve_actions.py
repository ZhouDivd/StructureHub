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

from PySide6.QtGui import QAction, QKeySequence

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
        else:
            self.statusBar().showMessage("就绪 / Ready")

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
    def _ensure_saved_usm_path(self) -> Path:
        if self._model is None:
            raise RuntimeError("No USM model loaded.")
        out = self._model_path or Path(r"C:\Temp\structai_run\workbench_input.usm")
        if self.edit_session is not None and (self.edit_session.dirty or self._model_path is None):
            out = self.save_model(out)
        return out

    def _on_run_etabs_clicked(self) -> None:
        try:
            usm_in = self._ensure_saved_usm_path()
        except Exception as exc:
            self.log_message(f"ETABS solve aborted: {exc}")
            return
        usm_out = usm_in.with_name(f"{usm_in.stem}_results.usm")

        def _task(token: Any) -> tuple[Path, Any]:
            from structai.runners import EtabsCliRunner

            token.raise_if_cancelled()
            summary = EtabsCliRunner().run(usm_in, usm_out)
            token.raise_if_cancelled()
            return usm_out, summary

        def _done(payload: tuple[Path, Any]) -> None:
            out_path, summary = payload
            self.load_model(load_usm(out_path), path=out_path)
            eq_ok = getattr(summary.equilibrium, "all_balanced", "N/A")
            self.log_message(f"ETABS solve completed -> {out_path} (equilibrium ok={eq_ok})")

        def _failed(error: str) -> None:
            self.log_message(f"ETABS analysis failed: {error}")

        self._launch_background_task("ETABS analysis", _task, _done, _failed)

    def _on_run_yjk_clicked(self) -> None:
        try:
            usm_in = self._ensure_saved_usm_path()
        except Exception as exc:
            self.log_message(f"YJK solve aborted: {exc}")
            return
        usm_out = usm_in.with_name(f"{usm_in.stem}_yjk_results.usm")
        pre_params = getattr(self, "_yjk_preprocess_params", None)

        def _task(token: Any) -> tuple[Path, Any]:
            from structai.yjk import YjkRunner

            token.raise_if_cancelled()
            _, summary = YjkRunner().run(
                usm_in,
                usm_out,
                preprocess_params=pre_params,
            )
            token.raise_if_cancelled()
            return usm_out, summary

        def _done(payload: tuple[Path, Any]) -> None:
            out_path, summary = payload
            self.load_model(load_usm(out_path), path=out_path)
            self.log_message(
                f"YJK 8.1 solve completed -> {out_path} "
                f"(mass={summary.total_mass_t:.1f}t, "
                f"ratio={summary.torsion_period_ratio:.3f}, "
                f"design={summary.concrete_design_count})"
            )

        def _failed(error: str) -> None:
            self.log_message(f"YJK 8.1 analysis failed: {error}")

        self._launch_background_task("YJK 8.1 analysis", _task, _done, _failed)

    def _on_handoff_clicked(self) -> None:
        if self._model is None:
            return
        from structai.abaqus import extract_joint_handoff, save_handoff_spec, select_critical_joint

        target_node = (
            self._last_pick.object_id
            if (self._last_pick is not None and self._last_pick.object_type == "node")
            else select_critical_joint(self._model, self._options.case_name)
        )
        spec = extract_joint_handoff(self._model, target_node, self._options.case_name)
        out_dir = (self._model_path.parent if self._model_path else Path("output")) / "abaqus"
        handoff_path = save_handoff_spec(spec, out_dir / f"handoff_{spec.node_id}.json")
        self._last_handoff_path = handoff_path
        self.focus_object("node", spec.node_id)
        self.log_message(
            f"Joint handoff '{spec.node_id}' ({spec.joint_type.value}) "
            f"residual={spec.equilibrium.residual_force_ratio:.2e} -> {handoff_path}"
        )

    def _on_run_abaqus_clicked(self) -> None:
        if self._model is None:
            return
        from structai.abaqus import (
            AbaqusJointRunner,
            extract_joint_handoff,
            select_critical_joint,
        )

        target_node = (
            self._last_pick.object_id
            if (self._last_pick is not None and self._last_pick.object_type == "node")
            else select_critical_joint(self._model, self._options.case_name)
        )
        spec = extract_joint_handoff(self._model, target_node, self._options.case_name)
        out_dir = (
            (self._model_path.parent if self._model_path else Path("output"))
            / "abaqus"
            / f"{spec.node_id}_{spec.case_name}"
        )

        def _task(token: Any) -> Any:
            token.raise_if_cancelled()
            result = AbaqusJointRunner().run(spec, out_dir)
            token.raise_if_cancelled()
            return result

        def _done(res: Any) -> None:
            self._last_abaqus_result = res
            self.load_vtu_file(res.vtu_path, scalar="Mises_MPa")
            self.log_message(
                f"Abaqus 2025 converged in {res.elapsed_s:.1f}s: "
                f"max_mises={res.summary.max_mises_mpa:.1f} MPa"
            )

        def _failed(error: str) -> None:
            self.log_message(f"Abaqus 2025 solve failed: {error}")

        self._launch_background_task(f"Abaqus 2025 solve ({spec.node_id})", _task, _done, _failed)

    def _on_build_report_clicked(self) -> None:
        if self._model is None:
            return
        out_dir = (self._model_path.parent if self._model_path else Path("output")) / "reports"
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
