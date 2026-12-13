"""Qt-main-thread orchestration controller for the StructAI Viewer AI Copilot."""

from __future__ import annotations

import inspect
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Qt, Signal

from structai.viewer.copilot.llm_client import (
    CopilotCancelledError,
    CopilotClientError,
    LlmResponse,
    OpenAICompatClient,
    ToolCall,
)
from structai.viewer.copilot.providers import (
    CopilotConfig,
    load_copilot_config,
    save_copilot_config,
)
from structai.viewer.copilot.skills import EngineeringSkill, SkillRouter
from structai.viewer.copilot.tools import (
    CopilotHost,
    ToolOutcome,
    ToolRegistry,
    ToolSpec,
    build_default_registry,
)
from structai.viewer.copilot.transcript import (
    format_transcript_json,
    format_transcript_markdown,
    new_session_id,
    now_timestamp,
    write_text_atomic,
)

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
    "`layout2d_draw_elements` 及 `run_modeling_script`（预注入 `model` 与只读 `underlay`）构建 USM。\n"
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
    "6. **紧凑汇报**：优先直接完成工具执行并核验结果；Markdown 表格控制在 3~5 列、内容精炼直观，"
    "仅在存在无法自动推断的二义性（例如新旧次梁替换 vs 新增）时才请用户确认。"
)

_MAX_DIAGNOSTIC_FIELD_CHARS = 400
_MAX_HISTORY_MESSAGES = 40
_MAX_TOOL_RESULT_CHARS = 8000


@dataclass
class PendingApproval:
    """Descriptor for a heavy tool call awaiting explicit user approval."""

    call_id: str
    tool_name: str
    arguments: dict[str, Any]
    risk_level: str
    preview_text: str


class _LlmTurnWorker(QObject):
    """Bridge running blocking/streaming HTTP chat calls on a daemon thread."""

    deltaReceived = Signal(int, str)
    reasoningDeltaReceived = Signal(int, str)
    turnFinished = Signal(int, object)
    turnFailed = Signal(int, str)

    def start_turn(
        self,
        run_id: int,
        client: Any,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        cancel_event: threading.Event,
    ) -> None:
        """Spawn a daemon thread to execute one LLM chat turn."""

        def _worker() -> None:
            def _on_delta(chunk: str) -> None:
                if chunk and not cancel_event.is_set():
                    self.deltaReceived.emit(run_id, chunk)

            def _on_reasoning_delta(chunk: str) -> None:
                if chunk and not cancel_event.is_set():
                    self.reasoningDeltaReceived.emit(run_id, chunk)

            kwargs: dict[str, Any] = {
                "tools": tools or None,
                "stream": True,
                "on_delta": _on_delta,
                "cancel_event": cancel_event,
            }
            try:
                sig = inspect.signature(client.chat)
                has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
                if has_varkw or "on_reasoning_delta" in sig.parameters:
                    kwargs["on_reasoning_delta"] = _on_reasoning_delta
            except (TypeError, ValueError):
                pass

            try:
                response = client.chat(messages, **kwargs)
            except CopilotCancelledError:
                self.turnFailed.emit(run_id, "__CANCELLED__")
            except CopilotClientError as exc:
                self.turnFailed.emit(run_id, str(exc))
            except Exception as exc:
                self.turnFailed.emit(run_id, f"Copilot 请求失败: {exc}")
            else:
                self.turnFinished.emit(run_id, response)

        thread = threading.Thread(
            target=_worker,
            name=f"structai-copilot-turn-{run_id}",
            daemon=True,
        )
        thread.start()


