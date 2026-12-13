"""Abaqus 2025 global-to-local submodel handoff and headless FEA Copilot tools (zero PySide6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from structai.project_paths import resolve_project_dir
from structai.viewer.copilot.tools import (
    CopilotHost,
    ToolOutcome,
    ToolRegistry,
    ToolSpec,
    _require_model,
)

_GOVERNING_CASE_KEY = "__GOVERNING__"


def _resolve_case_name(host: CopilotHost, model: Any, raw_case: Any) -> str:
    """Resolve explicit case or current display case (mapping governing sentinel to empty)."""
    explicit = str(raw_case or "").strip()
    if explicit:
        return explicit
    display_case = str(host.get_display_state().get("case_name") or "").strip()
    if not display_case or display_case == _GOVERNING_CASE_KEY:
        return ""
    forces = model.results.member_forces if model.results is not None else {}
    if forces and display_case not in forces:
        return ""
    return display_case


def _resolve_target_node(host: CopilotHost, model: Any, case_name: str) -> str:
    """Resolve target node from selection, shared member endpoints, or critical joint."""
    from structai.abaqus import select_critical_joint

    selection = list(host.get_selection() or [])
    try:
        from structai.abaqus.handoff import (
            resolve_target_node_from_selection,  # type: ignore[attr-defined]
        )
    except ImportError:
        resolve_target_node_from_selection = None

    if callable(resolve_target_node_from_selection):
        try:
            resolved = resolve_target_node_from_selection(model, selection, case_name=case_name)
        except TypeError:
            resolved = resolve_target_node_from_selection(model, selection)
        if resolved:
            return str(resolved)

    for obj_type, obj_id in selection:
        if obj_type == "node" and str(obj_id).strip():
            return str(obj_id).strip()

    selected_members = [
        str(obj_id).strip()
        for obj_type, obj_id in selection
        if obj_type == "member" and str(obj_id).strip()
    ]
    if selected_members:
        member_map = {m.id: m for m in model.members}
        node_map = {n.id: n for n in model.nodes}
        counts: dict[str, int] = {}
        ordered_nodes: list[str] = []
        for mid in selected_members:
            mem = member_map.get(mid)
            if mem is None:
                continue
            for nid in (mem.i_node, mem.j_node):
                counts[nid] = counts.get(nid, 0) + 1
                if nid not in ordered_nodes:
                    ordered_nodes.append(nid)
        if ordered_nodes:

            def _node_rank(nid: str) -> tuple[int, int, int]:
                node_obj = node_map.get(nid)
                unrestrained = 1 if (node_obj is not None and not any(node_obj.restraint)) else 0
                return (counts.get(nid, 0), unrestrained, -ordered_nodes.index(nid))

            return max(ordered_nodes, key=_node_rank)

    return select_critical_joint(model, case_name)


def _best_case_for_node(model: Any, node_id: str) -> str:
    """Pick the load case/combination producing the largest end-force demand at ``node_id``."""
    forces = model.results.member_forces if model.results is not None else {}
    if not forces:
        return ""
    connected = [
        (m.id, 0 if m.i_node == node_id else -1)
        for m in model.members
        if m.i_node == node_id or m.j_node == node_id
    ]
    if not connected:
        return ""
    best_case = ""
    best_score = -1.0
    for cname, mf_map in forces.items():
        score = 0.0
        for mid, idx in connected:
            fr = mf_map.get(mid)
            if fr is None or not fr.p:
                continue
            score += (
                abs(fr.p[idx])
                + abs(fr.v2[idx])
                + abs(fr.v3[idx])
                + 0.5 * (abs(fr.m2[idx]) + abs(fr.m3[idx]))
            )
        if score > best_score:
            best_score = score
            best_case = cname
    return best_case


def _resolve_node_and_case(host: CopilotHost, model: Any, args: dict[str, Any]) -> tuple[str, str]:
    """Resolve ``(node_id, case_name)`` from explicit args, selection, display state, or envelope."""
    explicit_node = str(args.get("node_id") or "").strip()
    case_name = _resolve_case_name(host, model, args.get("case_name"))
    target_node = explicit_node or _resolve_target_node(host, model, case_name)
    if not case_name:
        case_name = _best_case_for_node(model, target_node)
    return target_node, case_name


def _resolve_abaqus_base_dir(host: CopilotHost) -> Path:
    if hasattr(host, "get_project_output_dir"):
        return Path(host.get_project_output_dir()) / "abaqus"
    return resolve_project_dir(model_path=host.get_model_path()) / "abaqus"


def _handle_abaqus_node_handoff(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.abaqus import (
        equilibrium_blocker,
        extract_joint_handoff,
        sanitize_ascii_job_name,
        save_handoff_spec,
    )

    model = _require_model(host)
    target_node, case_name = _resolve_node_and_case(host, model, args)
    joint_type = str(args.get("joint_type") or "").strip() or None
    stub_length_mm = float(args.get("stub_length_mm") or 400.0)

    spec = extract_joint_handoff(
        model,
        target_node,
        case_name=case_name,
        joint_type=joint_type,
        stub_length_mm=stub_length_mm,
    )
    blocker = equilibrium_blocker(spec)

    out_dir = _resolve_abaqus_base_dir(host)
    handoff_path = save_handoff_spec(
        spec,
        out_dir / f"handoff_{sanitize_ascii_job_name(spec.node_id)}.json",
    )

    if hasattr(host, "apply_viewport_focus"):
        host.apply_viewport_focus(node_ids=[spec.node_id])

    eq = spec.equilibrium
    status_tag = "平衡校核通过" if blocker is None else f"存在平衡残差警告: {blocker}"
    return ToolOutcome(
        ok=True,
        summary=(
            f"已提取节点 `{spec.node_id}` ({spec.joint_type.value}, 工况 `{spec.case_name}`, "
            f"{len(spec.stubs)} 根连接杆件) 的 N-mm-MPa 下传包 -> `{handoff_path}` "
            f"[残差={eq.residual_force_ratio:.3e}; {status_tag}]"
        ),
        data={
            "handoff_path": str(handoff_path),
            "node_id": spec.node_id,
            "case_name": spec.case_name,
            "joint_type": spec.joint_type.value,
            "stub_count": len(spec.stubs),
            "equilibrium": eq.model_dump(),
            "solvable": blocker is None,
            "blocker": blocker,
        },
        undoable=False,
    )


def _handle_abaqus_node_run(host: CopilotHost, args: dict[str, Any]) -> ToolOutcome:
    from structai.abaqus import (
        AbaqusJointRunner,
        assert_handoff_solvable,
        extract_joint_handoff,
        find_abaqus_executable,
        sanitize_ascii_job_name,
    )

    model = _require_model(host)
    target_node, case_name = _resolve_node_and_case(host, model, args)
    joint_type = str(args.get("joint_type") or "").strip() or None
    use_solid = bool(args.get("use_solid_elements", False))
    num_cpus = max(1, int(args.get("num_cpus") or 2))
    stub_length_mm = float(args.get("stub_length_mm") or 400.0)

    spec = extract_joint_handoff(
        model,
        target_node,
        case_name=case_name,
        joint_type=joint_type,
        stub_length_mm=stub_length_mm,
    )
    if use_solid:
        spec.geometry_params_mm["use_solid_elements"] = 1.0

    assert_handoff_solvable(spec)
    find_abaqus_executable()

    if hasattr(host, "trigger_abaqus_solve"):
        msg = host.trigger_abaqus_solve(
            node_id=spec.node_id,
            case_name=spec.case_name,
            joint_type=spec.joint_type.value,
            use_solid_elements=use_solid,
            num_cpus=num_cpus,
        )
        return ToolOutcome(
            ok=True,
            summary=msg,
            data={
                "dispatched": True,
                "node_id": spec.node_id,
                "case_name": spec.case_name,
                "joint_type": spec.joint_type.value,
                "stub_count": len(spec.stubs),
            },
            undoable=False,
        )

    safe_job = sanitize_ascii_job_name(f"{spec.node_id}_{spec.case_name}")
    out_dir = _resolve_abaqus_base_dir(host) / safe_job
    res = AbaqusJointRunner(keep_odb=True, num_cpus=num_cpus).run(
        spec,
        out_dir,
        job_name=safe_job,
    )
    return ToolOutcome(
        ok=True,
        summary=(
            f"Abaqus 2025 converged in {res.elapsed_s:.1f}s "
            f"(max_mises={res.summary.max_mises_mpa:.1f} MPa) -> {res.vtu_path}"
        ),
        data=res.model_dump(),
        undoable=False,
    )


def register_abaqus_tools(registry: ToolRegistry) -> None:
    """Register Abaqus 2025 joint submodel handoff and headless solve tools."""
    registry.register(
        ToolSpec(
            name="abaqus_node_handoff",
            description=(
                "Extract a global-to-local N-mm-MPa joint handoff package from the active USM "
                "model (selected node/member or critical joint), check 6-DOF equilibrium, and "
                "save handoff JSON."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "node_id": {
                        "type": "string",
                        "description": "目标节点 ID；留空时优先取当前选区节点/构件节点或自动选取最不利节点",
                    },
                    "case_name": {
                        "type": "string",
                        "description": "工况或组合名称；留空时自动取当前工况或该节点最不利包络工况",
                    },
                    "joint_type": {
                        "type": "string",
                        "enum": ["beam_column_box", "welded_hollow_sphere", "tubular_ch_brace"],
                        "description": "可选：强制指定节点模板类型",
                    },
                    "stub_length_mm": {
                        "type": "number",
                        "description": "悬臂梁/柱截取长度 (mm)，默认 400",
                    },
                },
            },
            risk_level="read",
            handler=_handle_abaqus_node_handoff,
        )
    )
    registry.register(
        ToolSpec(
            name="abaqus_node_run",
            description=(
                "Extract balanced N-mm-MPa joint handoff, verify free-joint equilibrium and "
                "Abaqus 2025 availability, and run headless shell/solid FEA to produce and load "
                "a `.vtu` stress contour."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "node_id": {
                        "type": "string",
                        "description": "目标节点 ID；留空时优先取当前选区节点/构件节点或自动选取最不利节点",
                    },
                    "case_name": {
                        "type": "string",
                        "description": "工况或组合名称；留空时自动取当前工况或该节点最不利包络工况",
                    },
                    "joint_type": {
                        "type": "string",
                        "enum": ["beam_column_box", "welded_hollow_sphere", "tubular_ch_brace"],
                        "description": "可选：强制指定节点模板类型",
                    },
                    "use_solid_elements": {
                        "type": "boolean",
                        "description": (
                            "True 时使用六面体实体单元 C3D8R（仅箱形柱-钢梁节点），默认 False 为 S4R 壳单元"
                        ),
                    },
                    "num_cpus": {
                        "type": "integer",
                        "description": "Abaqus 求解 CPU 核数，默认 2",
                    },
                    "stub_length_mm": {
                        "type": "number",
                        "description": "悬臂梁/柱截取长度 (mm)，默认 400",
                    },
                },
            },
            risk_level="heavy",
            handler=_handle_abaqus_node_run,
        )
    )


__all__ = ["register_abaqus_tools"]
