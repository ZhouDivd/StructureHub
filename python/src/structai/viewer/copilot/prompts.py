"""System prompt, prompt builders, redaction, and payload serialization helpers for Copilot."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from structai.viewer.copilot.providers import CopilotConfig
    from structai.viewer.copilot.skills import EngineeringSkill

_SYSTEM_PROMPT = (
    "你是 StructAI Hub 结构工程三维工作台的资深结构总工 AI Copilot 助手。\n"
    "工程规范、意图推理与执行准则：\n"
    "1. **统一单位与局部轴**：所有模型、截面、荷载与内力严格采用 SI 工程单位 "
    "(kN, m, kPa, kN*m, degC)，全局右手 Z 轴向上，轴力 P > 0 为受拉、P < 0 为受压；"
    "楼层梁默认 `cardinal_point=8` 顶平齐。\n"
    "2. **先自查定位、少问多做（严禁冗余反问）**：\n"
    "   - 修改模型或布置构件前，优先调用 `get_model_summary`、`query_members`（支持 `section_contains` / "
    "`x_range` / `y_range` / `orientation`）\n"
    "     核实选区、楼层标高 `story_zs_m` 与分区包络框 `section_bboxes_xy`。\n"
    "   - 当用户按柱截面或区域描述范围（如“600x25钢柱区域”），直接用 `query_members(section_contains=...)` "
    "获取柱网 `x_range`/`y_range` 边界；若单层柱顶已有明确主梁楼面（如 z=9.0m），直接取该楼面标高作为工作面，"
    "绝不反问“请框选区域 / 请提供区格坐标 / story_z 是 0 还是 9m”。\n"
    "   - **无面单元 (areas == 0) 也可直接布次梁**：`layout2d_infill_secondary_beams` 可直接从主梁拓扑自动"
    "识别全部封闭柱跨并按 `x_range`/`y_range` 过滤，严禁因 `areas == 0` 拒绝执行或索要 `area_id`！\n"
    "   - “Y向3道次梁”= 每跨沿 Y 向布置 3 道次梁（`y_beam_count=3`，4 等分 X 向跨度）；“X向2道次梁”= "
    "`x_beam_count=2`。\n"
    "   - **选区过滤、楼层视图与按层/截面布荷载**：用 `select_and_filter_objects` 可从混合选区或全模按\n"
    "     `story` / `roles` / `section_id` 精筛并更新选中（严禁要求用户手动重选）；`set_story_view_filter`\n"
    "     可切换平面楼层、立面轴线或按构件角色过滤视图；`edit_area_loads` / `edit_line_loads` 可自动过滤\n"
    "     混合选区中的楼板/杆件，或直接按 `story` / `section_id` / `role` / `apply_to_all` 批量赋荷载。\n"
    "3. **国标截面简写自动解析**：收到简写（如 `HN1100`、`HN800`、`BM450x1000`）时，工具会自动匹配"
    "模型现有同系列截面（如 `HN800` -> `HN800x300x14x26`）或补全为 GB/T 11263 标准 4 参数 H 型钢，"
    "直接传给 `edit_member_section` / `layout2d_infill_secondary_beams` / `layout2d_draw_elements` 即可。\n"
    "4. **DXF/PDF 底图直接建模**：无需 Rhino，优先用 `underlay_list_layers`、`underlay_query_entities`、"
    "`underlay_detect_grids`、`underlay_detect_columns_walls`、`layout2d_apply_detected_candidates`、"
    "`layout2d_auto_assign_wall_loads`、`layout2d_draw_elements` 及 `run_modeling_script`"
    "（预注入 `model` 与只读 `underlay`）构建 USM。\n"
    "5. **求解通道与工具路由（含 YJK 8.1 / ETABS 22 / Abaqus 2025 / Rhino 9）**：\n"
    "   - **盈建科 YJK 8.1（原生支持）**：已内置 `yjk_status`、`yjk_import_ydb`（可将已有 `.ydb`\n"
    "     （`dtlmodel.ydb`/`model.ydb`）连同 `dtlCalc.ydb` / `设计结果` 逆向导入为 USM 并加载至\n"
    "     三维工作台）、`yjk_export_ydb`（可直接将当前 USM 导出为 `.ydb`，即使尚无荷载也可直接导模）、\n"
    "     `yjk_run_and_pull`（无头计算并回传结果至工作台）与 `yjk_read_results`，\n"
    "     严禁回复“工作台没有 YDB 导入导出 / YJK 工具”。\n"
    "   - **Abaqus 2025 细部节点有限元（原生支持）**：已内置 `abaqus_node_handoff`（提取选中节点或\n"
    "     最不利节点的平衡 N-mm-MPa 下传包）与 `abaqus_node_run`（启动 Abaqus 2025 无头壳/实体有限元\n"
    "     求解并将 `.vtu` 应力云图自动加载至「Abaqus 节点 VTU」视口），"
    "严禁回复“工作台没有 Abaqus 求解通道”。\n"
    "   - **ETABS 22 与计算书**：可调用 `run_etabs_analysis` 与 `build_calculation_report`。\n"
    "   - **Rhino 9 与联网检索**：仅涉及 NURBS/自由曲面或 Rhino 模型互导时调用 `rhino_*`；\n"
    "     规范/资料检索调用 `web_search` / `web_fetch`。高风险写入与求解由系统弹窗确认。\n"
    "   - **周边游戏场景与数字资产**：当用户希望在建筑周围生成城市广场、樱花庭院、公园绿化、滨水景观、\n"
    "     道路、配楼、路灯、车辆等周边环境，或挂载/管理 `.3dm`/`.glb`/`.obj`/`.stl` "
    "与导出 `.glb`/`.ifc`/离线漫游网页时，\n"
    "     直接调用 `generate_surrounding_scene`、`add_scene_elements`、`import_scene_asset`、"
    "`manage_scene_assets`、`export_digital_asset` 与 `export_walkthrough_html`（场景配景不参与结构计算）。\n"
    "6. **紧凑汇报**：优先直接完成工具执行并核验结果；Markdown 表格控制在 3~5 列、内容精炼直观，"
    "仅在存在无法自动推断的二义性（例如新旧次梁替换 vs 新增）时才请用户确认。"
)

_MAX_DIAGNOSTIC_FIELD_CHARS = 400
_MAX_HISTORY_MESSAGES = 40
_MAX_TOOL_RESULT_CHARS = 8000


def _truncate_text(text: str, limit: int = _MAX_DIAGNOSTIC_FIELD_CHARS) -> str:
    """Truncate long strings cleanly for diagnostic exports."""
    if len(text) <= limit:
        return text
    return f"{text[:limit]}... [truncated, total {len(text)} chars]"


def _compact_data_value(value: Any, list_cap: int) -> Any:
    """Recursively cap long lists in tool output dicts while preserving summaries & bboxes."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if isinstance(v, list) and len(v) > list_cap:
                out[k] = [_compact_data_value(item, list_cap) for item in v[:list_cap]]
                out[f"{k}_total"] = len(v)
                out[f"{k}_truncated"] = True
            else:
                out[k] = _compact_data_value(v, list_cap)
        return out
    if isinstance(value, list):
        trimmed = value[:list_cap] if len(value) > list_cap else value
        return [_compact_data_value(item, list_cap) for item in trimmed]
    return value


