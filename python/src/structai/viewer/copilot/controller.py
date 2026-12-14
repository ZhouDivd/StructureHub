"""Qt-main-thread orchestration controller for the StructAI Viewer AI Copilot."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Qt, Signal

from structai.viewer.copilot.llm_client import OpenAICompatClient, ToolCall
from structai.viewer.copilot.prompts import (
    _MAX_HISTORY_MESSAGES as _MAX_HISTORY_MESSAGES,
)
from structai.viewer.copilot.prompts import (
    _SYSTEM_PROMPT as _SYSTEM_PROMPT,
)
from structai.viewer.copilot.prompts import (
    _redact_secrets,
    build_contextual_user_prompt,
    format_diagnostic_markdown,
)
from structai.viewer.copilot.prompts import (
    _serialize_tool_payload as _serialize_tool_payload,
)
from structai.viewer.copilot.providers import (
    CopilotConfig,
    load_copilot_config,
    save_copilot_config,
)
from structai.viewer.copilot.skills import EngineeringSkill, SkillRouter
from structai.viewer.copilot.tools import (
    CopilotHost,
    ToolRegistry,
    build_default_registry,
)
from structai.viewer.copilot.transcript import (
    format_transcript_json,
    format_transcript_markdown,
    new_session_id,
    now_timestamp,
    write_text_atomic,
)
from structai.viewer.copilot.turn_runner import (
    CopilotTurnRunnerMixin,
    PendingApproval,
    _LlmTurnWorker,
)


def _safe_count(value: Any) -> int:
    """Return length of collections/mappings safely."""
    if value is None:
        return 0
    try:
        return len(value)
    except TypeError:
        return 0


class CopilotController(CopilotTurnRunnerMixin, QObject):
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
        contextual_prompt = build_contextual_user_prompt(snapshot["summary"], clean_text)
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
        return format_diagnostic_markdown(
            session_id=self._session_id,
            full_log_path=full_log_path,
            config=self.config,
            snapshot=snapshot,
            last_error=self._last_error,
            recent_turns=self._extract_recent_turns(limit=10),
        )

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

    def _redact_secrets(self, text: str) -> str:
        return _redact_secrets(text, self.config)


__all__ = [
    "_MAX_HISTORY_MESSAGES",
    "_SYSTEM_PROMPT",
    "CopilotController",
    "PendingApproval",
    "_serialize_tool_payload",
]
