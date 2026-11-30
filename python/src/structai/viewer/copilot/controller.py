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

_SYSTEM_PROMPT = (
    "你是 StructAI Hub 结构工程三维工作台的 AI Copilot 助手。\n"
    "工程规范与单位约定：\n"
    "1. 所有模型、截面、荷载与内力均严格采用 SI 工程单位 (kN, m, kPa, kN*m, degC)，"
    "全局坐标系右手 Z 轴向上，轴力 P > 0 表示受拉、P < 0 表示受压。\n"
    "2. 修改模型、分析工况或查询极值前，请优先调用只读工具核实当前模型、选区与分析结果，"
    "不要凭空猜测构件编号或内力数值。\n"
    "3. 执行建模脚本、删除构件、调用 Rhino 写脚本/导出或运行 ETABS 求解等高风险操作前，系统会向用户弹出确认卡片。\n"
    "4. 涉及自由曲面/NURBS 造型（如旋转椭球、双曲表皮、多重曲面 Brep）或已有 Rhino 9 模型导入导出时，"
    "可直接调用 Rhino 9 MCP 工具：`rhino_get_context`、`rhino_run_python`（脚本中务必使用注入的 `__rhino_doc__`）、"
    "以及 `rhino_export_usm`（导出 `.usm` 并加载到当前工作台）。\n"
    "5. 回答应简洁专业，优先给出可执行的工程结论，并结合工具返回的数据精准指出关键构件编号与数值。"
)

_MAX_DIAGNOSTIC_FIELD_CHARS = 400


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
                has_varkw = any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                )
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


def _registry_openai_tools(registry: ToolRegistry) -> list[dict[str, Any]]:
    """Extract OpenAI-compatible function tool schemas from a ToolRegistry."""
    if hasattr(registry, "openai_tools"):
        return list(registry.openai_tools())
    if hasattr(registry, "to_openai_tools"):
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
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.host = host
        self.persist_config = bool(persist_config)
        self.config: CopilotConfig = config if config is not None else load_copilot_config()
        self.registry: ToolRegistry = registry if registry is not None else build_default_registry()
        self._client_factory: Callable[[CopilotConfig], Any] = (
            client_factory if client_factory is not None else (lambda cfg: OpenAICompatClient(cfg))
        )

        self._messages: list[dict[str, Any]] = []
        self._busy: bool = False
        self._run_id: int = 0
        self._step: int = 0
        self._cancel_event = threading.Event()
        self._current_stream_text: str = ""
        self._current_reasoning_text: str = ""
        self._last_error: str = ""
        self._queued_tool_calls: list[ToolCall] = []
        self._pending_approval: PendingApproval | None = None
        self._pending_action_chips: list[dict[str, Any]] = []
        self.skill_router = SkillRouter()
        self._pinned_skill_id: str | None = None
        self._active_skill: EngineeringSkill | None = None

        self._worker = _LlmTurnWorker(self)
        self._worker.deltaReceived.connect(
            self._on_worker_delta, Qt.ConnectionType.QueuedConnection
        )
        self._worker.reasoningDeltaReceived.connect(
            self._on_worker_reasoning_delta, Qt.ConnectionType.QueuedConnection
        )
        self._worker.turnFinished.connect(
            self._on_worker_finished, Qt.ConnectionType.QueuedConnection
        )
        self._worker.turnFailed.connect(
            self._on_worker_failed, Qt.ConnectionType.QueuedConnection
        )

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
        load_case_count = (
            _safe_count(getattr(model, "load_cases", None)) if model is not None else 0
        )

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
            sel_nodes = [
                str(obj_id)
                for obj_type, obj_id in selection
                if obj_type == "node" and obj_id
            ]
            sel_members = [
                str(obj_id)
                for obj_type, obj_id in selection
                if obj_type == "member" and obj_id
            ]
            sel_areas = [
                str(obj_id)
                for obj_type, obj_id in selection
                if obj_type == "area" and obj_id
            ]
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

        snapshot: dict[str, Any] = {
            "has_model": model is not None,
            "model_name": model_name,
            "model_filename": model_filename,
            "model_path": model_path_str,
            "node_count": node_count,
            "member_count": member_count,
            "area_count": area_count,
            "load_case_count": load_case_count,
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
        contextual_prompt = f"[当前工作台上下文: {snapshot['summary']}]\n\n{clean_text}"
        self._messages.append({"role": "user", "content": contextual_prompt})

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
                "content": json.dumps(payload, ensure_ascii=False),
            }
        )
        self.toolStatusChanged.emit(
            pending.tool_name,
            "rejected",
            {"call_id": pending.call_id, "summary": reason},
        )
        self._process_next_tool_call()

    def cancel(self) -> None:
        """Cancel the active streaming turn or pending approval sequence."""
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

    def clear_history(self) -> None:
        """Clear conversation history and last error state."""
        if self._busy:
            self.cancel()
        self._messages.clear()
        self._last_error = ""
        self._pending_action_chips.clear()
        resolved = (
            self.skill_router.get(self._pinned_skill_id) if self._pinned_skill_id else None
        )
        self._active_skill = resolved
        self.skillActivated.emit(resolved)

    def export_diagnostic_text(self) -> str:
        """Build a redacted Markdown diagnostic bundle for bug reports."""
        snapshot = self.get_context_snapshot()
        lines: list[str] = [
            "# StructAI Copilot Diagnostic Report",
            "",
            "## Configuration",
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
                    tool_names = [
                        tc.get("function", {}).get("name", "?")
                        for tc in msg.get("tool_calls", [])
                    ]
                    content = _truncate_text(str(msg.get("content") or ""))
                    lines.append(
                        f"{idx}. **[assistant]** {content} _(tool_calls: {', '.join(tool_names)})_"
                    )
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
        tools = _registry_openai_tools(self.registry)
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
        self._flush_action_chips()
        self._set_busy(False)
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

        final_text = response.content if response.content else self._current_stream_text
        tool_calls = list(response.tool_calls or [])

        if tool_calls:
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

        self._messages.append({"role": "assistant", "content": final_text})
        self._flush_action_chips()
        self._set_busy(False)
        self.assistantMessageFinished.emit(final_text)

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
                        "content": json.dumps(
                            {"ok": False, "summary": err_summary, "data": {}},
                            ensure_ascii=False,
                        ),
                    }
                )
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

    def _execute_tool_call(
        self, call_id: str, tool_name: str, args: dict[str, Any]
    ) -> None:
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
                "content": json.dumps(payload, ensure_ascii=False, default=str),
            }
        )

        status = "done" if outcome.ok else "error"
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
            return f"操作: {tool_name}\n目标构件: {preview_ids}{suffix}\n\n参数:\n{json.dumps(args, ensure_ascii=False, indent=2)}"

        return json.dumps(args, ensure_ascii=False, indent=2)

    def _extract_recent_turns(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return messages covering up to the last `limit` user turns."""
        if not self._messages:
            return []
        user_indices = [
            idx for idx, msg in enumerate(self._messages) if msg.get("role") == "user"
        ]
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