def _serialize_tool_payload(
    payload: dict[str, Any],
    limit: int = _MAX_TOOL_RESULT_CHARS,
) -> str:
    """Serialize a tool result dict to JSON, preserving summary data when compacting."""
    serialized = json.dumps(payload, ensure_ascii=False, default=str)
    if len(serialized) <= limit:
        return serialized

    raw_data = payload.get("data")
    summary_text = str(payload.get("summary") or "")
    if isinstance(raw_data, dict):
        for cap in (25, 10, 4, 0):
            compacted_obj: dict[str, Any] = {
                "ok": bool(payload.get("ok", False)),
                "summary": summary_text,
                "data": _compact_data_value(raw_data, cap),
                "truncated": True,
            }
            compacted = json.dumps(compacted_obj, ensure_ascii=False, default=str)
            if len(compacted) <= limit:
                return compacted

    compact_obj: dict[str, Any] = {
        "ok": bool(payload.get("ok", False)),
        "summary": summary_text,
        "truncated": True,
    }
    compact = json.dumps(compact_obj, ensure_ascii=False, default=str)
    if len(compact) > limit:
        overhead = len(
            json.dumps({"ok": compact_obj["ok"], "summary": "", "truncated": True})
        )
        budget = max(80, limit - overhead - 32)
        compact_obj["summary"] = _truncate_text(summary_text, limit=budget)
        compact = json.dumps(compact_obj, ensure_ascii=False, default=str)
    return compact


def _build_approval_preview(tool_name: str, args: dict[str, Any]) -> str:
    """Build a human-readable approval preview for heavy tool invocations."""
    if tool_name in ("run_modeling_script", "rhino_run_python"):
        code = str(args.get("code") or args.get("script") or "").strip()
        desc = str(args.get("description") or args.get("summary") or "").strip()
        header = f"# {desc}\n" if desc else ""
        return f"{header}{code}" if code else json.dumps(args, ensure_ascii=False, indent=2)

    if "member_ids" in args and isinstance(args["member_ids"], list):
        ids = args["member_ids"]
        preview_ids = ", ".join(str(x) for x in ids[:20])
        suffix = f" ... (共 {len(ids)} 根)" if len(ids) > 20 else f" (共 {len(ids)} 根)"
        args_json = json.dumps(args, ensure_ascii=False, indent=2)
        return f"操作: {tool_name}\n目标构件: {preview_ids}{suffix}\n\n参数:\n{args_json}"

    return json.dumps(args, ensure_ascii=False, indent=2)