def _registry_openai_tools(
    registry: ToolRegistry,
    *,
    context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Extract OpenAI-compatible function tool schemas from a ToolRegistry."""
    if hasattr(registry, "openai_tools"):
        try:
            return list(registry.openai_tools(context=context))
        except TypeError:
            return list(registry.openai_tools())
    if hasattr(registry, "to_openai_tools"):
        try:
            return list(registry.to_openai_tools(context=context))
        except TypeError:
            return list(registry.to_openai_tools())
    if hasattr(registry, "list_specs"):
        specs = registry.list_specs()
    elif hasattr(registry, "specs"):
        raw = registry.specs
        specs = list(raw.values()) if isinstance(raw, dict) else list(raw)
    else:
        return []
    return [
        {
            "type": "function",
            "function": {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.parameters,
            },
        }
        for spec in specs
    ]


def _get_tool_spec(registry: ToolRegistry, name: str) -> ToolSpec | None:
    """Safely look up a ToolSpec by name across possible registry APIs."""
    for method_name in ("get", "get_spec"):
        getter = getattr(registry, method_name, None)
        if callable(getter):
            try:
                spec = getter(name)
                if spec is not None:
                    return spec
            except KeyError:
                return None
    specs = getattr(registry, "specs", None)
    if isinstance(specs, dict):
        return specs.get(name)
    return None


def _safe_count(value: Any) -> int:
    """Return length of collections/mappings safely."""
    if value is None:
        return 0
    try:
        return len(value)
    except TypeError:
        return 0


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


class CopilotController(QObject):
    """Coordinates LLM turns, tool dispatch, heavy-action approvals, and context state."""

    userMessageAdded = Signal(str)
    assistantStreamStarted = Signal()
    assistantDelta = Signal(str)
    assistantReasoningDelta = Signal(str)
    assistantMessageFinished = Signal(str)
    toolStatusChanged = Signal(str, str, dict)
    approvalRequested = Signal(object)
    actionChipsReady = Signal(list)
    skillActivated = Signal(object)
    errorOccurred = Signal(str)
    busyChanged = Signal(bool)
    contextUpdated = Signal(dict)

    def __init__(
        self,
        host: CopilotHost,
        *,
        config: CopilotConfig | None = None,
        registry: ToolRegistry | None = None,
        client_factory: Callable[[CopilotConfig], Any] | None = None,
        persist_config: bool = True,
        log_dir: Path | str | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.host = host
        self.persist_config = bool(persist_config)
        self._log_dir: Path | None = Path(log_dir) if log_dir is not None else None
        self.config: CopilotConfig = config if config is not None else load_copilot_config()
        self.registry: ToolRegistry = registry if registry is not None else build_default_registry()
        self._client_factory: Callable[[CopilotConfig], Any] = (
            client_factory if client_factory is not None else (lambda cfg: OpenAICompatClient(cfg))
        )

        self._messages: list[dict[str, Any]] = []
        self._session_id: str = new_session_id()
        self._session_started_at: str = now_timestamp()
        self._session_records: list[dict[str, Any]] = []
        self._user_turn_count: int = 0
        self._last_saved_md_path: Path | None = None
        self._last_saved_json_path: Path | None = None
        self._busy: bool = False
        self._run_id: int = 0
        self._step: int = 0
        self._cancel_event = threading.Event()
        self._current_stream_text: str = ""
        self._current_reasoning_text: str = ""
        self._last_user_text: str = ""
        self._last_error: str = ""
        self._queued_tool_calls: list[ToolCall] = []
        self._pending_approval: PendingApproval | None = None
        self._pending_action_chips: list[dict[str, Any]] = []
        self.skill_router = SkillRouter()
        self._pinned_skill_id: str | None = None
        self._active_skill: EngineeringSkill | None = None

        self._worker = _LlmTurnWorker(self)
        self._worker.deltaReceived.connect(self._on_worker_delta, Qt.ConnectionType.QueuedConnection)
        self._worker.reasoningDeltaReceived.connect(
            self._on_worker_reasoning_delta, Qt.ConnectionType.QueuedConnection
        )
        self._worker.turnFinished.connect(self._on_worker_finished, Qt.ConnectionType.QueuedConnection)
        self._worker.turnFailed.connect(self._on_worker_failed, Qt.ConnectionType.QueuedConnection)

    @property
    def is_busy(self) -> bool:
        """Return whether a Copilot turn or tool approval sequence is active."""
        return self._busy

    @property
    def pending_approval(self) -> PendingApproval | None:
        """Return the active heavy-tool approval request, if any."""
        return self._pending_approval

    def set_config(self, config: CopilotConfig, persist: bool = True) -> None:
        """Update active Copilot configuration and optionally persist it."""
        self.config = config
        if persist and self.persist_config:
            save_copilot_config(config)

    def set_pinned_skill(self, skill_id: str | None) -> EngineeringSkill | None:
        """Pin a built-in engineering skill (or pass None/'' for automatic routing)."""
        clean = (skill_id or "").strip() or None
        self._pinned_skill_id = clean
        resolved = self.skill_router.get(clean) if clean else None
        self._active_skill = resolved
        self.skillActivated.emit(resolved)
        return resolved

    @property
    def active_skill(self) -> EngineeringSkill | None:
        """Return the active engineering skill for the current turn, if any."""
        return self._active_skill

    @property
    def session_id(self) -> str:
        """Return the unique identifier of the current Copilot chat session."""
        return self._session_id

    @property
    def session_records(self) -> list[dict[str, Any]]:
        """Return a shallow copy of all recorded events in the current session."""
        return list(self._session_records)

    def get_log_directory(self) -> Path:
        """Return the directory used for saving Copilot conversation transcripts."""
        return self._log_dir if self._log_dir is not None else (Path.cwd() / "output" / "copilot_logs")

    def _record_event(self, kind: str, **fields: Any) -> None:
        self._session_records.append(
            {
                "seq": len(self._session_records) + 1,
                "timestamp": now_timestamp(),
                "kind": kind,
                **fields,
            }
        )

    def _build_transcript_inputs(
        self,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        snapshot = self.get_context_snapshot()
        skill_label = (
            f"{self._active_skill.name} ({self._active_skill.skill_id})"
            if self._active_skill is not None
            else None
        )
        session_meta = {
            "session_id": self._session_id,
            "started_at": self._session_started_at,
            "active_skill": skill_label,
            "turn_count": self._user_turn_count,
            "record_count": len(self._session_records),
        }
        config_summary = {
            "provider": self.config.provider,
            "model": self.config.model,
            "base_url": self.config.effective_base_url(),
            "temperature": self.config.temperature,
            "max_steps": self.config.max_steps,
            "web_search_enabled": bool(getattr(self.config, "web_search_enabled", True)),
            "auto_approve_heavy": bool(getattr(self.config, "auto_approve_heavy", True)),
        }
        return session_meta, config_summary, snapshot

    def export_full_transcript_markdown(self) -> str:
        """Build a redacted, untruncated Markdown log covering the entire session."""
        session_meta, config_summary, snapshot = self._build_transcript_inputs()
        report = format_transcript_markdown(
            session_meta,
            config_summary,
            snapshot,
            list(self._session_records),
            last_error=self._last_error,
        )
        return self._redact_secrets(report)

    def export_full_transcript_json(self) -> str:
        """Build a redacted structured JSON transcript covering the entire session."""
        session_meta, config_summary, snapshot = self._build_transcript_inputs()
        payload = format_transcript_json(
            session_meta,
            config_summary,
            snapshot,
            list(self._session_records),
            last_error=self._last_error,
        )
        return self._redact_secrets(payload)

    def save_full_transcript(self, target_path: str | Path, *, fmt: str | None = None) -> Path:
        """Save the full redacted session transcript as Markdown or JSON."""
        path = Path(target_path)
        resolved_fmt = (fmt or path.suffix.lstrip(".") or "md").strip().lower()
        content = (
            self.export_full_transcript_json()
            if resolved_fmt == "json"
            else self.export_full_transcript_markdown()
        )
        return write_text_atomic(path, content)

    def get_context_snapshot(self) -> dict[str, Any]:
        """Collect a safe summary of the current viewer model, selection, and display state."""
        model = self._safe_host_call("get_model", None)
        model_path_raw = self._safe_host_call("get_model_path", None)
        selection = self._safe_host_call("get_selection", {})
        display_state = self._safe_host_call("get_display_state", {})
        code_report = self._safe_host_call("get_last_code_report", None)

        model_path_str = str(model_path_raw) if model_path_raw else ""
        model_filename = Path(model_path_str).name if model_path_str else ""
        model_name = getattr(model, "name", None) or model_filename or "未加载模型"

        node_count = _safe_count(getattr(model, "nodes", None)) if model is not None else 0
        member_count = _safe_count(getattr(model, "members", None)) if model is not None else 0
        area_count = _safe_count(getattr(model, "areas", None)) if model is not None else 0
        load_case_count = _safe_count(getattr(model, "load_cases", None)) if model is not None else 0

        if isinstance(selection, dict):
            sel_dict = selection
            sel_nodes = list(sel_dict.get("node_ids") or sel_dict.get("nodes") or [])
            sel_members = list(sel_dict.get("member_ids") or sel_dict.get("members") or [])
            sel_areas = list(sel_dict.get("area_ids") or sel_dict.get("areas") or [])
            selection_count = (
                sel_dict["count"]
                if isinstance(sel_dict.get("count"), int)
                else len(sel_nodes) + len(sel_members) + len(sel_areas)
            )
        elif isinstance(selection, (list, tuple)):
            sel_nodes = [str(obj_id) for obj_type, obj_id in selection if obj_type == "node" and obj_id]
            sel_members = [str(obj_id) for obj_type, obj_id in selection if obj_type == "member" and obj_id]
            sel_areas = [str(obj_id) for obj_type, obj_id in selection if obj_type == "area" and obj_id]
            selection_count = len(selection)
            sel_dict = {
                "node_ids": sel_nodes,
                "member_ids": sel_members,
                "area_ids": sel_areas,
                "count": selection_count,
            }
        else:
            sel_dict = {}
            selection_count = 0

        disp_dict = display_state if isinstance(display_state, dict) else {}
        mode_val = disp_dict.get("mode", "model")
        active_case = (
            disp_dict.get("active_combo")
            or disp_dict.get("active_case")
            or disp_dict.get("case_name")
            or disp_dict.get("result_case")
            or ""
        )

        summary_parts = [
            f"模型: {model_name} (节点 {node_count}, 杆件 {member_count}, 面 {area_count})"
            if model is not None
            else "模型: 未加载",
            f"选中对象: {selection_count}",
            f"视图模式: {mode_val}",
        ]
        if active_case:
            summary_parts.append(f"当前工况/组合: {active_case}")
        if code_report is not None:
            summary_parts.append("已有规范校核结果")

        underlay = self._safe_host_call("get_underlay", None)
        has_underlay = underlay is not None
        underlay_path = ""
        underlay_layers: list[str] = []
        if underlay is not None:
            src_raw = str(getattr(underlay, "source_path", "") or "")
            underlay_path = src_raw
            ul_name = Path(src_raw).name if src_raw else "DXF/PDF底图"
            layers_map = getattr(underlay, "layers", {}) or {}
            underlay_layers = list(layers_map.keys())
            total_segs = sum(int(getattr(st, "segment_count", 0)) for st in layers_map.values())
            scale_val = float(getattr(underlay, "unit_scale_to_m", 1.0) or 1.0)
            summary_parts.append(
                f"DXF底图: {ul_name} ({len(underlay_layers)}层, {total_segs}线段, 缩放={scale_val:g})"
            )

        snapshot: dict[str, Any] = {
            "has_model": model is not None,
            "model_name": model_name,
            "model_filename": model_filename,
            "model_path": model_path_str,
            "node_count": node_count,
            "member_count": member_count,
            "area_count": area_count,
            "load_case_count": load_case_count,
            "has_underlay": has_underlay,
            "underlay_path": underlay_path,
            "underlay_layers": underlay_layers,
            "selection": sel_dict,
            "selection_count": selection_count,
            "display_state": disp_dict,
            "mode": str(mode_val),
            "active_case": str(active_case),
            "has_code_report": code_report is not None,
            "summary": " | ".join(summary_parts),
        }
        self.contextUpdated.emit(snapshot)
        return snapshot

    def send_user_message(self, text: str) -> None:
        """Append user input with current context snapshot and start the reasoning loop."""
        clean_text = text.strip()
        if not clean_text:
            return
        if self._busy:
            self.errorOccurred.emit("Copilot 正在执行当前任务，请先停止或等待完成。")
            return

        self._run_id += 1
        self._step = 0
        self._cancel_event = threading.Event()
        self._last_user_text = ""
        self._last_error = ""
        self._queued_tool_calls.clear()
        self._pending_approval = None
        self._pending_action_chips.clear()

        resolved_skill = (
            self.skill_router.get(self._pinned_skill_id)
            if self._pinned_skill_id
            else self.skill_router.match(clean_text)
        )
        self._active_skill = resolved_skill
        self.skillActivated.emit(resolved_skill)

        snapshot = self.get_context_snapshot()
        self._user_turn_count += 1
        self._record_event(
            "user",
            turn=self._user_turn_count,
            text=clean_text,
            context_summary=snapshot["summary"],
            skill_id=resolved_skill.skill_id if resolved_skill is not None else None,
            skill_name=resolved_skill.name if resolved_skill is not None else None,
            provider=self.config.provider,
            model=self.config.model,
        )
        self._last_user_text = clean_text
        contextual_prompt = f"[当前工作台上下文: {snapshot['summary']}]\n\n{clean_text}"
        self._messages.append({"role": "user", "content": contextual_prompt})
        self._trim_history()
        self._persist_diagnostic_log()

        self._set_busy(True)
        self.userMessageAdded.emit(clean_text)
        self._start_llm_round()

    def approve_pending(self) -> None:
        """Approve and execute the paused heavy tool call on the Qt main thread."""
        pending = self._pending_approval
        if pending is None:
            return
        self._pending_approval = None
        self._execute_tool_call(pending.call_id, pending.tool_name, pending.arguments)
        self._process_next_tool_call()

    def reject_pending(self, reason: str = "用户拒绝执行此高风险操作") -> None:
        """Reject the paused heavy tool call and feed the rejection back to the LLM."""
        pending = self._pending_approval
        if pending is None:
            return
        self._pending_approval = None

        payload = {"ok": False, "rejected": True, "summary": reason}
        self._messages.append(
            {
                "role": "tool",
                "tool_call_id": pending.call_id,
                "name": pending.tool_name,
                "content": _serialize_tool_payload(payload),
            }
        )
        self._record_event(
            "tool_result",
            call_id=pending.call_id,
            tool_name=pending.tool_name,
            ok=False,
            status="rejected",
            arguments=pending.arguments,
            summary=reason,
            data={},
        )
        self._persist_diagnostic_log()
        self.toolStatusChanged.emit(
            pending.tool_name,
            "rejected",
            {"call_id": pending.call_id, "summary": reason},
        )
        self._process_next_tool_call()

    def cancel(self) -> None:
        """Cancel the active streaming turn or pending approval sequence."""
        was_active = self._busy or self._pending_approval is not None
        self._cancel_event.set()
        self._run_id += 1

        if self._pending_approval is not None:
            pending = self._pending_approval
            self._pending_approval = None
            self.toolStatusChanged.emit(
                pending.tool_name,
                "rejected",
                {"call_id": pending.call_id, "summary": "操作已取消"},
            )

        self._queued_tool_calls.clear()
        self._flush_action_chips()
        self._set_busy(False)
        if was_active:
            self._record_event("cancelled", reason="用户取消当前操作")
            self._persist_diagnostic_log()

    def clear_history(self) -> None:
        """Clear conversation history and rotate session logging state."""
        if self._busy:
            self.cancel()
        if self._session_records:
            self._persist_diagnostic_log()
        self._messages.clear()
        self._session_records.clear()
        self._user_turn_count = 0
        self._last_saved_md_path = None
        self._last_saved_json_path = None
        self._session_id = new_session_id()
        self._session_started_at = now_timestamp()
        self._last_user_text = ""
        self._last_error = ""
        self._pending_action_chips.clear()
        resolved = self.skill_router.get(self._pinned_skill_id) if self._pinned_skill_id else None
        self._active_skill = resolved
        self.skillActivated.emit(resolved)

    def export_diagnostic_text(self) -> str:
        """Build a redacted Markdown diagnostic bundle for bug reports."""
        snapshot = self.get_context_snapshot()
        full_log_path = self._last_saved_md_path or (
            self.get_log_directory() / f"session_{self._session_id}.md"
        )
        lines: list[str] = [
            "# StructAI Copilot Diagnostic Report",
            "",
            "## Configuration",
            f"- Session ID: `{self._session_id}`",
            f"- Full Session Log: `{full_log_path}`",
            f"- Provider: `{self.config.provider}`",
            f"- Model: `{self.config.model}`",
            f"- Base URL: `{self.config.effective_base_url()}`",
            f"- Temperature: `{self.config.temperature}`",
            f"- Max Steps: `{self.config.max_steps}`",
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
            f"```text\n{self._last_error or 'None'}\n```",
            "",
            "## Recent Conversation Turns (up to last 10)",
        ]

        turns = self._extract_recent_turns(limit=10)
        if not turns:
            lines.append("_No messages yet._")
        else:
            for idx, msg in enumerate(turns, start=1):
                role = str(msg.get("role", "unknown"))
                if role == "tool":
                    name = msg.get("name", "tool")
                    content = _truncate_text(str(msg.get("content", "")))
                    lines.append(f"{idx}. **[tool:{name}]** `{content}`")
                elif role == "assistant" and msg.get("tool_calls"):
                    tool_names = [tc.get("function", {}).get("name", "?") for tc in msg.get("tool_calls", [])]
                    content = _truncate_text(str(msg.get("content") or ""))
                    lines.append(f"{idx}. **[assistant]** {content} _(tool_calls: {', '.join(tool_names)})_")
                else:
                    content = _truncate_text(str(msg.get("content") or ""), limit=800)
                    lines.append(f"{idx}. **[{role}]** {content}")

        report = "\n".join(lines)
        return self._redact_secrets(report)

    # ------------------------------------------------------------------
    # Internal turn & tool loop
    # ------------------------------------------------------------------

    def _safe_host_call(self, method_name: str, default: Any) -> Any:
        fn = getattr(self.host, method_name, None)
        if not callable(fn):
            return default
        try:
            return fn()
        except Exception:
            return default

    def _set_busy(self, busy: bool) -> None:
        if self._busy != busy:
            self._busy = busy
            self.busyChanged.emit(busy)

    def _build_tool_routing_context(self) -> dict[str, Any]:
        """Build live workspace and user-intent context for dynamic tool routing."""
        model = self._safe_host_call("get_model", None)
        code_report = self._safe_host_call("get_last_code_report", None)
        underlay = self._safe_host_call("get_underlay", None)
        display_state = self._safe_host_call("get_display_state", {})
        disp_dict = display_state if isinstance(display_state, dict) else {}
        return {
            "has_model": model is not None,
            "has_results": (getattr(model, "results", None) is not None) or (code_report is not None),
            "has_underlay": underlay is not None,
            "web_search_enabled": bool(getattr(self.config, "web_search_enabled", True)),
            "user_text": self._last_user_text,
            "mode": str(disp_dict.get("mode", "model")),
        }

    def _start_llm_round(self) -> None:
        if self._cancel_event.is_set():
            self._set_busy(False)
            return

        max_steps = max(1, int(getattr(self.config, "max_steps", 8)))
        if self._step >= max_steps:
            msg = f"已达到最大推理步数限制 ({max_steps} 步)，已停止继续调用工具。"
            self._last_error = msg
            self._flush_action_chips()
            self._set_busy(False)
            self.errorOccurred.emit(msg)
            return

        try:
            client = self._client_factory(self.config)
        except Exception as exc:
            msg = str(exc)
            self._last_error = msg
            self._set_busy(False)
            self.errorOccurred.emit(msg)
            return

        self._step += 1
        self._current_stream_text = ""
        self._current_reasoning_text = ""
        self.assistantStreamStarted.emit()

        sys_prompt = _SYSTEM_PROMPT
        if self._active_skill is not None:
            sk = self._active_skill
            side_fx = ", ".join(sk.side_effects) if sk.side_effects else "只读"
            req_tools = ", ".join(sk.requires_tools)
            sys_prompt = (
                f"{_SYSTEM_PROMPT}\n\n"
                f"[当前激活工程 Skill: {sk.name} ({sk.skill_id}, {sk.level})]\n"
                f"推荐工具: {req_tools}\n"
                f"副作用范围: {side_fx}\n"
                f"执行规程:\n{sk.instructions}"
            )

        payload_messages = [{"role": "system", "content": sys_prompt}, *self._messages]
        tool_ctx = self._build_tool_routing_context()
        tools = _registry_openai_tools(self.registry, context=tool_ctx)
        if not tool_ctx["web_search_enabled"]:
            tools = [
                t for t in tools if (t.get("function") or {}).get("name") not in ("web_search", "web_fetch")
            ]
        self._worker.start_turn(
            self._run_id,
            client,
            payload_messages,
            tools,
            self._cancel_event,
        )

    def _on_worker_delta(self, run_id: int, delta: str) -> None:
        if run_id != self._run_id or self._cancel_event.is_set():
            return
        self._current_stream_text += delta
        self.assistantDelta.emit(delta)

    def _on_worker_reasoning_delta(self, run_id: int, delta: str) -> None:
        if run_id != self._run_id or self._cancel_event.is_set():
            return
        self._current_reasoning_text += delta
        self.assistantReasoningDelta.emit(delta)

    def _on_worker_failed(self, run_id: int, error_msg: str) -> None:
        if run_id != self._run_id:
            return
        if self._cancel_event.is_set() or error_msg == "__CANCELLED__":
            self._flush_action_chips()
            self._set_busy(False)
            return
        self._last_error = error_msg
        self._record_event("error", step=self._step, message=error_msg)
        self._flush_action_chips()
        self._set_busy(False)
        self._persist_diagnostic_log()
        self.errorOccurred.emit(error_msg)

    def _on_worker_finished(self, run_id: int, response: object) -> None:
        if run_id != self._run_id or self._cancel_event.is_set():
            return
        if not isinstance(response, LlmResponse):
            msg = "LLM 返回了无效的响应对象。"
            self._last_error = msg
            self._set_busy(False)
            self.errorOccurred.emit(msg)
            return

        if response.reasoning_content and not self._current_reasoning_text:
            self._current_reasoning_text = response.reasoning_content
            self.assistantReasoningDelta.emit(response.reasoning_content)

        reasoning_text = self._current_reasoning_text
        final_text = response.content if response.content else self._current_stream_text
        tool_calls = list(response.tool_calls or [])

        if tool_calls:
            recorded_tool_calls: list[dict[str, Any]] = []
            for tc in tool_calls:
                try:
                    tc_args: Any = tc.parsed_arguments()
                except Exception:
                    tc_args = tc.arguments_json
                recorded_tool_calls.append({"id": tc.id, "name": tc.name, "arguments": tc_args})

            self._record_event(
                "assistant",
                step=self._step,
                content=final_text,
                reasoning=reasoning_text,
                tool_calls=recorded_tool_calls,
            )
            self._persist_diagnostic_log()
            self._messages.append(
                {
                    "role": "assistant",
                    "content": final_text or None,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": tc.arguments_json,
                            },
                        }
                        for tc in tool_calls
                    ],
                }
            )
            self.assistantMessageFinished.emit(final_text)
            self._queued_tool_calls = tool_calls
            self._process_next_tool_call()
            return

        self._record_event(
            "assistant",
            step=self._step,
            content=final_text,
            reasoning=reasoning_text,
            tool_calls=[],
        )
        self._messages.append({"role": "assistant", "content": final_text})
        self._trim_history()
        self._flush_action_chips()
        self._set_busy(False)
        self._persist_diagnostic_log()
        self.assistantMessageFinished.emit(final_text)

    def _persist_diagnostic_log(self) -> None:
        """Persist full session Markdown/JSON transcripts when configured."""
        if not self.persist_config and self._log_dir is None:
            return
        try:
            log_dir = self.get_log_directory()
            md_text = self.export_full_transcript_markdown()
            json_text = self.export_full_transcript_json()
            self._last_saved_md_path = write_text_atomic(
                log_dir / f"session_{self._session_id}.md",
                md_text,
            )
            self._last_saved_json_path = write_text_atomic(
                log_dir / f"session_{self._session_id}.json",
                json_text,
            )
            write_text_atomic(log_dir / "latest_copilot_session.md", md_text)
        except Exception:
            pass

    def _process_next_tool_call(self) -> None:
        while self._queued_tool_calls:
            if self._cancel_event.is_set():
                self._queued_tool_calls.clear()
                self._set_busy(False)
                return

            tc = self._queued_tool_calls.pop(0)
            try:
                args = tc.parsed_arguments()
                if not isinstance(args, dict):
                    raise ValueError("工具参数必须为 JSON 对象")
            except Exception as exc:
                err_summary = f"工具参数 JSON 解析失败: {exc}"
                self._messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": _serialize_tool_payload(
                            {"ok": False, "summary": err_summary, "data": {}}
                        ),
                    }
                )
                self._record_event(
                    "tool_result",
                    call_id=tc.id,
                    tool_name=tc.name,
                    ok=False,
                    status="error",
                    arguments=tc.arguments_json,
                    summary=err_summary,
                    data={},
                )
                self._persist_diagnostic_log()
                self.toolStatusChanged.emit(
                    tc.name,
                    "error",
                    {"call_id": tc.id, "summary": err_summary, "data": {}},
                )
                continue

            spec = _get_tool_spec(self.registry, tc.name)
            risk_level = spec.risk_level if spec is not None else "read"

            if risk_level == "heavy" and not getattr(self.config, "auto_approve_heavy", True):
                preview_text = self._build_approval_preview(tc.name, args)
                pending = PendingApproval(
                    call_id=tc.id,
                    tool_name=tc.name,
                    arguments=args,
                    risk_level=risk_level,
                    preview_text=preview_text,
                )
                self._pending_approval = pending
                self.approvalRequested.emit(pending)
                return

            self._execute_tool_call(tc.id, tc.name, args)

        if not self._cancel_event.is_set() and self._pending_approval is None:
            self._start_llm_round()

    def _execute_tool_call(self, call_id: str, tool_name: str, args: dict[str, Any]) -> None:
        self.toolStatusChanged.emit(
            tool_name,
            "running",
            {"call_id": call_id, "arguments": args},
        )
        try:
            outcome = self.registry.execute(tool_name, self.host, args)
        except Exception as exc:
            outcome = ToolOutcome(
                ok=False,
                summary=f"工具执行异常: {exc}",
                data={"error": str(exc)},
            )

        payload = {
            "ok": outcome.ok,
            "summary": outcome.summary,
            "data": outcome.data,
        }
        self._messages.append(
            {
                "role": "tool",
                "tool_call_id": call_id,
                "name": tool_name,
                "content": _serialize_tool_payload(payload),
            }
        )

        status = "done" if outcome.ok else "error"
        self._record_event(
            "tool_result",
            call_id=call_id,
            tool_name=tool_name,
            ok=outcome.ok,
            status=status,
            arguments=args,
            summary=outcome.summary,
            data=outcome.data,
        )
        self._persist_diagnostic_log()
        self.toolStatusChanged.emit(
            tool_name,
            status,
            {
                "call_id": call_id,
                "summary": outcome.summary,
                "data": outcome.data,
                "undoable": outcome.undoable,
            },
        )

        chips = list(outcome.action_chips or [])
        if outcome.undoable and not any(c.get("type") == "undo" for c in chips):
            chips.append({"type": "undo", "label": "撤销本次修改"})

        for chip in chips:
            if chip not in self._pending_action_chips:
                self._pending_action_chips.append(chip)

        if outcome.ok:
            spec = _get_tool_spec(self.registry, tool_name)
            if outcome.undoable or (spec is not None and spec.risk_level in ("edit", "heavy")):
                self.get_context_snapshot()

    def _flush_action_chips(self) -> None:
        if self._pending_action_chips:
            chips = list(self._pending_action_chips)
            self._pending_action_chips.clear()
            self.actionChipsReady.emit(chips)

    def _build_approval_preview(self, tool_name: str, args: dict[str, Any]) -> str:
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

    def _trim_history(self) -> None:
        """Keep at most _MAX_HISTORY_MESSAGES, advancing to a user-turn boundary."""
        if len(self._messages) <= _MAX_HISTORY_MESSAGES:
            return
        start_idx = len(self._messages) - _MAX_HISTORY_MESSAGES
        while start_idx < len(self._messages) and self._messages[start_idx].get("role") != "user":
            start_idx += 1
        self._messages = self._messages[start_idx:]

    def _extract_recent_turns(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return messages covering up to the last `limit` user turns."""
        if not self._messages:
            return []
        user_indices = [idx for idx, msg in enumerate(self._messages) if msg.get("role") == "user"]
        if len(user_indices) <= limit:
            return list(self._messages)
        start_idx = user_indices[-limit]
        return list(self._messages[start_idx:])

    def _redact_secrets(self, text: str) -> str:
        secrets = {
            str(self.config.api_key or "").strip(),
            str(self.config.resolve_api_key() or "").strip(),
        }
        redacted = text
        for secret in secrets:
            if secret and len(secret) >= 4:
                redacted = redacted.replace(secret, "***REDACTED***")
        return redacted


__all__ = [
    "CopilotController",
    "PendingApproval",
]
