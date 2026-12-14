"""Narrow CopilotHost adapter delegating strictly to StructAIViewerWindow APIs."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from structai.usm import UsmModel, load_usm
from structai.viewer.control_sync import _call_with_supported_kwargs
from structai.viewer.state import extract_grid_axes, extract_story_elevations

if TYPE_CHECKING:
    from structai.viewer.app import StructAIViewerWindow
    from structai.viewer.editor import ModelEditSession


class _ViewerCopilotHost:
    """Narrow ``CopilotHost`` adapter delegating strictly to public ``StructAIViewerWindow`` APIs."""

    def __init__(self, window: StructAIViewerWindow) -> None:
        self._win = window

    def get_model(self) -> UsmModel | None:
        return self._win._model

    def get_model_path(self) -> Path | None:
        return self._win._model_path

    def get_edit_session(self) -> ModelEditSession | None:
        if self._win.edit_session is not None:
            return self._win.edit_session
        if self._win._model is not None or self.get_underlay() is not None:
            return self._win._ensure_layout2d_edit_session()
        return None

    def get_selection(self) -> list[tuple[str, str]]:
        return list(getattr(self._win, "_selected_objects", []))

    def get_display_state(self) -> dict[str, Any]:
        opts = self._win._options
        comp = getattr(opts, "force_component", None)
        return {
            "mode": opts.mode.value,
            "case_name": opts.case_name,
            "component": (
                comp.value if hasattr(comp, "value") else (str(comp) if comp is not None else "")
            ),
            "show_nodes": bool(opts.show_nodes),
        }

    def get_last_code_report(self) -> Any | None:
        return getattr(self._win, "_last_code_report", None)

    def set_last_code_report(self, report: Any) -> None:
        self._win._last_code_report = report
        if hasattr(self._win, "workbench_panel"):
            self._win.workbench_panel.populate_code_table(report)
        if hasattr(self._win, "pipeline_panel"):
            self._win.pipeline_panel.set_code_status(
                f"{report.overall_status.value} (超限 {len(report.exceedances)})"
            )

    def apply_viewport_focus(
        self,
        *,
        mode: str | None = None,
        case_name: str | None = None,
        component: str | None = None,
        member_ids: list[str] | None = None,
        node_ids: list[str] | None = None,
        isolate: bool = False,
    ) -> None:
        if mode:
            self._win.set_mode(mode)
        if case_name:
            self._win.set_case(case_name)
        if component:
            self._win.set_force_component(component)
        if member_ids is not None or node_ids is not None:
            mids = [str(m) for m in (member_ids or []) if m]
            nids = [str(n) for n in (node_ids or []) if n]
            items = [("member", m) for m in mids] + [("node", n) for n in nids]
            self._win.set_selection(items, append=False)
            if isolate:
                if mids:
                    self._win._filter.member_ids = list(mids)
                self._win.refresh_scene(reset_camera=True)
            elif len(mids) == 1:
                self._win.focus_object("member", mids[0])
            elif len(nids) == 1:
                self._win.focus_object("node", nids[0])
            else:
                self._win.refresh_scene(reset_camera=False)

    def notify_model_edited(self, label: str, *, full_rebuild: bool = False) -> None:
        if full_rebuild:
            self._win.clear_selection()
        self._win._sync_after_model_edit(label)
        if full_rebuild:
            self._win.refresh_scene(reset_camera=True)

    def get_project_output_dir(self) -> Path:
        return self._win.get_project_output_dir()

    def trigger_abaqus_solve(
        self,
        *,
        node_id: str = "",
        case_name: str = "",
        joint_type: str | None = None,
        use_solid_elements: bool = False,
        num_cpus: int = 2,
    ) -> str:
        if self._win._model is None:
            raise RuntimeError("No USM model loaded.")
        if self._win._tasks.is_busy:
            return f"已有后台任务在运行 ({self._win._tasks.current_label})，请稍后重试。"
        _call_with_supported_kwargs(
            self._win._on_run_abaqus_clicked,
            node_id=node_id,
            case_name=case_name or None,
            joint_type=joint_type,
            use_solid_elements=use_solid_elements,
            num_cpus=num_cpus,
        )
        return (
            f"已提交 Abaqus 2025 细部节点有限元后台计算任务"
            f"（目标节点: {node_id or '当前选区/自动'}, 工况: {case_name or '自动包络'}），"
            "完成后将自动加载 VTU 结果。"
        )

    def trigger_etabs_solve(self) -> str:
        if self._win._model is None:
            raise RuntimeError("No USM model loaded.")
        if self._win._tasks.is_busy:
            return f"已有后台任务在运行 ({self._win._tasks.current_label})，请稍后重试。"
        self._win._on_run_etabs_clicked()
        return "已提交 ETABS 22 后台分析任务，求解完成后将自动加载结果并刷新视口。"

    def trigger_report_build(self, output_dir: str | None = None) -> str:
        if self._win._model is None:
            raise RuntimeError("No USM model loaded.")
        if self._win._tasks.is_busy:
            return f"已有后台任务在运行 ({self._win._tasks.current_label})，请稍后重试。"
        if output_dir:
            from structai.report import generate_calculation_book
            from structai.run_manifest import find_manifest_for_usm

            model_snap = self._win._model.model_copy(deep=True)
            code_rep = self._win._last_code_report
            abq_res = self._win._last_abaqus_result
            jgj7 = getattr(abq_res, "jgj7_report", None) if abq_res is not None else None
            model_path = self._win._model_path
            target_dir = Path(output_dir)

            def _task(token: Any) -> Any:
                token.raise_if_cancelled()
                manifest = find_manifest_for_usm(model_path) if model_path else None
                return generate_calculation_book(
                    model_snap,
                    target_dir,
                    code_report=code_rep,
                    jgj7_report=jgj7,
                    auto_render=True,
                    background_color="white",
                    run_manifest=manifest,
                )

            def _done(bundle: Any) -> None:
                self._win.log_message(f"Calculation book saved: {bundle.docx_path}")

            def _failed(error: str) -> None:
                self._win.log_message(f"Calculation book export failed: {error}")

            self._win._launch_background_task("Calculation book export", _task, _done, _failed)
            return f"已启动计算书生成任务，将输出至 {target_dir}。"

        self._win._on_build_report_clicked()
        return "已启动 Word/Markdown 计算书后台生成任务。"

    def load_usm_file(self, path: str | Path) -> None:
        resolved = Path(path)
        loaded = load_usm(resolved)
        self._win.load_model(loaded, path=resolved, reset_filter=True)

    def get_underlay(self) -> Any | None:
        panel = getattr(self._win, "layout2d_panel", None)
        return getattr(panel, "_underlay", None) if panel is not None else None

    def get_layout2d_plane(self) -> Any | None:
        panel = getattr(self._win, "layout2d_panel", None)
        return getattr(panel, "_active_plane", None) if panel is not None else None

    def get_layout2d_candidates(self) -> Any | None:
        panel = getattr(self._win, "layout2d_panel", None)
        return getattr(panel, "_candidate_proposal", None) if panel is not None else None

    def set_layout2d_candidates(self, proposal: Any | None) -> None:
        panel = getattr(self._win, "layout2d_panel", None)
        if panel is None:
            return
        panel._candidate_proposal = proposal
        if hasattr(panel, "canvas"):
            panel.canvas.set_candidate_proposal(proposal)
        if proposal is None:
            panel.prompt_label.setText("已清除候选构件预览")
        else:
            panel.prompt_label.setText(
                f"AI 已识别候选构件：{len(proposal.columns)} 根柱, {len(proposal.walls)} 段墙（青色虚线预览）"
            )

    def select_objects(
        self,
        *,
        member_ids: list[str] | None = None,
        area_ids: list[str] | None = None,
        node_ids: list[str] | None = None,
        append: bool = False,
    ) -> list[tuple[str, str]]:
        """Programmatically select members, areas, and/or nodes in the 3D viewport."""
        items: list[tuple[str, str]] = []
        items.extend(("member", str(m)) for m in (member_ids or []) if str(m).strip())
        items.extend(("area", str(a)) for a in (area_ids or []) if str(a).strip())
        items.extend(("node", str(n)) for n in (node_ids or []) if str(n).strip())
        return self._win.set_selection(items, append=append)

    def set_view_filter(
        self,
        *,
        stories: list[str] | None = None,
        roles: list[str] | None = None,
        section_id: str | None = None,
        plan_story: str | None = None,
        elevation_axis: str | None = None,
        reset: bool = False,
    ) -> dict[str, Any]:
        """Switch story plan / elevation view or update visible story, role, and section filters."""
        if reset:
            self._win._on_reset_filter()
            self._win.reset_3d_view()
            return {"reset": True, "active_story": None, "stories": [], "roles": [], "section_ids": []}

        model = self._win._model
        if plan_story and model is not None:
            elevations = extract_story_elevations(model)
            matched = next(
                ((name, elev) for name, elev in elevations if name.lower() == plan_story.strip().lower()),
                None,
            )
            if matched is None:
                matched = next(
                    ((name, elev) for name, elev in elevations if plan_story.strip().lower() in name.lower()),
                    None,
                )
            if matched is None:
                avail = ", ".join(name for name, _ in elevations) or "无"
                raise ValueError(f"未找到楼层 '{plan_story}'（可用楼层: {avail}）。")
            self._win.set_plan_view(matched[0], matched[1])

        if elevation_axis and model is not None:
            token = elevation_axis.strip().upper()
            xs, ys = extract_grid_axes(model)
            if token.startswith("X") and token[1:].isdigit():
                idx = int(token[1:]) - 1
                if not (0 <= idx < len(xs)):
                    raise ValueError(f"轴线索引 '{elevation_axis}' 超出 X 轴范围 (1..{len(xs)})。")
                self._win.set_elevation_view("X", xs[idx])
            elif token.startswith("Y") and token[1:].isdigit():
                idx = int(token[1:]) - 1
                if not (0 <= idx < len(ys)):
                    raise ValueError(f"轴线索引 '{elevation_axis}' 超出 Y 轴范围 (1..{len(ys)})。")
                self._win.set_elevation_view("Y", ys[idx])
            else:
                raise ValueError(f"无法识别立面轴线 '{elevation_axis}'，请使用如 'X1' 或 'Y2'。")

        updates: dict[str, Any] = {}
        if stories is not None:
            updates["stories"] = [str(s).strip() for s in stories if str(s).strip()]
        if roles is not None:
            updates["roles"] = [str(r).strip().lower() for r in roles if str(r).strip()]
        if section_id is not None:
            sec = section_id.strip()
            updates["section_ids"] = [sec] if sec else []
        if updates:
            new_filter = self._win._filter.model_copy(update=updates)
            self._win.set_filter(new_filter)
            if hasattr(self._win, "_sync_filter_widgets"):
                self._win._sync_filter_widgets()

        f = self._win._filter
        return {
            "active_story": getattr(self._win, "_active_story_name", None),
            "stories": list(f.stories),
            "roles": list(f.roles),
            "section_ids": list(f.section_ids),
        }


__all__ = ["_ViewerCopilotHost"]