def _redact_secrets(text: str, config: CopilotConfig | Any) -> str:
    """Mask configured and resolved API secrets in exported text."""
    resolve_fn = getattr(config, "resolve_api_key", None)
    resolved = resolve_fn() if callable(resolve_fn) else ""
    secrets = {
        str(getattr(config, "api_key", "") or "").strip(),
        str(resolved or "").strip(),
    }
    redacted = text
    for secret in secrets:
        if secret and len(secret) >= 4:
            redacted = redacted.replace(secret, "***REDACTED***")
    return redacted


def build_system_prompt(active_skill: EngineeringSkill | None = None) -> str:
    """Build the system prompt, appending active engineering skill instructions if present."""
    if active_skill is None:
        return _SYSTEM_PROMPT
    side_fx = ", ".join(active_skill.side_effects) if active_skill.side_effects else "只读"
    req_tools = ", ".join(active_skill.requires_tools)
    return (
        f"{_SYSTEM_PROMPT}\n\n"
        f"[当前激活工程 Skill: {active_skill.name} ({active_skill.skill_id}, {active_skill.level})]\n"
        f"推荐工具: {req_tools}\n"
        f"副作用范围: {side_fx}\n"
        f"执行规程:\n{active_skill.instructions}"
    )


def build_contextual_user_prompt(context_summary: str, user_text: str) -> str:
    """Wrap user prompt text with a concise summary of the current workbench context."""
    return f"[当前工作台上下文: {context_summary}]\n\n{user_text}"


def format_diagnostic_markdown(
    *,
    session_id: str,
    full_log_path: Path,
    config: CopilotConfig | Any,
    snapshot: dict[str, Any],
    last_error: str,
    recent_turns: list[dict[str, Any]],
) -> str:
    """Format a redacted Markdown diagnostic bundle for bug reports."""
    lines: list[str] = [
        "# StructAI Copilot Diagnostic Report",
        "",
        "## Configuration",
        f"- Session ID: `{session_id}`",
        f"- Full Session Log: `{full_log_path}`",
        f"- Provider: `{config.provider}`",
        f"- Model: `{config.model}`",
        f"- Base URL: `{config.effective_base_url()}`",
        f"- Temperature: `{config.temperature}`",
        f"- Max Steps: `{config.max_steps}`",
        "- API Key: `***REDACTED***`",
        "",
        "## Model Context",
        f"- Has Model: `{snapshot['has_model']}`",
        f"- Model Name: `{snapshot['model_name']}`",
        f"- Counts: nodes={snapshot['node_count']}, members={snapshot['member_count']}, "
        f"areas={snapshot['area_count']}, load_cases={snapshot['load_case_count']}",
        f"- Selection Count: `{snapshot['selection_count']}`",
        f"- Mode: `{snapshot['mode']}` | Active Case: `{snapshot['active_case'] or 'N/A'}`",
        "",
        "## Last Error",
        f"```text\n{last_error or 'None'}\n```",
        "",
        "## Recent Conversation Turns (up to last 10)",
    ]

    if not recent_turns:
        lines.append("_No messages yet._")
    else:
        for idx, msg in enumerate(recent_turns, start=1):
            role = str(msg.get("role", "unknown"))
            if role == "tool":
                name = msg.get("name", "tool")
                content = _truncate_text(str(msg.get("content", "")))
                lines.append(f"{idx}. **[tool:{name}]** `{content}`")
            elif role == "assistant" and msg.get("tool_calls"):
                tool_names = [
                    tc.get("function", {}).get("name", "?") for tc in msg.get("tool_calls", [])
                ]
                content = _truncate_text(str(msg.get("content") or ""))
                lines.append(
                    f"{idx}. **[assistant]** {content} _(tool_calls: {', '.join(tool_names)})_"
                )
            else:
                content = _truncate_text(str(msg.get("content") or ""), limit=800)
                lines.append(f"{idx}. **[{role}]** {content}")

    return _redact_secrets("\n".join(lines), config)


__all__ = [
    "_MAX_DIAGNOSTIC_FIELD_CHARS",
    "_MAX_HISTORY_MESSAGES",
    "_MAX_TOOL_RESULT_CHARS",
    "_SYSTEM_PROMPT",
    "_build_approval_preview",
    "_compact_data_value",
    "_redact_secrets",
    "_serialize_tool_payload",
    "_truncate_text",
    "build_contextual_user_prompt",
    "build_system_prompt",
    "format_diagnostic_markdown",
]
